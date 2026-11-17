"""
htmx drops 4xx/5xx responses without swapping anything, so a failed click would look like nothing
happened. For htmx requests the error handlers answer with an out-of-band error toast and leave the page as it was. `base.html` lets htmx swap these
responses and shows a generic toast for any other failed request.
"""

from starlette.requests import Request
from starlette.responses import HTMLResponse, PlainTextResponse, Response
from starlette_csrf.middleware import CSRFMiddleware

from templating import templates

FORBIDDEN_MESSAGE = (
    "You're not allowed to do that (anymore). "
    "Your role may have changed, so please reload the page."
)
SESSION_EXPIRED_MESSAGE = "Your session has expired. Please reload the page and try again."
NOT_FOUND_MESSAGE = "This no longer exists, it may have been deleted. Please reload the page."
SERVER_ERROR_MESSAGE = "Something went wrong. Please try again in a moment."


def is_htmx(request: Request) -> bool:
    return request.headers.get("HX-Request") == "true"


def htmx_error_toast(message: str, status_code: int) -> HTMLResponse:
    """An error toast for an htmx request, which leaves the swap target untouched."""

    oob_toast = templates.env.get_template("components/toast.html").module.oob_toast  # type: ignore[attr-defined]
    return HTMLResponse(
        str(oob_toast(message, "error")),
        status_code=status_code,
        headers={"HX-Reswap": "none"},
    )


class HtmxAwareCSRFMiddleware(CSRFMiddleware):
    """
    Answers a failed CSRF check of an htmx request with an error toast. The check runs before
    routing, so the app's exception handlers never see this 403.
    """

    def _get_error_response(self, request: Request) -> Response:
        if is_htmx(request):
            return htmx_error_toast(SESSION_EXPIRED_MESSAGE, 403)

        return PlainTextResponse("CSRF token verification failed", status_code=403)
