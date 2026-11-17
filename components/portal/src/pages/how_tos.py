from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse

from auth import NotAuthorizedError, get_permissions, get_session_user, require_user
from how_tos import Audience, admin_how_tos, all_how_tos, user_how_tos_by_phase
from kube.authz_service import AuthzService
from permissions import Action
from templating import templates

router = APIRouter()


@router.get("/how-tos", response_class=HTMLResponse)
def show_how_tos(request: Request) -> HTMLResponse:
    """
    Every how-to, the user ones grouped by phase. No login, the admin
    how-tos are only shown to users who may view the admin panel.
    """

    return templates.TemplateResponse(
        request,
        "how_tos.html",
        {
            "title": "How-tos",
            "user": get_session_user(request),
            "phases": user_how_tos_by_phase(),
            "admin_how_tos": admin_how_tos(),
        },
    )


@router.get("/how-tos/{how_to_id}", response_class=HTMLResponse)
def show_how_to(request: Request, how_to_id: str) -> HTMLResponse:
    how_to = all_how_tos().get(how_to_id)
    if how_to is None:
        raise HTTPException(status_code=404)

    if how_to.audience is Audience.ADMIN:
        # Same as /admin
        perms = get_permissions(request, require_user(request), AuthzService())
        if not perms.role_allows(Action.VIEW_ADMIN):
            raise NotAuthorizedError()

    return templates.TemplateResponse(
        request,
        "how_to.html",
        {"title": how_to.title, "user": get_session_user(request), "how_to": how_to},
    )
