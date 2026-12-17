import logging
from datetime import UTC, datetime

from kube.authz_service import AuthzService
from kube.settings_logic_service import SettingsLogicService
from kube.vclusterclaim_model import ExpiryAnnotation, VClusterClaim
from kube.vclusterclaim_repository import VClusterClaimRepository
from permissions import Action, Permissions, Reason
from shared.vclusterclaim import Member, State, VClusterClaimSpec
from tokens import invite_tokens, keep_alive_tokens

logger = logging.getLogger(__name__)


class ActionNotAllowedError(Exception):
    """Raised when the rules refuse an action that isn't tied to a login."""

    def __init__(self, claim: VClusterClaim, reason: Reason) -> None:
        super().__init__(f"{reason} on cluster '{claim.object_name}'")
        self.claim = claim
        self.reason = reason


def permissions_of(email: str, authz_service: AuthzService, sub: str = "") -> Permissions:
    """
    The `Permissions` of someone who isn't logged in.
    Without a `sub` only `role_allows` and the member relation are meaningful.
    """

    return Permissions(
        sub=sub,
        email=email,
        role=authz_service.get_role(email),
        rules=authz_service.permission_rules(),
        owner_role=authz_service.get_role,
    )


class VClusterClaimUserService:
    """
    User-facing operations. Every method acting on a cluster takes the caller's `Permissions` and
    does nothing (returns None) unless they allow the action on that cluster.
    """

    def __init__(self, repo: VClusterClaimRepository | None = None) -> None:
        self._repo = repo or VClusterClaimRepository()

    def list_for_owner(self, sub: str) -> list[VClusterClaim]:
        """List all VClusterClaims owned by a user given their subject id."""

        claims = self._repo.list_for_owner(sub)

        # The label-selector only embeds the sub's hash so re-check raw sub to avoid hash collisions
        return [claim for claim in claims if claim.spec.owner_subject == sub]

    def list_shared_with(self, email: str) -> list[VClusterClaim]:
        """Lists all clusters that a user's email was invited to (ie. written into `members`)."""

        email = email.lower()
        claims = self._repo.list_shared_with(email)

        # The label-selector only embeds the email's hash so re-check raw email to avoid hash collisions
        return [
            claim
            for claim in claims
            if claim.spec.owner_email.lower() != email
            and any(member.email.lower() == email for member in claim.spec.members)
        ]

    def get(self, object_name: str) -> VClusterClaim | None:
        """Fetch a VClusterClaim by its full object name. No authorization."""

        return self._repo.get(object_name)

    def create(self, sub: str, email: str, name: str, vcluster_version: str) -> VClusterClaim:
        spec = VClusterClaimSpec(
            name=name,
            owner_subject=sub,
            owner_email=email,
            v_cluster_version=vcluster_version,
        )
        claim = self._repo.create(sub, name, spec)
        logger.info(f"{email} created cluster '{name}' ({claim.object_name})")

        return claim

    def _get_if_allowed(
        self, object_name: str, perms: Permissions, action: Action
    ) -> VClusterClaim | None:
        """Load a claim if `perms` allow `action` on it, None if it doesn't exist or they don't."""

        claim = self._repo.get(object_name)
        if claim is None:
            return None

        reason = perms.why_not(action, claim)
        if reason is Reason.FROZEN:
            logger.warning(
                f"{perms.email or perms.sub} tried to {action} on frozen cluster '{object_name}' "
                "(owner is suspended)"
            )
        if reason is not None:
            return None

        return claim

    def set_state(self, object_name: str, perms: Permissions, state: State) -> VClusterClaim | None:
        """Sleep/wake, returns the claim or None."""

        action = Action.SLEEP if state == State.SLEEPING else Action.WAKE
        claim = self._get_if_allowed(object_name, perms, action)
        if claim is None:
            return None

        self._repo.patch_state(object_name, state)
        logger.info(f"{perms.email} set cluster '{object_name}' to {state.value}")

        return claim

    def delete(self, object_name: str, perms: Permissions) -> VClusterClaim | None:
        """Delete a cluster."""

        claim = self._get_if_allowed(object_name, perms, Action.DELETE)
        if claim is None:
            return None

        self._repo.delete(object_name)
        logger.info(f"Owner deleted cluster '{object_name}'")

        return claim

    def invite_member(
        self, object_name: str, perms: Permissions, member_email: str, authz_service: AuthzService
    ) -> tuple[VClusterClaim, str] | None:
        """
        Starts an invite: returns the claim and a signed accept token. Raises ActionNotAllowedError
        if the invited email may not join clusters.
        """

        claim = self._get_if_allowed(object_name, perms, Action.MANAGE_MEMBERS)
        if claim is None:
            return None

        self._check_may_join(claim, member_email, authz_service)

        logger.info(f"Invite created for {member_email} to cluster '{object_name}'")
        return claim, invite_tokens.generate({"object_name": object_name, "email": member_email})

    def accept_invite(
        self, token: str, settings_logic_service: SettingsLogicService, authz_service: AuthzService
    ) -> VClusterClaim | None:
        """
        Grants access to a cluster from a signed invite token.

        Returns None if the token is invalid/expired, the cluster is gone or the
        team-size quota has since been reached. Raises ActionNotAllowedError if the invited
        email may not join clusters, checked first so a suspended member isn't told they're in.
        """

        payload = invite_tokens.verify(token)
        if payload is None:
            return None

        object_name, member_email = payload["object_name"], payload["email"]
        claim = self._repo.get(object_name)
        if claim is None:
            return None

        self._check_may_join(claim, member_email, authz_service)

        if any(member.email == member_email for member in claim.spec.members):
            return claim  # already a member, nothing to do

        if len(claim.spec.members) >= settings_logic_service.max_team_size(claim.spec.owner_email):
            logger.warning(
                f"{member_email} could not join '{object_name}': team-size quota reached"
            )
            return None

        members = [*claim.spec.members, Member(email=member_email)]
        claim = self._repo.add_member(object_name, members, member_email)
        logger.info(f"{member_email} accepted invite to cluster '{object_name}'")

        return claim

    def _check_may_join(
        self, claim: VClusterClaim, email: str, authz_service: AuthzService
    ) -> None:
        if permissions_of(email, authz_service).role_allows(Action.JOIN_CLUSTER):
            return

        reason = (
            Reason.RULES_UNAVAILABLE if authz_service.permission_rules() is None else Reason.ROLE
        )
        logger.warning(f"{email} may not join cluster '{claim.object_name}': {reason}")
        raise ActionNotAllowedError(claim, reason)

    def remove_member(
        self, object_name: str, perms: Permissions, member_email: str
    ) -> VClusterClaim | None:
        """Revoke a member's access, returns None if nothing was done."""

        claim = self._get_if_allowed(object_name, perms, Action.MANAGE_MEMBERS)
        if claim is None:
            return None

        members = [member for member in claim.spec.members if member.email != member_email]

        claim = self._repo.remove_member(object_name, members, member_email)
        logger.info(f"Removed {member_email} from cluster '{object_name}'")

        return claim

    def get_kubeconfig(self, object_name: str, perms: Permissions) -> tuple[str, str] | None:
        """Returns the VClusterClaim name and its vCluster kubeconfig for an allowed caller."""

        claim = self._get_if_allowed(object_name, perms, Action.CONNECT)
        if claim is None:
            return None

        kubeconfig = self._repo.get_kubeconfig(object_name)
        if kubeconfig is None:
            return None

        return claim.spec.name, kubeconfig

    def get_mounted_volume_contents(
        self, object_name: str, perms: Permissions
    ) -> tuple[str, bytes] | None:
        """
        Returns the VClusterClaim name and a tar archive of the data in
        its workload pods PVC volumes, for an allowed caller.
        """

        claim = self._get_if_allowed(object_name, perms, Action.DOWNLOAD_DATA)
        if claim is None:
            return None

        data = self._repo.get_mounted_volume_contents(object_name)
        if data is None:
            return None

        return claim.spec.name, data

    def _mark_renewed(self, object_name: str) -> None:
        """Renews a VClusterClaim after the owner was notified about expiration, clearing any pending warnings."""

        now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        self._repo.patch_annotations(
            object_name,
            {
                ExpiryAnnotation.RENEWED_AT: now,
                ExpiryAnnotation.SLEEP_WARNING: None,
                ExpiryAnnotation.EXPIRED: None,
                ExpiryAnnotation.DELETION_WARNING: None,
            },
        )

    def renew(self, object_name: str, perms: Permissions) -> VClusterClaim | None:
        """Keep-alive click from the portal UI, returns the claim or None if nothing was done."""

        claim = self._get_if_allowed(object_name, perms, Action.RENEW)
        if claim is None:
            return None

        self._mark_renewed(object_name)
        logger.info(f"{perms.email} renewed cluster '{object_name}'")

        return claim

    def confirm_keep_alive(self, token: str, authz_service: AuthzService) -> VClusterClaim | None:
        """
        Renews a cluster from a signed keep-alive token (sent by the inactivity job's warning
        emails), clearing any pending warnings. The link acts for the owner, so it needs the
        owner's own RENEW permission, which a frozen cluster doesn't have.

        Returns None if the token is invalid/expired or the cluster is gone, raises
        ActionNotAllowedError if the rules don't allow it.
        """

        payload = keep_alive_tokens.verify(token)
        if payload is None:
            return None

        object_name = payload["object_name"]
        claim = self._repo.get(object_name)
        if claim is None:
            return None

        owner = permissions_of(claim.spec.owner_email, authz_service, sub=claim.spec.owner_subject)
        reason = owner.why_not(Action.RENEW, claim)
        if reason is not None and owner.is_frozen(claim):
            # The owner's role check fails first, but being frozen is what the user needs to know
            reason = Reason.FROZEN
        if reason is not None:
            logger.warning(f"Keep-alive link for '{object_name}' refused: {reason}")
            raise ActionNotAllowedError(claim, reason)

        self._mark_renewed(object_name)

        logger.info(f"Cluster '{object_name}' renewed via keep-alive link")

        return claim


class VClusterClaimAdminService:
    def __init__(self, repo: VClusterClaimRepository | None = None) -> None:
        self._repo = repo or VClusterClaimRepository()

    def list_all(self) -> list[VClusterClaim]:
        """Every VClusterClaim across all users."""
        return self._repo.list_all()

    def get(self, object_name: str) -> VClusterClaim | None:
        return self._repo.get(object_name)

    def get_control_plane_logs(self, object_name: str, tail_lines: int = 200) -> str | None:
        """Logs of the vcluster control-plane pod, or None if it isn't up yet."""
        return self._repo.get_control_plane_logs(object_name, tail_lines)

    def set_state(self, object_name: str, state: State) -> VClusterClaim | None:
        """Sleep/wake any cluster, regardless of ownership. Returns None if it doesn't exist."""

        claim = self._repo.get(object_name)
        if claim is None:
            return None

        self._repo.patch_state(object_name, state)
        logger.info(f"Admin set cluster '{object_name}' to {state.value}")

        return claim

    def delete(self, object_name: str) -> VClusterClaim | None:
        """Delete any cluster, regardless of ownership. Returns None if it doesn't exist."""

        claim = self._repo.get(object_name)
        if claim is None:
            return None

        self._repo.delete(object_name)
        logger.info(f"Admin deleted cluster '{object_name}'")

        return claim

    def delete_all_for_owner(self, owner_email: str) -> int:
        """Delete every cluster owned by the given email. Returns the count deleted."""

        owner_email = owner_email.lower()
        owned = [
            claim
            for claim in self._repo.list_all()
            if claim.spec.owner_email.lower() == owner_email
        ]
        for claim in owned:
            self._repo.delete(claim.object_name)

        logger.info(f"Admin deleted all {len(owned)} cluster(s) owned by {owner_email}")
        return len(owned)

    def sleep_all_for_owner(self, owner_email: str) -> int:
        """Put every cluster owned by the given email to sleep. Returns the count put to sleep."""

        owner_email = owner_email.lower()
        awake = [
            claim
            for claim in self._repo.list_all()
            if claim.spec.owner_email.lower() == owner_email and claim.spec.state != State.SLEEPING
        ]
        for claim in awake:
            self._repo.patch_state(claim.object_name, State.SLEEPING)

        logger.info(f"Admin put {len(awake)} cluster(s) owned by {owner_email} to sleep")
        return len(awake)

    def get_kubeconfig(self, object_name: str) -> tuple[str, str] | None:
        """Returns the VClusterClaim name and its vCluster kubeconfig"""

        claim = self._repo.get(object_name)
        if claim is None:
            return None

        kubeconfig = self._repo.get_kubeconfig(object_name)
        if kubeconfig is None:
            return None

        return claim.spec.name, kubeconfig

    def get_mounted_volume_contents(
        self, object_name: str, admin_email: str
    ) -> tuple[str, bytes] | None:
        """
        Returns the VClusterClaim name and a tar archive of the data in its workload pods PVC
        volumes, for any cluster.
        """

        claim = self._repo.get(object_name)
        if claim is None:
            return None

        data = self._repo.get_mounted_volume_contents(object_name)
        if data is None:
            return None

        logger.info(
            f"Admin {admin_email} downloaded the data of cluster '{object_name}' "
            f"(owner {claim.spec.owner_email})"
        )
        return claim.spec.name, data
