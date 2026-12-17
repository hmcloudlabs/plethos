import logging
from contextlib import asynccontextmanager
import re
from urllib.parse import urlencode

from fastapi import FastAPI, Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.responses import PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.base import RequestResponseEndpoint
from starlette.middleware.sessions import SessionMiddleware
from starlette.responses import Response

from auth import (
    NotAuthenticatedError,
    NotAuthorizedError,
    User,
    clear_session_user,
    get_session_user,
    set_session_user,
    sso_client,
)
from config import config
from htmx_errors import (
    FORBIDDEN_MESSAGE,
    NOT_FOUND_MESSAGE,
    SERVER_ERROR_MESSAGE,
    HtmxAwareCSRFMiddleware,
    htmx_error_toast,
    is_htmx,
)
from kube.client import load_kube_config
from logging_setup import setup_logging
from pages import admin, clusters, explanations, home, how_tos
from templating import STATIC_DIR, templates

setup_logging()
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    logger.info("Starting Plethos portal")
    load_kube_config()

    yield

    logger.info("Shutting down Plethos portal")


app = FastAPI(title="Plethos Portal", lifespan=lifespan, docs_url=None, redoc_url=None)

app.add_middleware(
    HtmxAwareCSRFMiddleware,
    secret=config.csrf_token_secret,
    exempt_urls=[re.compile(r"^/auth/callback")],
)
app.add_middleware(SessionMiddleware, secret_key=config.session_secret, https_only=True)

app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

app.include_router(home.router)
app.include_router(clusters.router)
app.include_router(admin.router)
app.include_router(explanations.router)
app.include_router(how_tos.router)


@app.middleware("http")
async def log_requests(request: Request, call_next: RequestResponseEndpoint) -> Response:
    """Custom logging that replaces uvicorns access logs, so they fit"""

    try:
        response = await call_next(request)
    except Exception:
        logger.exception(f'"{request.method} {request.url.path}" unhandled exception')
        raise

    if request.method != "GET" or not (200 <= response.status_code < 300):
        client = request.client.host if request.client else "-"
        logger.info(f'{client} "{request.method} {request.url.path}" {response.status_code}')

    return response


@app.exception_handler(NotAuthenticatedError)
async def _redirect_to_login(request: Request, _exc: NotAuthenticatedError) -> RedirectResponse:
    return RedirectResponse(url="/login", status_code=303)


@app.exception_handler(NotAuthorizedError)
async def _forbidden(request: Request, _exc: NotAuthorizedError) -> Response:
    logger.warning(f"Forbidden: user without sufficient role tried to access {request.url.path}")
    if is_htmx(request):
        return htmx_error_toast(FORBIDDEN_MESSAGE, 403)

    return PlainTextResponse("Forbidden: you don't have permission to do that.", status_code=403)


@app.exception_handler(StarletteHTTPException)
async def _not_found(request: Request, exc: StarletteHTTPException) -> Response:
    if exc.status_code == 404 and is_htmx(request):
        return htmx_error_toast(NOT_FOUND_MESSAGE, 404)

    if exc.status_code != 404:
        return await http_exception_handler(request, exc)

    return templates.TemplateResponse(
        request,
        "404.html",
        {"title": "Not found", "user": get_session_user(request)},
        status_code=404,
    )


@app.exception_handler(Exception)
async def _server_error(request: Request, _exc: Exception) -> Response:
    if is_htmx(request):
        return htmx_error_toast(SERVER_ERROR_MESSAGE, 500)

    # This handler runs outside all middleware, so there's only a session if SessionMiddleware ran
    user = get_session_user(request) if "session" in request.scope else None
    try:
        return templates.TemplateResponse(
            request, "500.html", {"title": "Error", "user": user}, status_code=500
        )
    except Exception:
        # The navbar looks up the user's role. If the Kubernetes API is what failed, that fails
        # too, so fall back to the page without the account menu.
        return templates.TemplateResponse(
            request, "500.html", {"title": "Error", "user": None}, status_code=500
        )


@app.get("/healthz")
async def healthz() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/login")
async def login(request: Request):
    redirect_uri = f"{config.portal_url.rstrip('/')}{app.url_path_for('auth_callback')}"
    return await sso_client().authorize_redirect(request, redirect_uri)


@app.get("/auth/callback", name="auth_callback")
async def auth_callback(request: Request) -> RedirectResponse:
    client = sso_client()
    token = await client.authorize_access_token(request)
    oidc_claims = token.get("userinfo") or await client.userinfo(token=token)

    user = User.from_oidc_claims(dict(oidc_claims))
    set_session_user(request, user)
    logger.info(f"User logged in: {user.email}")

    return RedirectResponse(url="/", status_code=303)


@app.get("/logout")
async def logout(request: Request) -> RedirectResponse:
    user = get_session_user(request)
    if user is not None:
        logger.info(f"User logged out: {user.email}")

    clear_session_user(request)

    # The IdP keeps its own SSO session, so /login would silently sign the user back in. The
    # logout ends that session too and then sends them back here.
    metadata = await sso_client().load_server_metadata()
    end_session_endpoint = metadata.get("end_session_endpoint")
    if not end_session_endpoint:
        return RedirectResponse(url="/", status_code=303)

    query = urlencode(
        {"client_id": config.oidc_client_id, "post_logout_redirect_uri": str(request.base_url)}
    )
    return RedirectResponse(url=f"{end_session_endpoint}?{query}", status_code=303)
