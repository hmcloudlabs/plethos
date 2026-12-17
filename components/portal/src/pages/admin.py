import logging
from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from auth import User, require, require_user
from kube.authz_service import AuthzService, get_authz_service
from kube.mutable_data_service import MutableDataService, get_mutable_data_service
from kube.settings_logic_service import SettingsLogicService, get_settings_logic_service
from kube.vclusterclaim_model import VClusterClaim
from kube.vclusterclaim_repository import VolumeExportError
from kube.vclusterclaim_service import VClusterClaimAdminService
from permissions import Action, Permissions
from roles import DEFAULT_ROLE, Role, role_at_least
from shared.vclusterclaim import State
from templating import templates
from utils import (
    KUBECONFIG_NOT_READY_MESSAGE,
    NO_VOLUME_DATA_MESSAGE,
    FlashLevel,
    is_valid_email,
    pop_flash,
    set_flash,
)

logger = logging.getLogger(__name__)

router = APIRouter()


def get_vcc_admin_service() -> VClusterClaimAdminService:
    return VClusterClaimAdminService()


def _derive_owners(claims: list[VClusterClaim]) -> list[dict]:
    """We have no user store, so an "owner" is anyone who owns at least one cluster."""

    counts: dict[str, int] = {}
    for claim in claims:
        counts[claim.spec.owner_email] = counts.get(claim.spec.owner_email, 0) + 1

    return [{"email": email, "clusters": n} for email, n in sorted(counts.items())]


def _suspended_owners(authz_service: AuthzService) -> set[str]:
    """Emails of every suspended user."""

    return {email for email, role in authz_service.list_roles().items() if role == Role.SUSPENDED}


def _admin_action_toast(claim: VClusterClaim | None, what_happens: str) -> tuple[str, FlashLevel]:
    """Success toast for an admin row action, or an error if the cluster no longer exists."""

    if claim is None:
        return "This cluster no longer exists.", "error"

    return f"Cluster '{claim.spec.name}' ({claim.spec.owner_email}) {what_happens}.", "success"


def _own_role_error(
    perms: Permissions, email: str, role: Role, authz_service: AuthzService
) -> str | None:
    """The error for changing your own role to `role`, None if it's someone else's or allowed."""

    if email != perms.email.lower():
        return None

    if role_at_least(role, perms.role):
        return "You can only lower your own role."

    other_admins = [
        e for e, r in authz_service.list_roles().items() if r == Role.ADMIN and e != email
    ]
    if perms.role == Role.ADMIN and not other_admins:
        return "You're the only admin, so you can't change your role."

    return None


def _leave_admin_panel(request: Request, message: str) -> Response:
    """Sends you to your clusters after you lowered your own role, which can lock you out of /admin."""

    set_flash(request, message, level="success")
    return Response(headers={"HX-Redirect": "/clusters"})


def _render_admin_cluster_list(
    request: Request,
    user: User,
    vcc_service: VClusterClaimAdminService,
    authz_service: AuthzService,
    toast: tuple[str, FlashLevel] | None = None,
) -> HTMLResponse:
    """Self-refreshing table of every cluster (admin)."""

    return templates.TemplateResponse(
        request,
        "components/admin_cluster_list.html",
        {
            "user": user,
            "vcluster_claims": vcc_service.list_all(),
            "suspended_owners": _suspended_owners(authz_service),
            "toast": toast,
        },
    )


def _render_admin_owner_list(
    request: Request, user: User, vcc_service: VClusterClaimAdminService
) -> HTMLResponse:
    """The owners table (derived from cluster ownership)."""

    return templates.TemplateResponse(
        request,
        "components/admin_owner_list.html",
        {"user": user, "owners": _derive_owners(vcc_service.list_all())},
    )


def _render_admin_settings(
    request: Request,
    user: User,
    settings_logic_service: SettingsLogicService,
    authz_service: AuthzService,
    *,
    error: str | None = None,
    success: str | None = None,
) -> HTMLResponse:
    return templates.TemplateResponse(
        request,
        "components/admin_settings.html",
        {
            "user": user,
            "roles": list(Role),
            "user_roles": authz_service.list_roles(),
            "max_clusters_per_user": settings_logic_service.max_clusters_per_user(),
            "max_clusters_lecturer": settings_logic_service.max_clusters_lecturer(),
            "max_team_size": settings_logic_service.max_team_size(),
            "error": error,
            "success": success,
        },
    )


def _render_max_clusters_overrides(
    request: Request, settings_logic_service: SettingsLogicService, *, error: str | None = None
) -> HTMLResponse:
    return templates.TemplateResponse(
        request,
        "components/override_panel.html",
        {
            "target": "#max-clusters-overrides-modal-body",
            "add_url": "/admin/settings/max-clusters/override",
            "remove_url": "/admin/settings/max-clusters/override/remove",
            "value_field": "max_clusters",
            "overrides": settings_logic_service.max_clusters_overrides(),
            "error": error,
        },
    )


def _render_max_team_size_overrides(
    request: Request, settings_logic_service: SettingsLogicService, *, error: str | None = None
) -> HTMLResponse:
    return templates.TemplateResponse(
        request,
        "components/override_panel.html",
        {
            "target": "#max-team-size-overrides-modal-body",
            "add_url": "/admin/settings/max-team-size/override",
            "remove_url": "/admin/settings/max-team-size/override/remove",
            "value_field": "max_team_size",
            "overrides": settings_logic_service.max_team_size_overrides(),
            "error": error,
        },
    )


@router.get("/admin", response_class=HTMLResponse)
def admin(
    request: Request,
    user: User = Depends(require_user),
    perms: Permissions = Depends(require(Action.VIEW_ALL)),
    vcc_service: VClusterClaimAdminService = Depends(get_vcc_admin_service),
    settings_logic_service: SettingsLogicService = Depends(get_settings_logic_service),
    authz_service: AuthzService = Depends(get_authz_service),
) -> HTMLResponse:
    flash = pop_flash(request)
    claims = vcc_service.list_all()
    owners = _derive_owners(claims)
    stats = {
        "owners": len(owners),
        "clusters": len(claims),
        "running": sum(1 for claim in claims if claim.status.phase == "Running"),
    }
    return templates.TemplateResponse(
        request,
        "admin.html",
        {
            "title": "Admin",
            "user": user,
            "vcluster_claims": claims,
            "suspended_owners": _suspended_owners(authz_service),
            "owners": owners,
            "stats": stats,
            "roles": list(Role),
            "user_roles": authz_service.list_roles(),
            "max_clusters_per_user": settings_logic_service.max_clusters_per_user(),
            "max_clusters_lecturer": settings_logic_service.max_clusters_lecturer(),
            "max_team_size": settings_logic_service.max_team_size(),
            "flash_message": flash[0] if flash else None,
            "flash_level": flash[1] if flash else None,
        },
    )


@router.get("/admin/clusters/list", response_class=HTMLResponse)
def admin_cluster_list(
    request: Request,
    user: User = Depends(require_user),
    perms: Permissions = Depends(require(Action.VIEW_ALL)),
    vcc_service: VClusterClaimAdminService = Depends(get_vcc_admin_service),
    authz_service: AuthzService = Depends(get_authz_service),
) -> HTMLResponse:
    return _render_admin_cluster_list(request, user, vcc_service, authz_service)


@router.get("/admin/clusters/{object_name}/logs", response_class=HTMLResponse)
def admin_cluster_logs(
    object_name: str,
    request: Request,
    user: User = Depends(require_user),
    perms: Permissions = Depends(require(Action.VIEW_ALL)),
    vcc_service: VClusterClaimAdminService = Depends(get_vcc_admin_service),
) -> HTMLResponse:
    claim = vcc_service.get(object_name)
    logs = vcc_service.get_control_plane_logs(object_name)

    return templates.TemplateResponse(
        request,
        "components/admin_logs_panel.html",
        {
            "object_name": object_name,
            "cluster_name": claim.spec.name if claim else object_name,
            "logs": logs,
        },
    )


@router.get("/admin/clusters/{object_name}/kubeconfig")
def admin_download_kubeconfig(
    object_name: str,
    request: Request,
    user: User = Depends(require_user),
    perms: Permissions = Depends(require(Action.OPERATE_ANY_CLUSTER)),
    vcc_service: VClusterClaimAdminService = Depends(get_vcc_admin_service),
) -> Response:
    result = vcc_service.get_kubeconfig(object_name)
    if result is None:
        set_flash(request, KUBECONFIG_NOT_READY_MESSAGE, level="warning")
        return RedirectResponse("/admin", status_code=303)

    display_name, kubeconfig = result
    return Response(
        content=kubeconfig,
        media_type="application/yaml",
        headers={"Content-Disposition": f'attachment; filename="{display_name}-kubeconfig.yaml"'},
    )


@router.get("/admin/clusters/{object_name}/data")
def admin_download_data(
    object_name: str,
    request: Request,
    user: User = Depends(require_user),
    perms: Permissions = Depends(require(Action.OPERATE_ANY_CLUSTER)),
    vcc_service: VClusterClaimAdminService = Depends(get_vcc_admin_service),
) -> Response:
    try:
        result = vcc_service.get_mounted_volume_contents(object_name, user.email)
    except VolumeExportError:
        logger.exception(f"Data export of cluster '{object_name}' failed")
        set_flash(
            request, "Could not export the cluster's data. Please try again later.", level="error"
        )
        return RedirectResponse("/admin", status_code=303)

    if result is None:
        set_flash(request, NO_VOLUME_DATA_MESSAGE, level="warning")
        return RedirectResponse("/admin", status_code=303)

    display_name, data = result
    return Response(
        content=data,
        media_type="application/x-tar",
        headers={"Content-Disposition": f'attachment; filename="{display_name}-data.tar"'},
    )


@router.post("/admin/clusters/{object_name}/sleep", response_class=HTMLResponse)
def admin_sleep_cluster(
    object_name: str,
    request: Request,
    user: User = Depends(require_user),
    perms: Permissions = Depends(require(Action.OPERATE_ANY_CLUSTER)),
    vcc_service: VClusterClaimAdminService = Depends(get_vcc_admin_service),
    authz_service: AuthzService = Depends(get_authz_service),
) -> HTMLResponse:
    claim = vcc_service.set_state(object_name, State.SLEEPING)
    toast = _admin_action_toast(claim, "is going to sleep")
    return _render_admin_cluster_list(request, user, vcc_service, authz_service, toast=toast)


@router.post("/admin/clusters/{object_name}/wake", response_class=HTMLResponse)
def admin_wake_cluster(
    object_name: str,
    request: Request,
    user: User = Depends(require_user),
    perms: Permissions = Depends(require(Action.OPERATE_ANY_CLUSTER)),
    vcc_service: VClusterClaimAdminService = Depends(get_vcc_admin_service),
    authz_service: AuthzService = Depends(get_authz_service),
) -> HTMLResponse:
    claim = vcc_service.set_state(object_name, State.RUNNING)
    toast = _admin_action_toast(claim, "is waking up")
    return _render_admin_cluster_list(request, user, vcc_service, authz_service, toast=toast)


@router.post("/admin/clusters/{object_name}/delete", response_class=HTMLResponse)
def admin_delete_cluster(
    object_name: str,
    request: Request,
    user: User = Depends(require_user),
    perms: Permissions = Depends(require(Action.OPERATE_ANY_CLUSTER)),
    vcc_service: VClusterClaimAdminService = Depends(get_vcc_admin_service),
    authz_service: AuthzService = Depends(get_authz_service),
) -> HTMLResponse:
    claim = vcc_service.delete(object_name)
    toast = _admin_action_toast(claim, "is being deleted")
    return _render_admin_cluster_list(request, user, vcc_service, authz_service, toast=toast)


@router.post("/admin/owners/delete", response_class=HTMLResponse)
def admin_delete_owner(
    request: Request,
    email: str = Form(...),
    user: User = Depends(require_user),
    perms: Permissions = Depends(require(Action.OPERATE_ANY_CLUSTER)),
    vcc_service: VClusterClaimAdminService = Depends(get_vcc_admin_service),
) -> HTMLResponse:
    vcc_service.delete_all_for_owner(email.strip().lower())
    return _render_admin_owner_list(request, user, vcc_service)


@router.post("/admin/settings/max-clusters", response_class=HTMLResponse)
def admin_set_max_clusters(
    request: Request,
    max_clusters_per_user: int = Form(...),
    user: User = Depends(require_user),
    perms: Permissions = Depends(require(Action.MANAGE_SETTINGS)),
    settings_logic_service: SettingsLogicService = Depends(get_settings_logic_service),
    authz_service: AuthzService = Depends(get_authz_service),
) -> HTMLResponse:
    error: str | None = None
    success: str | None = None
    if max_clusters_per_user < 1:
        error = "Max clusters per user must be at least 1."
    else:
        settings_logic_service.set_max_clusters_per_user(max_clusters_per_user)
        success = f"Max clusters per user set to {max_clusters_per_user}."

    return _render_admin_settings(
        request, user, settings_logic_service, authz_service, error=error, success=success
    )


@router.post("/admin/settings/max-clusters-lecturer", response_class=HTMLResponse)
def admin_set_max_clusters_lecturer(
    request: Request,
    max_clusters_lecturer: int = Form(...),
    user: User = Depends(require_user),
    perms: Permissions = Depends(require(Action.MANAGE_SETTINGS)),
    settings_logic_service: SettingsLogicService = Depends(get_settings_logic_service),
    authz_service: AuthzService = Depends(get_authz_service),
) -> HTMLResponse:
    error: str | None = None
    success: str | None = None
    if max_clusters_lecturer < 1:
        error = "Max clusters per lecturer must be at least 1."
    else:
        settings_logic_service.set_max_clusters_lecturer(max_clusters_lecturer)
        success = f"Max clusters per lecturer set to {max_clusters_lecturer}."

    return _render_admin_settings(
        request, user, settings_logic_service, authz_service, error=error, success=success
    )


@router.post("/admin/settings/max-team-size", response_class=HTMLResponse)
def admin_set_max_team_size(
    request: Request,
    max_team_size: int = Form(...),
    user: User = Depends(require_user),
    perms: Permissions = Depends(require(Action.MANAGE_SETTINGS)),
    settings_logic_service: SettingsLogicService = Depends(get_settings_logic_service),
    authz_service: AuthzService = Depends(get_authz_service),
) -> HTMLResponse:
    error: str | None = None
    success: str | None = None
    if max_team_size < 1:
        error = "Max team size must be at least 1."
    else:
        settings_logic_service.set_max_team_size(max_team_size)
        success = f"Max team size set to {max_team_size}."

    return _render_admin_settings(
        request, user, settings_logic_service, authz_service, error=error, success=success
    )


@router.get("/admin/settings/max-clusters/overrides", response_class=HTMLResponse)
def admin_max_clusters_overrides(
    request: Request,
    user: User = Depends(require_user),
    perms: Permissions = Depends(require(Action.MANAGE_SETTINGS)),
    settings_logic_service: SettingsLogicService = Depends(get_settings_logic_service),
) -> HTMLResponse:
    return _render_max_clusters_overrides(request, settings_logic_service)


@router.post("/admin/settings/max-clusters/override", response_class=HTMLResponse)
def admin_set_max_clusters_override(
    request: Request,
    email: str = Form(...),
    max_clusters: int = Form(...),
    user: User = Depends(require_user),
    perms: Permissions = Depends(require(Action.MANAGE_SETTINGS)),
    settings_logic_service: SettingsLogicService = Depends(get_settings_logic_service),
) -> HTMLResponse:
    email = email.strip().lower()

    error: str | None = None
    if not is_valid_email(email):
        error = "Enter a valid email address."
    elif max_clusters < 1:
        error = "Max clusters per user must be at least 1."
    else:
        settings_logic_service.set_max_clusters_override(email, max_clusters)

    return _render_max_clusters_overrides(request, settings_logic_service, error=error)


@router.post("/admin/settings/max-clusters/override/remove", response_class=HTMLResponse)
def admin_remove_max_clusters_override(
    request: Request,
    email: str = Form(...),
    user: User = Depends(require_user),
    perms: Permissions = Depends(require(Action.MANAGE_SETTINGS)),
    settings_logic_service: SettingsLogicService = Depends(get_settings_logic_service),
) -> HTMLResponse:
    settings_logic_service.set_max_clusters_override(email.strip().lower(), None)
    return _render_max_clusters_overrides(request, settings_logic_service)


@router.get("/admin/settings/max-team-size/overrides", response_class=HTMLResponse)
def admin_max_team_size_overrides(
    request: Request,
    user: User = Depends(require_user),
    perms: Permissions = Depends(require(Action.MANAGE_SETTINGS)),
    settings_logic_service: SettingsLogicService = Depends(get_settings_logic_service),
) -> HTMLResponse:
    return _render_max_team_size_overrides(request, settings_logic_service)


@router.post("/admin/settings/max-team-size/override", response_class=HTMLResponse)
def admin_set_max_team_size_override(
    request: Request,
    email: str = Form(...),
    max_team_size: int = Form(...),
    user: User = Depends(require_user),
    perms: Permissions = Depends(require(Action.MANAGE_SETTINGS)),
    settings_logic_service: SettingsLogicService = Depends(get_settings_logic_service),
) -> HTMLResponse:
    email = email.strip().lower()

    error: str | None = None
    if not is_valid_email(email):
        error = "Enter a valid email address."
    elif max_team_size < 1:
        error = "Max team size must be at least 1."
    else:
        settings_logic_service.set_max_team_size_override(email, max_team_size)

    return _render_max_team_size_overrides(request, settings_logic_service, error=error)


@router.post("/admin/settings/max-team-size/override/remove", response_class=HTMLResponse)
def admin_remove_max_team_size_override(
    request: Request,
    email: str = Form(...),
    user: User = Depends(require_user),
    perms: Permissions = Depends(require(Action.MANAGE_SETTINGS)),
    settings_logic_service: SettingsLogicService = Depends(get_settings_logic_service),
) -> HTMLResponse:
    settings_logic_service.set_max_team_size_override(email.strip().lower(), None)
    return _render_max_team_size_overrides(request, settings_logic_service)


@router.post("/admin/settings/roles/set")
def admin_set_role(
    request: Request,
    email: str = Form(...),
    role: Role = Form(...),
    user: User = Depends(require_user),
    perms: Permissions = Depends(require(Action.MANAGE_ROLES)),
    vcc_service: VClusterClaimAdminService = Depends(get_vcc_admin_service),
    settings_logic_service: SettingsLogicService = Depends(get_settings_logic_service),
    authz_service: AuthzService = Depends(get_authz_service),
) -> Response:
    email = email.strip().lower()

    error: str | None = None
    if not is_valid_email(email):
        error = "Enter a valid email address."
    else:
        error = _own_role_error(perms, email, role, authz_service)

    if error:
        return _render_admin_settings(
            request, user, settings_logic_service, authz_service, error=error
        )

    authz_service.set_role(email, role)
    if role == DEFAULT_ROLE:
        success = f"{email} now has the default role, so they aren't listed."
    elif role == Role.SUSPENDED:
        # The role alone would leave their workloads running
        slept = vcc_service.sleep_all_for_owner(email)
        success = f"Role of {email} set to suspended. {slept} cluster(s) put to sleep."
    else:
        success = f"Role of {email} set to {role.value}."

    if email == perms.email.lower():
        return _leave_admin_panel(request, success)

    return _render_admin_settings(
        request, user, settings_logic_service, authz_service, success=success
    )


@router.post("/admin/settings/roles/remove", response_class=HTMLResponse)
def admin_remove_role(
    request: Request,
    email: str = Form(...),
    user: User = Depends(require_user),
    perms: Permissions = Depends(require(Action.MANAGE_ROLES)),
    settings_logic_service: SettingsLogicService = Depends(get_settings_logic_service),
    authz_service: AuthzService = Depends(get_authz_service),
) -> Response:
    email = email.strip().lower()

    error: str | None = None
    if not is_valid_email(email):
        error = "Enter a valid email address."
    else:
        error = _own_role_error(perms, email, DEFAULT_ROLE, authz_service)

    if error:
        return _render_admin_settings(
            request, user, settings_logic_service, authz_service, error=error
        )

    authz_service.remove_role(email)
    success = f"{email} was reset to the default role."
    if email == perms.email.lower():
        return _leave_admin_panel(request, success)

    return _render_admin_settings(
        request, user, settings_logic_service, authz_service, success=success
    )


@router.get("/admin/settings/export")
def admin_export_portal_data(
    user: User = Depends(require_user),
    perms: Permissions = Depends(require(Action.EXPORT_PORTAL_DATA)),
    mutable_data_service: MutableDataService = Depends(get_mutable_data_service),
) -> Response:
    return Response(
        content=mutable_data_service.export(),
        media_type="application/yaml",
        headers={"Content-Disposition": 'attachment; filename="plethos-portal-mutable-data.yaml"'},
    )
