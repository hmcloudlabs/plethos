from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

from auth import get_session_user, permissions_for
from kube.authz_service import AuthzService
from kube.vclusterclaim_service import VClusterClaimUserService
from pages.clusters import needs_attention
from permissions import Action
from templating import templates

router = APIRouter()


# Sync: may query Kubernetes (blocking) for the signed-in user's usage summary.
@router.get("/", response_class=HTMLResponse)
def index(request: Request) -> HTMLResponse:
    user = get_session_user(request)
    perms = permissions_for(user, AuthzService()) if user is not None else None
    request.state.permissions = perms 

    read_only = perms is not None and not perms.role_allows(Action.CREATE_CLUSTER)

    cluster_summary = None
    if user is not None and perms is not None and not read_only:
        service = VClusterClaimUserService()
        claims = service.list_for_owner(user.sub)
        shared = service.list_shared_with(user.email)
        cluster_summary = {
            "total": len(claims),
            "running": sum(1 for c in claims if c.status.phase == "Running"),
            "shared": len(shared),
            # Only lecturers get the attention hint
            "shared_attention": (
                len(needs_attention(shared, perms))
                if perms.can(Action.VIEW_TEACHING_OVERVIEW)
                else 0
            ),
        }

    return templates.TemplateResponse(
        request,
        "index.html",
        {
            "title": "Plethos",
            "user": user,
            "cluster_summary": cluster_summary,
            "read_only": read_only,
        },
    )
