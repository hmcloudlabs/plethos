import logging
import re
from datetime import timedelta
from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from auth import User, get_permissions, require, require_user
from config import config
from kube.authz_service import AuthzService, get_authz_service
from kube.settings_logic_service import SettingsLogicService, get_settings_logic_service
from kube.vclusterclaim_model import ExpiryAnnotation, VClusterClaim
from kube.vclusterclaim_repository import VClusterClaimAlreadyExistsError, VolumeExportError
from kube.vclusterclaim_service import ActionNotAllowedError, VClusterClaimUserService
from mailer import EmailDeliveryError, send_email
from permissions import Action, Permissions, Reason
from roles import Role
from shared.vclusterclaim import Phase, State
from templating import templates
from utils import (
    KUBECONFIG_NOT_READY_MESSAGE,
    NO_VOLUME_DATA_MESSAGE,
    FlashLevel,
    app_host,
    is_valid_email,
    pop_flash,
    set_flash,
)

logger = logging.getLogger(__name__)

router = APIRouter()


def get_vcc_user_service() -> VClusterClaimUserService:
    return VClusterClaimUserService()


def _claim_or_404(
    vcc_service: VClusterClaimUserService, object_name: str, perms: Permissions, action: Action
) -> VClusterClaim:
    """Fetch a claim the user may do `action` on, or raise 404 (used by the member panel)."""

    claim = vcc_service.get(object_name)
    if claim is None or not perms.can(action, claim):
        raise HTTPException(status_code=404, detail="Cluster not found.")
    return claim


def _validate_new_cluster(name: str) -> str | None:
    """Return a user-facing error message, or None if the name is valid."""

    name_re = re.compile(r"^[a-z0-9]([-a-z0-9]*[a-z0-9])?$")

    # The VClusterClaim object name is "u<16-hex-char-owner-hash>-<name>" and that whole thing is used as
    # the Helm release name, which Helm caps at 53 characters, so this stays comfortably under that.
    if not name or len(name) > 32 or not name_re.match(name):
        return "Name must be lowercase letters, digits and hyphens (max 32 chars)."

    return None


def _check_quota(
    vcc_service: VClusterClaimUserService,
    settings_logic_service: SettingsLogicService,
    sub: str,
    email: str,
) -> str | None:
    """Return a user-facing error if the owner is already at their cluster quota, else None."""

    max_clusters = settings_logic_service.max_clusters_per_user(email)
    if len(vcc_service.list_for_owner(sub)) >= max_clusters:
        return f"You've reached the maximum of {max_clusters} cluster(s) per user."

    return None


def _check_team_quota(
    claim: VClusterClaim, settings_logic_service: SettingsLogicService, member_email: str
) -> str | None:
    """Return a user-facing error if adding `member_email` would exceed the team-size quota, else None."""

    # Re-inviting an existing member doesn't grow the team, so it's exempt from the quota.
    if any(member.email == member_email for member in claim.spec.members):
        return None

    max_team_size = settings_logic_service.max_team_size(claim.spec.owner_email)
    if len(claim.spec.members) >= max_team_size:
        return f"This cluster already has the maximum of {max_team_size} shared member(s)."

    return None


def _pending_renewal(
    claims: list[VClusterClaim], settings_logic_service: SettingsLogicService | None = None
) -> dict[str, dict]:
    """
    VClusterClaims the expiry job has flagged as needing renewal, mapped to their deletion date and whether they've already expired.
    """

    settings_logic_service = settings_logic_service or SettingsLogicService()
    result = {}
    for c in claims:
        has_expired = ExpiryAnnotation.EXPIRED in c.annotations
        if not (
            has_expired
            or ExpiryAnnotation.SLEEP_WARNING in c.annotations
            or ExpiryAnnotation.DELETION_WARNING in c.annotations
        ):
            continue
        expires_at = c.expires_at(settings_logic_service.expiry_period_days(c.spec.owner_email))
        result[c.object_name] = {
            "date": (expires_at + timedelta(days=config.grace_period_days)).strftime("%Y-%m-%d"),
            "expired": has_expired,
        }
    return result


def _attention_names(
    claims: list[VClusterClaim], pending_renewal: dict[str, dict], perms: Permissions
) -> set[str]:
    """
    Object names of the claims that are in error, flagged by the expiry job or locked because
    their owner is suspended. A cluster that just sleeps doesn't count.
    """

    return {
        c.object_name
        for c in claims
        if c.status.phase == Phase.ERROR or c.object_name in pending_renewal or perms.is_frozen(c)
    }


def needs_attention(claims: list[VClusterClaim], perms: Permissions) -> set[str]:
    """Object names of the claims a lecturer should look at."""

    return _attention_names(claims, _pending_renewal(claims), perms)


_SHARED_ATTENTION_ONLY_KEY = "shared_attention_only"


def _shared_attention_only(request: Request, requested: bool | None) -> bool:
    """
    Whether the shared clusters are filtered down to the ones needing attention.
    """

    if requested is not None:
        request.session[_SHARED_ATTENTION_ONLY_KEY] = requested

    return bool(request.session.get(_SHARED_ATTENTION_ONLY_KEY, False))


def _shared_list_context(
    request: Request,
    perms: Permissions,
    shared: list[VClusterClaim],
    pending_renewal: dict[str, dict],
    attention: bool | None,
) -> dict:
    """
    Template context of the shared clusters table. Lecturers and admins get it grouped by owner and
    can filter it down to the clusters needing attention, everyone else gets the plain table.
    """

    grouped = perms.can(Action.VIEW_TEACHING_OVERVIEW)
    attention_names = _attention_names(shared, pending_renewal, perms)
    attention_only = grouped and _shared_attention_only(request, attention)

    visible = [c for c in shared if c.object_name in attention_names] if attention_only else shared
    if grouped:
        visible = sorted(visible, key=lambda c: (c.spec.owner_email.lower(), c.spec.name))

    return {
        "shared_vcluster_claims": visible,
        "shared_total": len(shared),
        "shared_attention_names": attention_names,
        "shared_grouped": grouped,
        "shared_attention_only": attention_only,
    }


def _public_urls(claims: list[VClusterClaim]) -> dict[str, str | None]:
    """Each claim's public app URL (or None), keyed by object name."""

    return {
        c.object_name: f"https://{host}" if (host := app_host(c.object_name)) else None
        for c in claims
    }


def _render_clusters(
    request: Request,
    user: User,
    perms: Permissions,
    vcc_service: VClusterClaimUserService,
    settings_logic_service: SettingsLogicService,
    *,
    flash: tuple[str, FlashLevel] | None = None,
    form_name: str = "",
    status_code: int = 200,
    attention: bool | None = None,
) -> HTMLResponse:
    owned = vcc_service.list_for_owner(user.sub)
    shared = vcc_service.list_shared_with(user.email)
    pending_shared = _pending_renewal(shared)
    # Shown in the "New cluster" card, so users don't only learn about the limit from an error
    cluster_quota = settings_logic_service.max_clusters_per_user(user.email)
    return templates.TemplateResponse(
        request,
        "clusters.html",
        {
            "title": "Clusters",
            "user": user,
            "vcluster_claims": owned,
            **_shared_list_context(request, perms, shared, pending_shared, attention),
            "pending_renewal": _pending_renewal(owned) | pending_shared,
            "public_urls": _public_urls(owned) | _public_urls(shared),
            "flash_message": flash[0] if flash else None,
            "flash_level": flash[1] if flash else None,
            "form_name": form_name,
            "cluster_quota": cluster_quota,
            "clusters_left": max(0, cluster_quota - len(owned)),
            "expiry_days": settings_logic_service.expiry_period_days(user.email),
        },
        status_code=status_code,
    )


def _render_cluster_list(
    request: Request,
    user: User,
    vcc_service: VClusterClaimUserService,
    toast: tuple[str, FlashLevel] | None = None,
) -> HTMLResponse:
    """Self-refreshing table of the user's own clusters."""

    owned = vcc_service.list_for_owner(user.sub)
    return templates.TemplateResponse(
        request,
        "components/cluster_list.html",
        {
            "user": user,
            "vcluster_claims": owned,
            "pending_renewal": _pending_renewal(owned),
            "public_urls": _public_urls(owned),
            "toast": toast,
        },
    )


def _render_shared_cluster_list(
    request: Request,
    user: User,
    perms: Permissions,
    vcc_service: VClusterClaimUserService,
    attention: bool | None = None,
    toast: tuple[str, FlashLevel] | None = None,
) -> HTMLResponse:
    """Self-refreshing table of clusters shared with the user."""

    shared = vcc_service.list_shared_with(user.email)
    pending_shared = _pending_renewal(shared)
    return templates.TemplateResponse(
        request,
        "components/shared_cluster_list.html",
        {
            "user": user,
            **_shared_list_context(request, perms, shared, pending_shared, attention),
            "pending_renewal": pending_shared,
            "public_urls": _public_urls(shared),
            "toast": toast,
        },
    )


def _render_after_action(
    request: Request,
    user: User,
    perms: Permissions,
    vcc_service: VClusterClaimUserService,
    toast: tuple[str, FlashLevel] | None = None,
) -> HTMLResponse:
    """Re-render whichever table triggered the action (owned vs shared).

    htmx sends the resolved target id in the HX-Target header; both tables only
    ever show the caller's own data, so this just picks the right fragment.
    """
    if request.headers.get("HX-Target") == "shared-cluster-list":
        return _render_shared_cluster_list(request, user, perms, vcc_service, toast=toast)
    return _render_cluster_list(request, user, vcc_service, toast=toast)


def _action_toast(claim: VClusterClaim | None, what_happens: str) -> tuple[str, FlashLevel]:
    """Success toast for a row action, or an error if the cluster is gone or inaccessible."""

    if claim is None:
        return "This cluster no longer exists or you no longer have access to it.", "error"

    return f"Cluster '{claim.spec.name}' {what_happens}.", "success"


def _keep_alive_refused_message(error: ActionNotAllowedError) -> str:
    """Why a keep-alive link didn't renew the cluster."""

    name = error.claim.spec.name
    if error.reason == Reason.FROZEN:
        return (
            f"Cluster '{name}' is locked because its owner's account is restricted, "
            "so it can't be kept alive."
        )
    if error.reason == Reason.RULES_UNAVAILABLE:
        return f"Cluster '{name}' couldn't be kept alive right now. Please try again later."

    return f"Cluster '{name}' can't be kept alive with this link."


def _invitable_lecturers(
    claim: VClusterClaim, authz_service: AuthzService
) -> tuple[list[str], bool]:
    """
    Lecturers the owner can still invite, and whether there is any lecturer besides the owner at
    all.
    """

    owner = claim.spec.owner_email.lower()
    members = {member.email.lower() for member in claim.spec.members}
    others = [
        email
        for email, role in authz_service.list_roles().items()
        if role == Role.LECTURER and email != owner
    ]
    return sorted(email for email in others if email not in members), bool(others)


def _render_member_panel(
    request: Request,
    user: User,
    claim: VClusterClaim,
    authz_service: AuthzService,
    settings_logic_service: SettingsLogicService,
    *,
    error: str | None = None,
    message: str | None = None,
) -> HTMLResponse:
    """The manage-members modal body."""

    # Shown below the invite forms, so users don't only learn about the limit from an error
    team_quota = settings_logic_service.max_team_size(claim.spec.owner_email)
    lecturers, any_other_lecturer = _invitable_lecturers(claim, authz_service)
    return templates.TemplateResponse(
        request,
        "components/member_panel.html",
        {
            "user": user,
            "claim": claim,
            "object_name": claim.object_name,
            "cluster_name": claim.spec.name,
            "members": claim.spec.members,
            "lecturers": lecturers,
            "any_other_lecturer": any_other_lecturer,
            "team_quota": team_quota,
            "members_left": max(0, team_quota - len(claim.spec.members)),
            "error": error,
            "message": message,
        },
    )


@router.get("/clusters", response_class=HTMLResponse)
def clusters(
    request: Request,
    attention: bool | None = None,
    user: User = Depends(require_user),
    perms: Permissions = Depends(get_permissions),
    vcc_service: VClusterClaimUserService = Depends(get_vcc_user_service),
    settings_logic_service: SettingsLogicService = Depends(get_settings_logic_service),
) -> HTMLResponse:
    flash = pop_flash(request)
    form_name = request.session.pop("flash_form_name", "")
    return _render_clusters(
        request,
        user,
        perms,
        vcc_service,
        settings_logic_service,
        flash=flash,
        form_name=form_name,
        attention=attention,
    )


@router.get("/clusters/list", response_class=HTMLResponse)
def clusters_list(
    request: Request,
    user: User = Depends(require_user),
    perms: Permissions = Depends(get_permissions),
    vcc_service: VClusterClaimUserService = Depends(get_vcc_user_service),
) -> HTMLResponse:
    return _render_cluster_list(request, user, vcc_service)


@router.get("/clusters/shared/list", response_class=HTMLResponse)
def shared_clusters_list(
    request: Request,
    attention: bool | None = None,
    user: User = Depends(require_user),
    perms: Permissions = Depends(get_permissions),
    vcc_service: VClusterClaimUserService = Depends(get_vcc_user_service),
) -> HTMLResponse:
    return _render_shared_cluster_list(request, user, perms, vcc_service, attention)


@router.post("/clusters/{object_name}/sleep", response_class=HTMLResponse)
def sleep_cluster(
    object_name: str,
    request: Request,
    user: User = Depends(require_user),
    perms: Permissions = Depends(require(Action.SLEEP)),
    vcc_service: VClusterClaimUserService = Depends(get_vcc_user_service),
) -> HTMLResponse:
    claim = vcc_service.set_state(object_name, perms, State.SLEEPING)
    toast = _action_toast(claim, "is going to sleep")
    return _render_after_action(request, user, perms, vcc_service, toast=toast)


@router.post("/clusters/{object_name}/wake", response_class=HTMLResponse)
def wake_cluster(
    object_name: str,
    request: Request,
    user: User = Depends(require_user),
    perms: Permissions = Depends(require(Action.WAKE)),
    vcc_service: VClusterClaimUserService = Depends(get_vcc_user_service),
) -> HTMLResponse:
    claim = vcc_service.set_state(object_name, perms, State.RUNNING)
    toast = _action_toast(claim, "is waking up")
    return _render_after_action(request, user, perms, vcc_service, toast=toast)


@router.post("/clusters/{object_name}/renew", response_class=HTMLResponse)
def renew_cluster(
    object_name: str,
    request: Request,
    user: User = Depends(require_user),
    perms: Permissions = Depends(require(Action.RENEW)),
    vcc_service: VClusterClaimUserService = Depends(get_vcc_user_service),
) -> HTMLResponse:
    claim = vcc_service.renew(object_name, perms)
    toast = _action_toast(claim, "marked as active")
    return _render_after_action(request, user, perms, vcc_service, toast=toast)


@router.post("/clusters/{object_name}/delete", response_class=HTMLResponse)
def delete_cluster(
    object_name: str,
    request: Request,
    user: User = Depends(require_user),
    perms: Permissions = Depends(require(Action.DELETE)),
    vcc_service: VClusterClaimUserService = Depends(get_vcc_user_service),
) -> HTMLResponse:
    claim = vcc_service.delete(object_name, perms)
    toast = _action_toast(claim, "is being deleted")
    return _render_cluster_list(request, user, vcc_service, toast=toast)


@router.get("/keep-alive/confirm", name="confirm_keep_alive")
def confirm_keep_alive(
    request: Request,
    token: str,
    vcc_service: VClusterClaimUserService = Depends(get_vcc_user_service),
    authz_service: AuthzService = Depends(get_authz_service),
) -> RedirectResponse:
    """Resets the cluster's inactivity clock from a signed keep-alive link."""

    try:
        claim = vcc_service.confirm_keep_alive(token, authz_service)
    except ActionNotAllowedError as e:
        set_flash(request, _keep_alive_refused_message(e), level="error")
        return RedirectResponse("/clusters", status_code=303)

    if claim is None:
        set_flash(request, "This link is invalid or has expired.", level="error")
    else:
        set_flash(request, f"Cluster '{claim.spec.name}' marked as active.", level="success")

    return RedirectResponse("/clusters", status_code=303)


@router.get("/clusters/{object_name}/kubeconfig")
def download_kubeconfig(
    object_name: str,
    request: Request,
    user: User = Depends(require_user),
    perms: Permissions = Depends(require(Action.CONNECT)),
    vcc_service: VClusterClaimUserService = Depends(get_vcc_user_service),
) -> Response:
    result = vcc_service.get_kubeconfig(object_name, perms)
    if result is None:
        set_flash(request, KUBECONFIG_NOT_READY_MESSAGE, level="warning")
        return RedirectResponse("/clusters", status_code=303)

    display_name, kubeconfig = result
    return Response(
        content=kubeconfig,
        media_type="application/yaml",
        headers={"Content-Disposition": f'attachment; filename="{display_name}-kubeconfig.yaml"'},
    )


@router.get("/clusters/{object_name}/data")
def download_data(
    object_name: str,
    request: Request,
    user: User = Depends(require_user),
    perms: Permissions = Depends(require(Action.DOWNLOAD_DATA)),
    vcc_service: VClusterClaimUserService = Depends(get_vcc_user_service),
) -> Response:
    try:
        result = vcc_service.get_mounted_volume_contents(object_name, perms)
    except VolumeExportError:
        logger.exception(f"Data export of cluster '{object_name}' failed")
        set_flash(
            request, "Could not export the cluster's data. Please try again later.", level="error"
        )
        return RedirectResponse("/clusters", status_code=303)

    if result is None:
        set_flash(request, NO_VOLUME_DATA_MESSAGE, level="warning")
        return RedirectResponse("/clusters", status_code=303)

    display_name, data = result
    return Response(
        content=data,
        media_type="application/x-tar",
        headers={"Content-Disposition": f'attachment; filename="{display_name}-data.tar"'},
    )


@router.get("/clusters/{object_name}/members", response_class=HTMLResponse)
def cluster_members(
    object_name: str,
    request: Request,
    user: User = Depends(require_user),
    perms: Permissions = Depends(get_permissions),
    vcc_service: VClusterClaimUserService = Depends(get_vcc_user_service),
    authz_service: AuthzService = Depends(get_authz_service),
    settings_logic_service: SettingsLogicService = Depends(get_settings_logic_service),
) -> HTMLResponse:
    claim = _claim_or_404(vcc_service, object_name, perms, Action.VIEW_MEMBERS)
    return _render_member_panel(request, user, claim, authz_service, settings_logic_service)


@router.post("/clusters/{object_name}/members", response_class=HTMLResponse)
def invite_cluster_member(
    object_name: str,
    request: Request,
    email: str = Form(...),
    user: User = Depends(require_user),
    perms: Permissions = Depends(require(Action.MANAGE_MEMBERS)),
    vcc_service: VClusterClaimUserService = Depends(get_vcc_user_service),
    settings_logic_service: SettingsLogicService = Depends(get_settings_logic_service),
    authz_service: AuthzService = Depends(get_authz_service),
) -> HTMLResponse:
    claim = _claim_or_404(vcc_service, object_name, perms, Action.MANAGE_MEMBERS)
    email = email.strip().lower()

    error: str | None = None
    if not is_valid_email(email):
        error = "Enter a valid email address."
    elif email == user.email.lower():
        error = "You can't add yourself."

    if error is None:
        error = _check_team_quota(claim, settings_logic_service, email)

    message: str | None = None
    if error is None:
        try:
            result = vcc_service.invite_member(object_name, perms, email, authz_service)
        except ActionNotAllowedError as e:
            result = None
            # The owner is told when the account is suspended.
            if e.reason == Reason.RULES_UNAVAILABLE:
                error = "Inviting isn't possible right now. Please try again later."
            elif authz_service.get_role(email) == Role.SUSPENDED:
                error = "This account is suspended, so it can't be invited."
            else:
                error = "This person's role doesn't allow joining clusters."
        if result is not None:
            claim, token = result
            accept_url = (
                f"{config.portal_url.rstrip('/')}{request.app.url_path_for('accept_invite')}"
                f"?token={token}"
            )
            html = templates.env.get_template("emails/invite.html").render(
                subject=f"You've been invited to cluster '{claim.spec.name}'",
                preheader=f"{user.email} has invited you to the Kubernetes cluster '{claim.spec.name}'.",
                inviter_email=user.email,
                cluster_name=claim.spec.name,
                button_text="Accept invite",
                button_url=accept_url,
                support_email=config.support_email,
            )
            try:
                send_email(
                    to=email,
                    subject=f"You've been invited to cluster '{claim.spec.name}'",
                    body=(
                        f"{user.email} has invited you to the Kubernetes cluster '{claim.spec.name}'.\n\n"
                        f"Accept the invite: {accept_url}"
                    ),
                    html=html,
                )
            except EmailDeliveryError:
                error = f"Could not send the invite email to {email}. Please try again later."
            else:
                message = f"Invite sent to {email}."

    return _render_member_panel(
        request, user, claim, authz_service, settings_logic_service, error=error, message=message
    )


@router.get("/invites/accept", name="accept_invite")
def accept_invite(
    request: Request,
    token: str,
    vcc_service: VClusterClaimUserService = Depends(get_vcc_user_service),
    settings_logic_service: SettingsLogicService = Depends(get_settings_logic_service),
    authz_service: AuthzService = Depends(get_authz_service),
) -> RedirectResponse:
    """Grants the invited email access. Doesn't require login - the signed token is the proof."""

    try:
        claim = vcc_service.accept_invite(token, settings_logic_service, authz_service)
    except ActionNotAllowedError as e:
        if e.reason == Reason.RULES_UNAVAILABLE:
            message = "This invite couldn't be accepted right now. Please try again later."
        else:
            message = "This account has read-only access, so it can't join clusters."
        set_flash(request, message, level="error")
        return RedirectResponse("/clusters", status_code=303)

    if claim is None:
        set_flash(request, "This invite link is invalid or has expired.", level="error")
    else:
        set_flash(
            request,
            f"You now have access to cluster '{claim.spec.name}'. Sign in to view it.",
            level="success",
        )

    return RedirectResponse("/clusters", status_code=303)


@router.post("/clusters/{object_name}/members/remove", response_class=HTMLResponse)
def remove_cluster_member(
    object_name: str,
    request: Request,
    email: str = Form(...),
    user: User = Depends(require_user),
    perms: Permissions = Depends(require(Action.MANAGE_MEMBERS)),
    vcc_service: VClusterClaimUserService = Depends(get_vcc_user_service),
    authz_service: AuthzService = Depends(get_authz_service),
    settings_logic_service: SettingsLogicService = Depends(get_settings_logic_service),
) -> HTMLResponse:
    claim = vcc_service.remove_member(object_name, perms, email.strip().lower())

    if claim is None:
        raise HTTPException(status_code=404, detail="Cluster not found.")

    return _render_member_panel(request, user, claim, authz_service, settings_logic_service)


@router.post("/clusters")
def create_cluster(
    request: Request,
    name: str = Form(...),
    user: User = Depends(require_user),
    perms: Permissions = Depends(require(Action.CREATE_CLUSTER)),
    vcc_service: VClusterClaimUserService = Depends(get_vcc_user_service),
    settings_logic_service: SettingsLogicService = Depends(get_settings_logic_service),
) -> Response:
    name = name.strip()

    error = _validate_new_cluster(name)
    if error is None:
        error = _check_quota(vcc_service, settings_logic_service, user.sub, user.email)

    if error is None:
        try:
            vcc_service.create(user.sub, user.email, name, config.latest_vcluster_version)
        except VClusterClaimAlreadyExistsError:
            error = f"You already have a cluster named '{name}'."

    if error is not None:
        set_flash(request, error)
        request.session["flash_form_name"] = name
    else:
        set_flash(request, f"Cluster '{name}' created.", level="success")

    return RedirectResponse("/clusters", status_code=303)
