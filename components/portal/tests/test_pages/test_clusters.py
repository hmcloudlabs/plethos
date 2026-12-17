from dataclasses import replace
from datetime import UTC, datetime, timedelta
from unittest.mock import create_autospec
import pytest
from markupsafe import escape

from auth import User, require_user
from conftest import make_test_client
from config import config
from kube.settings_logic_service import SettingsLogicService
from kube.vclusterclaim_model import ExpiryAnnotation
from kube.vclusterclaim_repository import VClusterClaimAlreadyExistsError
from kube.vclusterclaim_service import ActionNotAllowedError, VClusterClaimUserService
from main import app
from mailer import EmailDeliveryError
from pages.clusters import (
    _pending_renewal,
    _validate_new_cluster,
    get_authz_service,
    get_settings_logic_service,
    get_vcc_user_service,
)
from permissions import Reason
from roles import Role
from shared.vclusterclaim import Member, Phase, State, VClusterClaimStatus
from templating import templates
from utils import KUBECONFIG_NOT_READY_MESSAGE, NO_VOLUME_DATA_MESSAGE


@pytest.fixture(autouse=True)
def _roles_everywhere(use_roles_everywhere):
    """Roles come from the `roles` fixture, also for AuthzService instances built in templates."""


@pytest.fixture
def user():
    return User(sub="user-1-sub", email="bob@example.com", name="bob")


@pytest.fixture
def make_owned_claim(make_vcluster_claim, user):

    return lambda **kwargs: make_vcluster_claim(
        **{"owner_subject": user.sub, "owner_email": user.email, **kwargs}
    )


@pytest.fixture
def make_shared_claim(make_vcluster_claim, user):

    return lambda **kwargs: make_vcluster_claim(**{"members": [Member(email=user.email)], **kwargs})


@pytest.fixture
def vcc_service(make_owned_claim, make_shared_claim):
    service = create_autospec(VClusterClaimUserService, instance=True)

    service.list_for_owner.return_value = [make_owned_claim(name="owned-cluster")]
    service.list_shared_with.return_value = [make_shared_claim(name="shared-cluster")]
    return service


@pytest.fixture
def settings_logic_service():
    service = create_autospec(SettingsLogicService, instance=True)
    service.max_clusters_per_user.return_value = 5
    service.expiry_period_days.return_value = 90
    service.max_team_size.return_value = 5
    return service


@pytest.fixture
def client(user, vcc_service, settings_logic_service, authz_service):
    app.dependency_overrides[require_user] = lambda: user
    app.dependency_overrides[get_vcc_user_service] = lambda: vcc_service
    app.dependency_overrides[get_settings_logic_service] = lambda: settings_logic_service
    app.dependency_overrides[get_authz_service] = lambda: authz_service

    yield make_test_client("/clusters")
    app.dependency_overrides.clear()


class TestListClusters:
    def test_shows_owned_and_shared_clusters(self, client):
        res = client.get("/clusters")

        assert "owned-cluster" in res.text
        assert "shared-cluster" in res.text


class TestSharedClustersGroupedForLecturers:
    """Lecturers see shared clusters grouped by owner and can filter for needing attention."""

    @pytest.fixture
    def shared_claims(self, vcc_service, make_vcluster_claim):
        errored = make_vcluster_claim(
            name="broken-cluster",
            owner_email="zoe@example.com",
            status=VClusterClaimStatus(phase=Phase.ERROR),
        )
        warned = make_vcluster_claim(
            name="expiring-cluster",
            owner_email="adam@example.com",
            annotations={
                ExpiryAnnotation.RENEWED_AT: "2024-01-01T00:00:00Z",
                ExpiryAnnotation.SLEEP_WARNING: "True",
            },
        )
        healthy = make_vcluster_claim(name="healthy-cluster", owner_email="adam@example.com")
        vcc_service.list_shared_with.return_value = [errored, warned, healthy]

    @pytest.fixture
    def as_lecturer(self, user, roles):
        roles[user.email] = Role.LECTURER

    def test_the_filter_has_an_info_button(self, client, as_lecturer, shared_claims):
        res = client.get("/clusters/shared/list")

        filter_bar = res.text[res.text.index("Needs attention (") :][:600]
        assert 'popovertarget="attention-help"' in filter_bar
        assert 'id="attention-help"' not in res.text

    def test_the_popover_explains_needs_attention(self, client, as_lecturer, shared_claims):
        res = client.get("/clusters")

        popover = res.text[res.text.index('id="attention-help"') :]
        assert popover.index('id="attention-help"') == 0
        assert res.text.index('id="attention-help"') > res.text.index('id="shared-cluster-list"')
        assert "expire soon or have already expired" in popover
        assert "because their owner was suspended" in popover
        assert "A cluster that just sleeps isn" in popover

    def test_default_users_get_neither_filter_nor_popover(self, client, shared_claims):
        res = client.get("/clusters")

        assert 'popovertarget="attention-help"' not in res.text
        assert 'id="attention-help"' not in res.text

    def test_groups_the_clusters_by_owner(self, client, as_lecturer, shared_claims):
        res = client.get("/clusters/shared/list")

        assert res.text.index("adam@example.com") < res.text.index("zoe@example.com")
        assert "2 clusters" in res.text
        assert "1 cluster" in res.text
        assert "<th>Owner</th>" not in res.text

    def test_flags_how_many_clusters_of_an_owner_need_attention(
        self, client, as_lecturer, shared_claims
    ):
        res = client.get("/clusters/shared/list")

        assert res.text.count("1 needs attention") == 2

    def test_offers_the_filter_with_counts(self, client, as_lecturer, shared_claims):
        res = client.get("/clusters/shared/list")

        assert "All (3)" in res.text
        assert "Needs attention (2)" in res.text

    def test_the_filter_keeps_only_clusters_needing_attention(
        self, client, as_lecturer, shared_claims
    ):
        res = client.get("/clusters/shared/list", params={"attention": "1"})

        assert "broken-cluster" in res.text
        assert "expiring-cluster" in res.text
        assert "healthy-cluster" not in res.text

    def test_the_filter_survives_the_poll_and_can_be_switched_off(
        self, client, as_lecturer, shared_claims
    ):
        client.get("/clusters/shared/list", params={"attention": "1"})

        assert "healthy-cluster" not in client.get("/clusters/shared/list").text
        assert (
            "healthy-cluster" in client.get("/clusters/shared/list", params={"attention": "0"}).text
        )
        assert "healthy-cluster" in client.get("/clusters/shared/list").text

    def test_the_link_from_the_home_page_opens_the_filtered_page(
        self, client, as_lecturer, shared_claims
    ):
        res = client.get("/clusters", params={"attention": "1"})

        assert "broken-cluster" in res.text
        assert "healthy-cluster" not in res.text

    def test_locked_clusters_of_suspended_owners_need_attention(
        self, client, as_lecturer, vcc_service, make_vcluster_claim, roles
    ):
        roles["olga@example.com"] = Role.SUSPENDED
        vcc_service.list_shared_with.return_value = [
            make_vcluster_claim(
                name="locked-cluster",
                owner_email="olga@example.com",
                state=State.SLEEPING,
                status=VClusterClaimStatus(phase=Phase.SLEEPING),
            ),
            make_vcluster_claim(
                name="sleeping-cluster",
                owner_email="adam@example.com",
                state=State.SLEEPING,
                status=VClusterClaimStatus(phase=Phase.SLEEPING),
            ),
        ]

        res = client.get("/clusters/shared/list", params={"attention": "1"})

        assert "locked-cluster" in res.text
        assert "sleeping-cluster" not in res.text
        assert "Needs attention (1)" in res.text

    def test_says_so_when_nothing_needs_attention(
        self, client, as_lecturer, vcc_service, make_vcluster_claim
    ):
        vcc_service.list_shared_with.return_value = [make_vcluster_claim(name="healthy-cluster")]

        res = client.get("/clusters/shared/list", params={"attention": "1"})

        assert "No shared clusters need attention." in res.text

    def test_default_users_keep_the_plain_table(self, client, shared_claims):
        res = client.get("/clusters/shared/list", params={"attention": "1"})

        assert "<th>Owner</th>" in res.text
        assert "Needs attention" not in res.text
        assert "healthy-cluster" in res.text  # for lecturers only


class TestClusterListHidesActionsForSuspendedUsers:
    def test_hides_create_and_mutating_actions(self, client, user, roles):
        roles[user.email] = Role.SUSPENDED

        res = client.get("/clusters")

        assert "owned-cluster" in res.text
        assert "create cluster" not in res.text
        assert "Kubeconfig" not in res.text

    def test_has_no_delete_button_instead_of_a_disabled_one(self, client, user, roles):
        roles[user.email] = Role.SUSPENDED

        res = client.get("/clusters")

        assert "owned-cluster" in res.text
        assert "btn-danger" not in res.text


class TestSharedClusterOfSuspendedOwnerIsLocked:
    def test_shows_locked_instead_of_actions(self, client, roles):
        roles["owner@example.com"] = Role.SUSPENDED

        res = client.get("/clusters/shared/list")

        assert "shared-cluster" in res.text
        assert "Locked" in res.text
        assert "Kubeconfig" not in res.text
        assert "this cluster can&#39;t be used in Plethos for now" in res.text or (
            "this cluster can't be used in Plethos for now" in res.text
        )

    def test_other_shared_clusters_keep_their_actions(self, client):
        res = client.get("/clusters/shared/list")

        assert "Locked" not in res.text
        assert "Kubeconfig" in res.text


class TestRowActionsFollowThePermissions:
    def test_the_owner_can_delete_and_manage_members(self, client):
        res = client.get("/clusters/list")

        assert 'data-bs-target="#delete-modal-u123-owned-cluster"' in res.text
        assert 'aria-label="Manage members"' in res.text
        assert "Kubeconfig" in res.text

    def test_a_member_can_connect_but_not_delete_or_manage_members(self, client):
        res = client.get("/clusters/shared/list")

        assert "Kubeconfig" in res.text
        assert "Delete cluster" not in res.text
        assert "delete-modal-" not in res.text
        assert 'aria-label="Manage members"' not in res.text

    def test_no_actions_on_a_cluster_the_user_has_no_relation_to(
        self, client, vcc_service, make_vcluster_claim
    ):
        vcc_service.list_for_owner.return_value = [
            make_vcluster_claim(owner_subject="someone-else")
        ]

        res = client.get("/clusters/list")

        assert "Kubeconfig" not in res.text
        assert 'title="Delete cluster"' not in res.text


class TestReadOnlyNotice:
    @pytest.fixture
    def support_email(self, monkeypatch):
        monkeypatch.setitem(
            templates.env.globals, "config", replace(config, support_email="admins@example.com")
        )
        return "admins@example.com"

    @pytest.fixture
    def as_suspended(self, user, roles):
        roles[user.email] = Role.SUSPENDED

    def test_the_clusters_page_explains_the_read_only_access_and_who_to_email(
        self, client, as_suspended, support_email
    ):
        res = client.get("/clusters")

        assert "Your account has read-only access" in res.text
        assert (
            'href="mailto:admins@example.com?subject=Access%20request%20for%20bob%40example.com"'
            in res.text
        )

    def test_without_a_configured_address_it_still_says_to_contact_the_admins(
        self, client, as_suspended, monkeypatch
    ):
        monkeypatch.setitem(templates.env.globals, "config", replace(config, support_email=""))

        res = client.get("/clusters")

        assert "contact the platform admins" in res.text
        assert "mailto:" not in res.text

    def test_the_empty_state_names_the_read_only_access(self, client, vcc_service, as_suspended):
        vcc_service.list_for_owner.return_value = []

        res = client.get("/clusters/list")

        assert "This account has read-only access" in res.text

    def test_default_users_get_no_notice_and_the_regular_empty_state(
        self, client, vcc_service, support_email
    ):
        vcc_service.list_for_owner.return_value = []

        page = client.get("/clusters").text
        empty = client.get("/clusters/list").text

        assert "read-only access" not in page
        assert "have any clusters yet." in empty
        assert "This account has read-only access" not in empty


class TestDisabledActionsExplainThemselves:
    def test_a_cluster_that_is_being_deleted_has_a_disabled_delete_button_with_the_reason(
        self, client, vcc_service, make_owned_claim
    ):
        vcc_service.list_for_owner.return_value = [
            make_owned_claim(name="going-away", status=VClusterClaimStatus(phase=Phase.DELETING))
        ]

        res = client.get("/clusters/list")

        assert "dropdown-item--unavailable" in res.text
        assert "This cluster is already being deleted" in res.text
        assert 'data-bs-target="#delete-modal-' not in res.text

    def test_the_sleep_button_says_why_it_is_disabled(self, client, vcc_service, make_owned_claim):
        vcc_service.list_for_owner.return_value = [
            make_owned_claim(
                name="starting-up", status=VClusterClaimStatus(phase=Phase.PROVISIONING)
            )
        ]

        res = client.get("/clusters/list")

        assert f'title="{escape("Not available in the cluster's current state")}"' in res.text

    def test_unavailable_actions_are_grey_locked_and_not_links(
        self, client, vcc_service, make_owned_claim
    ):
        vcc_service.list_for_owner.return_value = [
            make_owned_claim(
                name="starting-up", status=VClusterClaimStatus(phase=Phase.PROVISIONING)
            )
        ]

        res = client.get("/clusters/list")

        assert res.text.count("btn-unavailable") == 2
        assert res.text.count("dropdown-item--unavailable") == 1
        assert 'title="Available once the cluster is ready"' in res.text
        assert "Available while the cluster is running" in res.text
        assert "/kubeconfig" not in res.text
        assert "/data" not in res.text

    def test_available_actions_are_not_marked_unavailable(
        self, client, vcc_service, make_owned_claim
    ):
        vcc_service.list_for_owner.return_value = [
            make_owned_claim(
                name="up",
                status=VClusterClaimStatus(phase=Phase.RUNNING),
            )
        ]

        res = client.get("/clusters/list")

        assert "btn-unavailable" not in res.text


class TestRowActionsLockWhileRunning:
    def _locking_triggers(self, html: str) -> int:
        return html.count('hx-disabled-elt="closest fieldset"')

    def test_sleep_and_delete_lock_the_row_from_their_confirm_modals(
        self, client, vcc_service, make_owned_claim
    ):
        vcc_service.list_for_owner.return_value = [
            make_owned_claim(name="running", status=VClusterClaimStatus(phase=Phase.RUNNING))
        ]

        res = client.get("/clusters/list")

        assert '<fieldset class="row-actions' in res.text
        assert self._locking_triggers(res.text) == 2
        assert res.text.count('hx-indicator="closest tr"') == 2

    def test_wake_locks_the_row(self, client, vcc_service, make_owned_claim):
        vcc_service.list_for_owner.return_value = [
            make_owned_claim(
                name="asleep",
                state=State.SLEEPING,
                status=VClusterClaimStatus(phase=Phase.SLEEPING),
            )
        ]

        res = client.get("/clusters/list")

        # Wake + Delete
        assert self._locking_triggers(res.text) == 2

    def test_keep_alive_locks_the_row(self, client, vcc_service, make_owned_claim):
        vcc_service.list_for_owner.return_value = [
            make_owned_claim(
                name="expiring",
                status=VClusterClaimStatus(phase=Phase.RUNNING),
                annotations={ExpiryAnnotation.SLEEP_WARNING: "2024-01-01T00:00:00Z"},
            )
        ]

        res = client.get("/clusters/list")

        # Keep alive + Delete
        assert self._locking_triggers(res.text) == 2

    def test_the_poll_waits_while_a_row_action_is_running(self, client):
        res = client.get("/clusters/list")

        assert "#cluster-list .htmx-request" in res.text


class TestAdminNavLink:
    @pytest.mark.parametrize(
        ("role", "visible"),
        [
            (Role.SUSPENDED, False),
            (Role.DEFAULT, False),
            (Role.LECTURER, False),
            (Role.ADMIN, True),
        ],
    )
    def test_only_admins_see_the_admin_link(self, client, user, role, visible, roles):
        roles[user.email] = role

        res = client.get("/clusters")

        assert ('href="/admin"' in res.text) is visible


class TestCreateCluster:
    def test_rejects_an_invalid_name(self, client, vcc_service):
        client.post("/clusters", data={"name": "Invalid_Name!"})

        vcc_service.create.assert_not_called()

    def test_rejects_when_quota_is_reached(
        self, client, vcc_service, settings_logic_service, make_owned_claim
    ):
        settings_logic_service.max_clusters_per_user.return_value = 1
        vcc_service.list_for_owner.return_value = [make_owned_claim()]

        client.post("/clusters", data={"name": "test-cluster"})

        vcc_service.create.assert_not_called()

    def test_creates_the_cluster_when_valid(
        self, client, vcc_service, settings_logic_service, user
    ):
        settings_logic_service.max_clusters_per_user.return_value = 5

        client.post("/clusters", data={"name": "test-cluster"})

        vcc_service.create.assert_called_once()
        assert vcc_service.create.call_args.args[0] == user.sub
        assert vcc_service.create.call_args.args[2] == "test-cluster"

    def test_rejects_a_duplicate_name(self, client, vcc_service, settings_logic_service):
        settings_logic_service.max_clusters_per_user.return_value = 5
        vcc_service.create.side_effect = VClusterClaimAlreadyExistsError("u123-test-cluster")

        res = client.post("/clusters", data={"name": "test-cluster"})

        assert "already have a cluster" in res.text


class TestClusterInvitation:
    def test_rejects_inviting_yourself(self, client, vcc_service, user, make_vcluster_claim):
        vcc_service.get.return_value = make_vcluster_claim(owner_subject=user.sub)

        res = client.post("/clusters/u123-test-cluster/members", data={"email": user.email})

        assert "add yourself" in res.text
        vcc_service.invite_member.assert_not_called()

    def test_rejects_invalid_email(self, client, vcc_service, user, make_vcluster_claim):
        vcc_service.get.return_value = make_vcluster_claim(owner_subject=user.sub)

        res = client.post("/clusters/u123-test-cluster/members", data={"email": "not-an-email"})

        assert "Enter a valid email address" in res.text
        vcc_service.invite_member.assert_not_called()

    def test_rejects_when_team_quota_is_reached(
        self, client, vcc_service, settings_logic_service, user, make_vcluster_claim
    ):
        vcc_service.get.return_value = make_vcluster_claim(
            owner_subject=user.sub, members=[Member(email="existing@example.com")]
        )

        settings_logic_service.max_team_size.return_value = 1

        res = client.post("/clusters/u123-test-cluster/members", data={"email": "new@example.com"})

        assert "maximum of 1 shared member" in res.text
        vcc_service.invite_member.assert_not_called()

    def test_sends_invite_email_on_success(
        self, client, vcc_service, settings_logic_service, user, make_vcluster_claim, monkeypatch
    ):
        claim = make_vcluster_claim(owner_subject=user.sub)
        vcc_service.get.return_value = claim
        settings_logic_service.max_team_size.return_value = 5
        vcc_service.invite_member.return_value = (claim, "some-token")

        sent_email_args = {}
        monkeypatch.setattr(
            "pages.clusters.send_email", lambda **mail_args: sent_email_args.update(mail_args)
        )

        res = client.post("/clusters/u123-test-cluster/members", data={"email": "new@example.com"})

        assert sent_email_args["to"] == "new@example.com"
        assert "some-token" in sent_email_args["body"]
        assert "Invite sent to new@example.com" in res.text

    def test_shows_an_error_if_the_invite_email_could_not_be_sent(
        self, client, vcc_service, settings_logic_service, user, make_vcluster_claim, monkeypatch
    ):
        claim = make_vcluster_claim(owner_subject=user.sub)
        vcc_service.get.return_value = claim
        settings_logic_service.max_team_size.return_value = 5
        vcc_service.invite_member.return_value = (claim, "some-token")

        def failed_email(**mail_args):
            raise EmailDeliveryError("smtp is down")

        monkeypatch.setattr("pages.clusters.send_email", failed_email)

        res = client.post("/clusters/u123-test-cluster/members", data={"email": "new@example.com"})

        assert "Could not send the invite email" in res.text

    def test_accepting_invalid_invite_token_shows_error_message(self, client, vcc_service):
        vcc_service.accept_invite.return_value = None

        res = client.get("/invites/accept", params={"token": "invalid-tokeen"})

        assert "invalid or has expired" in res.text

    def test_accepting_valid_token_shows_success_message(
        self, client, vcc_service, make_vcluster_claim
    ):
        vcc_service.accept_invite.return_value = make_vcluster_claim()

        res = client.get("/invites/accept", params={"token": "good-token"})

        assert "You now have access" in res.text


class TestInvitesForAccountsThatMayNotJoin:
    @pytest.fixture
    def owned_claim(self, vcc_service, make_owned_claim):
        claim = make_owned_claim()
        vcc_service.get.return_value = claim
        return claim

    @pytest.mark.parametrize(
        ("reason", "role", "message"),
        [
            (Reason.ROLE, Role.SUSPENDED, "This account is suspended, so it can&#39;t be invited."),
            (
                Reason.ROLE,
                Role.DEFAULT,
                "This person&#39;s role doesn&#39;t allow joining clusters.",
            ),
            (Reason.RULES_UNAVAILABLE, Role.DEFAULT, "Inviting isn&#39;t possible right now."),
        ],
    )
    def test_inviting_is_refused_with_the_reason(
        self,
        client,
        vcc_service,
        settings_logic_service,
        owned_claim,
        monkeypatch,
        roles,
        reason,
        role,
        message,
    ):
        roles["olga@example.com"] = role
        settings_logic_service.max_team_size.return_value = 5
        vcc_service.invite_member.side_effect = ActionNotAllowedError(owned_claim, reason)
        sent = []
        monkeypatch.setattr("pages.clusters.send_email", lambda **mail: sent.append(mail))

        res = client.post(
            f"/clusters/{owned_claim.object_name}/members", data={"email": "olga@example.com"}
        )

        assert message in res.text
        assert sent == []

    @pytest.mark.parametrize(
        ("reason", "message"),
        [
            (Reason.ROLE, "This account has read-only access, so it can&#39;t join clusters."),
            (Reason.RULES_UNAVAILABLE, "This invite couldn&#39;t be accepted right now."),
        ],
    )
    def test_accepting_is_refused_with_an_explanation(
        self, client, vcc_service, make_vcluster_claim, reason, message
    ):
        vcc_service.accept_invite.side_effect = ActionNotAllowedError(make_vcluster_claim(), reason)

        res = client.get("/invites/accept", params={"token": "some-token"})

        assert message in res.text
        assert "You now have access" not in res.text


class TestInviteALecturer:
    @pytest.fixture
    def owned_claim(self, vcc_service, user, make_vcluster_claim):
        claim = make_vcluster_claim(owner_subject=user.sub, owner_email=user.email)
        vcc_service.get.return_value = claim
        return claim

    def test_offers_only_lecturers_in_the_picker(self, client, owned_claim, roles):
        roles.update(
            {
                "ted@example.com": Role.LECTURER,
                "ada@example.com": Role.ADMIN,
                "olga@example.com": Role.SUSPENDED,
            }
        )

        res = client.get(f"/clusters/{owned_claim.object_name}/members")

        assert "Invite a lecturer" in res.text
        assert '<option value="ted@example.com">' in res.text
        assert "ada@example.com" not in res.text
        assert "olga@example.com" not in res.text

    def test_greys_out_the_picker_when_there_are_no_lecturers(self, client, owned_claim, roles):
        roles["ada@example.com"] = Role.ADMIN

        res = client.get(f"/clusters/{owned_claim.object_name}/members")

        assert "Invite a lecturer" in res.text
        assert "<option selected>No other lecturers to invite</option>" in res.text
        assert res.text.count('name="email"') == 1

    def test_says_when_all_lecturers_already_have_access(
        self, client, vcc_service, user, make_vcluster_claim, roles
    ):
        claim = make_vcluster_claim(
            owner_subject=user.sub,
            owner_email=user.email,
            members=[Member(email="ted@example.com")],
        )
        vcc_service.get.return_value = claim
        roles["ted@example.com"] = Role.LECTURER

        res = client.get(f"/clusters/{claim.object_name}/members")

        assert "<option selected>All lecturers already have access</option>" in res.text

    def test_leaves_out_lecturers_who_already_have_access(
        self, client, vcc_service, user, make_vcluster_claim, roles
    ):
        claim = make_vcluster_claim(
            owner_subject=user.sub,
            owner_email=user.email,
            members=[Member(email="Ted@Example.com")],
        )
        vcc_service.get.return_value = claim
        roles.update(
            {
                "ted@example.com": Role.LECTURER,
                "sam@example.com": Role.LECTURER,
            }
        )

        res = client.get(f"/clusters/{claim.object_name}/members")

        assert '<option value="sam@example.com">' in res.text
        assert '<option value="ted@example.com">' not in res.text

    def test_leaves_out_the_owner_when_they_are_a_lecturer(self, client, owned_claim, user, roles):
        roles[user.email] = Role.LECTURER

        res = client.get(f"/clusters/{owned_claim.object_name}/members")

        assert f'<option value="{user.email}">' not in res.text
        assert "<option selected>No other lecturers to invite</option>" in res.text

    def test_inviting_a_picked_lecturer_uses_the_regular_invite_flow(
        self, client, vcc_service, settings_logic_service, owned_claim, monkeypatch, roles
    ):
        settings_logic_service.max_team_size.return_value = 5
        roles["ted@example.com"] = Role.LECTURER
        vcc_service.invite_member.return_value = (owned_claim, "some-token")
        monkeypatch.setattr("pages.clusters.send_email", lambda **mail_args: None)

        res = client.post(
            f"/clusters/{owned_claim.object_name}/members", data={"email": "ted@example.com"}
        )

        vcc_service.invite_member.assert_called_once()
        assert "Invite sent to ted@example.com" in res.text


class TestRemovingAMemberAsksFirst:
    @pytest.fixture
    def claim_with_member(self, vcc_service, make_owned_claim):
        claim = make_owned_claim(members=[Member(email="anna@example.com")])
        vcc_service.get.return_value = claim
        return claim

    def test_the_trash_button_only_opens_a_confirmation(self, client, claim_with_member):
        res = client.get(f"/clusters/{claim_with_member.object_name}/members")

        trash_button, confirmation = res.text.split('<div class="collapse"', 1)
        trash_button = trash_button[trash_button.index('aria-label="Remove access for') :]
        assert 'data-bs-target="#remove-member-1"' in trash_button
        assert "hx-post" not in trash_button
        assert (
            "Remove anna@example.com? They can no longer open this cluster in Plethos."
            in confirmation
        )
        assert 'hx-post="/clusters/u123-test-cluster/members/remove"' in confirmation

    def test_the_trash_button_is_labelled_with_the_member(self, client, claim_with_member):
        res = client.get(f"/clusters/{claim_with_member.object_name}/members")

        assert 'aria-label="Remove access for anna@example.com"' in res.text

    def test_members_who_may_not_manage_get_no_remove_controls(
        self, client, vcc_service, make_shared_claim
    ):
        vcc_service.get.return_value = make_shared_claim(
            members=[Member(email="bob@example.com"), Member(email="anna@example.com")]
        )

        res = client.get("/clusters/u123-test-cluster/members")

        assert "Remove access" not in res.text
        assert 'class="collapse"' not in res.text


class TestManageMembersExplainsItself:
    @pytest.fixture
    def owned_claim(self, vcc_service, make_owned_claim):
        claim = make_owned_claim(members=[Member(email="anna@example.com")])
        vcc_service.get.return_value = claim
        return claim

    def test_says_what_members_can_and_cannot_do(self, client, owned_claim):
        res = client.get(f"/clusters/{owned_claim.object_name}/members")

        assert "Members can do everything you can, except delete the cluster" in res.text
        assert 'href="/explanations#sharing-a-cluster"' in res.text

    def test_the_email_field_says_which_address(self, client, owned_claim):
        res = client.get(f"/clusters/{owned_claim.object_name}/members")

        assert 'aria-describedby="member-email-help members-left-help"' in res.text
        help_text = res.text[res.text.index('id="member-email-help"') :][:200]
        assert "The address the person signs in to Plethos with" in help_text

    def test_the_lecturer_picker_says_why_to_invite(self, client, owned_claim, roles):
        roles["ted@example.com"] = Role.LECTURER

        res = client.get(f"/clusters/{owned_claim.object_name}/members")

        assert 'aria-describedby="invite-lecturer-help"' in res.text
        assert "Lecturers only see your cluster if you invite them." in res.text

    def test_says_how_many_members_are_left(self, client, owned_claim, settings_logic_service):
        settings_logic_service.max_team_size.return_value = 3

        res = client.get(f"/clusters/{owned_claim.object_name}/members")

        settings_logic_service.max_team_size.assert_called_with(owned_claim.spec.owner_email)
        assert "You can add 2 more members." in res.text
        email_form = res.text[res.text.index('type="email"') :]
        assert "Add</button>" in email_form
        assert "disabled>" not in email_form[: email_form.index("Add</button>")]

    def test_at_the_limit_inviting_is_disabled_with_the_reason(
        self, client, owned_claim, settings_logic_service, roles
    ):
        roles["ted@example.com"] = Role.LECTURER
        settings_logic_service.max_team_size.return_value = 1

        res = client.get(f"/clusters/{owned_claim.object_name}/members")

        assert "This cluster has reached its limit of 1 member. Remove one to invite" in res.text
        assert res.text.count('title="This cluster has reached its limit of 1 member"') == 2
        assert res.text.count('btn btn-sm btn-primary" disabled>') == 2

    def test_the_limit_is_also_shown_after_an_invite(
        self, client, owned_claim, settings_logic_service
    ):
        settings_logic_service.max_team_size.return_value = 1

        res = client.post(
            f"/clusters/{owned_claim.object_name}/members", data={"email": "new@example.com"}
        )

        assert "reached its limit of 1 member" in res.text


class TestActionBarHasOnePrimaryAction:
    @pytest.fixture(autouse=True)
    def _running(self, vcc_service, make_owned_claim, make_shared_claim):
        running = VClusterClaimStatus(phase=Phase.RUNNING)
        vcc_service.list_for_owner.return_value = [
            make_owned_claim(name="owned-cluster", status=running)
        ]
        vcc_service.list_shared_with.return_value = [
            make_shared_claim(name="shared-cluster", status=running)
        ]

    def test_kubeconfig_is_the_only_primary_action(self, client):
        res = client.get("/clusters/list")

        assert (
            'class="btn btn-sm btn-primary" title="File that connects kubectl to this cluster"'
            in res.text
        )
        assert res.text.count("btn-primary") == 1

    def test_sleep_is_blue_and_members_are_grey(self, client):
        res = client.get("/clusters/list")

        assert 'class="btn btn-sm btn-info"\n              title="Pauses the cluster' in res.text
        assert (
            'class="btn btn-sm btn-outline-secondary"\n'
            '              title="Manage members: invite your team or a lecturer"' in res.text
        )

    def test_data_and_delete_are_in_the_more_actions_menu(self, client):
        res = client.get("/clusters/list")

        menu = res.text[res.text.index('aria-label="More actions"') :]
        menu = menu[: menu.index("</ul>")]
        assert 'href="/clusters/u123-owned-cluster/data"' in menu
        assert 'data-bs-target="#delete-modal-u123-owned-cluster"' in menu
        assert "dropdown-item--danger" in menu

    def test_a_member_gets_only_data_in_the_menu(self, client):
        res = client.get("/clusters/shared/list")

        menu = res.text[res.text.index('aria-label="More actions"') :]
        menu = menu[: menu.index("</ul>")]
        assert "Download data" in menu
        assert "Delete cluster" not in menu
        assert "dropdown-divider" not in menu

    @pytest.mark.parametrize("path", ["/clusters/list", "/clusters/shared/list"])
    def test_the_poll_waits_while_a_menu_is_open(self, client, path):
        res = client.get(path)

        assert ".dropdown-menu.show" in res.text


class TestNameFieldExplainsItself:
    def test_the_field_has_a_visible_label(self, client):
        res = client.get("/clusters")

        assert '<label for="name" class="form-label">Cluster name</label>' in res.text

    def test_the_naming_rule_is_always_visible(self, client):
        res = client.get("/clusters")

        assert 'aria-describedby="name-help clusters-left-help"' in res.text
        help_text = res.text[res.text.index('id="name-help"') :]
        assert "Up to 32 lowercase letters, digits and hyphens" in help_text[:300]


class TestNewClusterExplainsWhatAClusterIsFor:
    def test_says_what_a_cluster_is_for(self, client):
        res = client.get("/clusters")

        card = res.text[res.text.index("New cluster") : res.text.index('id="name"')]
        assert "your own Kubernetes environment" in card
        assert "one per lecture or project" in card
        assert 'href="/explanations#cluster-expiration"' in card

    def test_names_the_owners_expiry_period(self, client, settings_logic_service, user):
        settings_logic_service.expiry_period_days.return_value = 180

        res = client.get("/clusters")

        settings_logic_service.expiry_period_days.assert_called_with(user.email)
        assert "It runs for 180 days" in res.text
        assert "renews it for another 180 days" in res.text

    def test_read_only_accounts_dont_see_it(self, client, roles, user):
        roles[user.email] = Role.SUSPENDED

        res = client.get("/clusters")

        assert "your own Kubernetes environment" not in res.text


class TestNewClusterShowsTheLimit:
    @pytest.mark.parametrize(
        ("max_clusters", "message"),
        [(3, "You can create 2 more clusters."), (2, "You can create 1 more cluster.")],
    )
    def test_says_how_many_clusters_are_left(
        self, client, vcc_service, settings_logic_service, make_owned_claim, max_clusters, message
    ):
        settings_logic_service.max_clusters_per_user.return_value = max_clusters
        vcc_service.list_for_owner.return_value = [make_owned_claim(name="a")]

        res = client.get("/clusters")

        assert message in res.text

    def test_at_the_limit_the_button_is_disabled_with_the_reason(
        self, client, vcc_service, settings_logic_service, make_owned_claim
    ):
        settings_logic_service.max_clusters_per_user.return_value = 1
        vcc_service.list_for_owner.return_value = [make_owned_claim(name="a")]

        res = client.get("/clusters")

        assert "You've reached your limit of 1 cluster. Delete one to create a new one." in res.text
        assert 'title="You\'ve reached your limit of 1 cluster"' in res.text
        assert 'btn btn-primary" disabled>' in res.text

    def test_below_the_limit_the_button_is_enabled(self, client):
        res = client.get("/clusters")

        assert "create cluster</button>" in res.text
        assert (
            "disabled>" not in res.text[res.text.index('id="name"') : res.text.index("name-help")]
        )

    def test_the_limit_is_the_users_own(self, client, settings_logic_service, user):
        client.get("/clusters")

        settings_logic_service.max_clusters_per_user.assert_called_with(user.email)


class TestStatusColumnExplainsTheStatuses:
    def test_the_header_has_an_info_button(self, client):
        res = client.get("/clusters/list")

        assert 'popovertarget="status-help"' in res.text
        assert 'aria-label="What the statuses mean"' in res.text

    def test_the_popover_lives_outside_the_polled_lists(self, client):
        res = client.get("/clusters")

        popover_at = res.text.index('id="status-help"')
        list_at = res.text.index('id="cluster-list"')
        shared_list_at = res.text.index('id="shared-cluster-list"')
        assert popover_at > list_at and popover_at > shared_list_at
        assert 'popover="auto"' in res.text[popover_at - 20 : popover_at + 80]

    def test_the_popover_is_never_part_of_a_poll_response(self, client):
        assert 'id="status-help"' not in client.get("/clusters/list").text

    @pytest.mark.parametrize(
        "status",
        ["Pending", "Provisioning", "Running", "Sleeping", "Waking", "Error", "Deleting"],
    )
    def test_explains_every_status(self, client, status):
        res = client.get("/clusters")

        popover = res.text[res.text.index('id="status-help"') :]
        assert f"<dt>{status}" in popover or f"{status}&hellip;</dt>" in popover

    def test_mentions_the_badge_message_and_links_the_explanation(self, client):
        res = client.get("/clusters")

        popover = res.text[res.text.index('id="status-help"') :]
        assert "Hover a status badge" in popover
        assert 'href="/explanations#cluster-status"' in popover

    def test_small_screens_get_the_button_by_the_heading(self, client):
        res = client.get("/clusters")

        heading = res.text[res.text.index("Your clusters") : res.text.index('id="cluster-list"')]
        assert 'popovertarget="status-help"' in heading


class TestExpiryPopoverExplainsKeepAlive:
    def test_sits_outside_the_polled_lists(self, client):
        res = client.get("/clusters")

        popover_at = res.text.index('id="expiry-help"')
        assert popover_at > res.text.index('id="shared-cluster-list"')
        assert 'id="expiry-help"' not in client.get("/clusters/list").text

    def test_explains_both_warnings_and_keep_alive(self, client):
        res = client.get("/clusters")

        popover = res.text[res.text.index('id="expiry-help"') :]
        assert "<dt>Expires soon</dt>" in popover
        assert "<dt>Expired</dt>" in popover
        assert "starts the cluster's full runtime again from today" in popover
        assert "An expired cluster stays asleep" in popover
        assert 'href="/explanations#cluster-expiration"' in popover


class TestPublicUrlExplainsItself:
    @pytest.fixture
    def list_one(self, client, vcc_service, make_owned_claim, monkeypatch):
        monkeypatch.setattr("pages.clusters.app_host", lambda name: f"{name}.lab.example.com")
        vcc_service.list_shared_with.return_value = []

        def _list(**kwargs):
            vcc_service.list_for_owner.return_value = [
                make_owned_claim(status=VClusterClaimStatus(phase=Phase.RUNNING), **kwargs)
            ]
            return client.get("/clusters/list").text

        return _list

    def test_the_globe_button_is_called_public_url(self, list_one):
        html = list_one()

        assert 'title="Public URL"' in html
        assert 'aria-label="Public URL"' in html
        assert "Expose application" not in html

    def test_a_taken_over_cluster_shows_the_globe_disabled_with_the_reason(self, list_one):
        html = list_one(v_cluster_version="0.11.1")

        assert 'title="Clusters taken over from the old portal have no public URL"' in html
        assert 'data-bs-target="#url-modal-' not in html

    def test_the_dialog_explains_the_http_service(self, list_one):
        html = list_one()

        dialog = html[html.index('id="url-modal-') :]
        assert 'popovertarget="http-help-u123-test-cluster"' in dialog
        popover = dialog[dialog.index('id="http-help-u123-test-cluster"') :]
        assert 'popover="auto"' in popover[:120]
        assert "It leads to the Service" in popover
        assert 'href="/explanations#exposing-an-application-publicly"' in popover

    def test_the_dialog_says_what_the_platform_shields(self, list_one):
        html = list_one()

        dialog = html[html.index('id="url-modal-') :]
        assert "Visitors only reach your <code>http</code> Service." in dialog


class TestRowActionsExplainThemselves:
    @pytest.fixture(autouse=True)
    def _running(self, vcc_service, make_owned_claim):
        running = VClusterClaimStatus(phase=Phase.RUNNING)
        vcc_service.list_for_owner.return_value = [
            make_owned_claim(name="owned-cluster", status=running)
        ]

    def test_kubeconfig_says_what_the_file_is_for(self, client):
        res = client.get("/clusters/list")

        assert 'title="File that connects kubectl to this cluster"' in res.text

    def test_download_data_says_what_is_in_it(self, client):
        res = client.get("/clusters/list")

        entry = res.text[res.text.index('href="/clusters/u123-owned-cluster/data"') :][:1500]
        assert 'aria-describedby="data-help-u123-owned-cluster"' in entry
        assert "your YAML files (Kubernetes resource definitions) are not included" in entry

    def test_the_sleep_dialog_names_what_doesnt_come_back(self, client):
        res = client.get("/clusters/list")

        dialog = res.text[res.text.index('id="sleep-modal-u123-owned-cluster"') :]
        assert "Its workloads are stopped, but its data is preserved." in dialog
        assert "without a Deployment, StatefulSet or Job don&#39;t come back" in dialog or (
            "without a Deployment, StatefulSet or Job don't come back" in dialog
        )
        assert (
            "public URL can&#39;t be reached" in dialog or "public URL can't be reached" in dialog
        )

    def test_the_members_button_says_whom_to_invite(self, client):
        res = client.get("/clusters/list")

        assert 'title="Manage members: invite your team or a lecturer"' in res.text
        assert 'aria-label="Manage members"' in res.text

    def test_sleep_says_what_it_does(self, client):
        res = client.get("/clusters/list")

        assert 'title="Pauses the cluster; its data is kept and Wake starts it again"' in res.text

    def test_wake_says_what_it_does(self, client, vcc_service, make_owned_claim):
        vcc_service.list_for_owner.return_value = [
            make_owned_claim(
                name="owned-cluster",
                state=State.SLEEPING,
                status=VClusterClaimStatus(phase=Phase.SLEEPING),
            )
        ]

        res = client.get("/clusters/list")

        assert 'title="Starts the cluster again; takes about a minute"' in res.text

    def test_visit_says_where_it_goes(self, client, monkeypatch):
        monkeypatch.setattr("pages.clusters.app_host", lambda name: f"{name}.lab.example.com")

        res = client.get("/clusters/list")

        assert 'title="Opens your app&#39;s public URL in a new tab"' in res.text or (
            'title="Opens your app\'s public URL in a new tab"' in res.text
        )

    def test_the_delete_dialog_says_members_lose_access(self, client):
        res = client.get("/clusters/list")

        dialog = res.text[res.text.index('id="delete-modal-u123-owned-cluster"') :]
        assert "and its members lose access." in dialog
        assert "Export data first" in dialog


class TestSharedListExplainsItself:
    def test_says_what_shared_clusters_are(self, client):
        res = client.get("/clusters")

        section = res.text[res.text.index("Clusters shared with you") :]
        intro = section[: section.index('id="shared-cluster-list"')]
        assert "Clusters someone invited you to. You can use them, but not delete them" in intro


class TestActionsColumnExplainsTheActions:
    def _actions_popover(self, html: str) -> str:
        popover = html[html.index('id="actions-help"') :]
        return popover[: popover.index("</div>\n</div>") if "</div>\n</div>" in popover else 4000]

    def test_the_header_has_an_info_button(self, client):
        res = client.get("/clusters/list")

        header = res.text[res.text.index('<th class="text-end">Actions') :][:300]
        assert 'popovertarget="actions-help"' in header
        assert 'id="actions-help"' not in res.text

    @pytest.mark.parametrize(
        "action",
        [
            "Kubeconfig",
            "Sleep",
            "Wake",
            "Keep alive",
            "Public URL",
            "Manage members",
            "More actions",
        ],
    )
    def test_the_popover_lists_every_action(self, client, action):
        res = client.get("/clusters")

        assert action in self._actions_popover(res.text)

    def test_the_popover_links_the_explanation(self, client):
        res = client.get("/clusters")

        assert res.text.index('id="actions-help"') > res.text.index('id="shared-cluster-list"')
        assert "A greyed-out button with a lock" in self._actions_popover(res.text)
        assert (
            'href="/explanations#managing-your-cluster"'
            in res.text[res.text.index('id="actions-help"') :]
        )

    def test_read_only_accounts_get_no_actions_explanation(self, client, user, roles):
        roles[user.email] = Role.SUSPENDED

        res = client.get("/clusters")

        assert "actions-help" not in res.text

    def test_small_screens_get_labelled_buttons_by_the_heading(self, client):
        res = client.get("/clusters")

        heading = res.text[res.text.index("Your clusters") : res.text.index('id="cluster-list"')]
        assert 'popovertarget="actions-help"' in heading
        assert '<span class="small">Actions</span>' in heading
        assert '<span class="small">Status</span>' in heading


class TestIconButtonsAreLabelled:
    def test_the_members_button_has_an_aria_label(self, client):
        res = client.get("/clusters/list")

        assert 'aria-label="Manage members"' in res.text


class TestEmptyListShowsTheWayIn:
    def test_links_the_form_and_the_first_cluster_how_to(self, client, vcc_service):
        vcc_service.list_for_owner.return_value = []

        res = client.get("/clusters/list")

        assert "any clusters yet" in res.text
        assert 'href="#name"' in res.text
        assert 'href="/how-tos/gp-a2"' in res.text

    def test_read_only_accounts_get_no_call_to_action(self, client, vcc_service, user, roles):
        roles[user.email] = Role.SUSPENDED
        vcc_service.list_for_owner.return_value = []

        res = client.get("/clusters/list")

        assert 'href="#name"' not in res.text
        assert "Create your first cluster" not in res.text

    def test_the_shared_list_has_no_call_to_action(self, client, vcc_service):
        vcc_service.list_shared_with.return_value = []

        res = client.get("/clusters/shared/list")

        assert "Create your first cluster" not in res.text

    def test_the_linked_how_to_exists(self, client):
        res = client.get("/how-tos/gp-a2")

        assert res.status_code == 200
        assert "Create your first cluster and connect to it" in res.text


class TestExpiryWarningSitsWithTheStatus:
    @pytest.fixture
    def list_one(self, client, vcc_service, settings_logic_service, make_owned_claim):
        settings_logic_service.expiry_period_days.return_value = 30
        vcc_service.list_shared_with.return_value = []

        def _list(annotations):
            vcc_service.list_for_owner.return_value = [
                make_owned_claim(
                    status=VClusterClaimStatus(phase=Phase.RUNNING), annotations=annotations
                )
            ]
            status_cell, actions = client.get("/clusters/list").text.split('class="cell-actions"')
            return status_cell[status_cell.index('class="cell-status"') :], actions

        return _list

    def test_a_soon_expiring_cluster_says_so_under_its_status(self, list_one):
        status, actions = list_one({ExpiryAnnotation.SLEEP_WARNING: "True"})

        assert "Expires soon, will be deleted on" in status
        assert "will be deleted" not in actions

    def test_an_expired_cluster_says_so_under_its_status(self, list_one):
        status, _ = list_one({ExpiryAnnotation.EXPIRED: "True"})

        assert "Expired, will be deleted on" in status

    def test_the_warning_has_an_info_button(self, list_one):
        status, _ = list_one({ExpiryAnnotation.SLEEP_WARNING: "True"})

        warning = status[status.index('class="expiry-note') :]
        assert 'popovertarget="expiry-help"' in warning
        assert 'aria-label="What expiry and Keep alive mean"' in warning

    def test_keep_alive_says_what_it_does(self, list_one):
        _, actions = list_one({ExpiryAnnotation.SLEEP_WARNING: "True"})

        assert 'title="Starts this cluster\'s runtime again from today"' in actions

    def test_keep_alive_is_a_primary_button_next_to_delete_only(self, list_one):
        _, actions = list_one({ExpiryAnnotation.SLEEP_WARNING: "True"})

        keep_alive = actions[: actions.index("Keep alive")]
        keep_alive = keep_alive[keep_alive.rindex("<button") :]
        assert "btn-primary" in keep_alive
        assert "btn-danger" not in keep_alive
        assert "/kubeconfig" not in actions
        assert 'data-bs-target="#delete-modal-u123-test-cluster"' in actions

    def test_no_note_without_a_warning(self, list_one):
        status, actions = list_one({})

        assert "expiry-note" not in status
        assert "Keep alive" not in actions


class TestDeleteOffersExport:
    def test_running_cluster_links_the_export(self, client, vcc_service, make_owned_claim):
        vcc_service.list_for_owner.return_value = [
            make_owned_claim(status=VClusterClaimStatus(phase=Phase.RUNNING))
        ]
        vcc_service.list_shared_with.return_value = []

        res = client.get("/clusters/list")

        _, delete_modal = res.text.split('id="delete-modal-u123-test-cluster"', 1)
        assert 'href="/clusters/u123-test-cluster/data"' in delete_modal
        assert "Export data first" in delete_modal

    def test_sleeping_cluster_has_no_export_link(self, client, vcc_service, make_owned_claim):
        vcc_service.list_for_owner.return_value = [
            make_owned_claim(state=State.SLEEPING, status=VClusterClaimStatus(phase=Phase.SLEEPING))
        ]
        vcc_service.list_shared_with.return_value = []

        res = client.get("/clusters/list")

        assert 'id="delete-modal-u123-test-cluster"' in res.text
        assert "Export data first" not in res.text
        assert "To export its data first, wake it up." in res.text

    def test_running_cluster_does_not_ask_to_wake_it(self, client, vcc_service, make_owned_claim):
        vcc_service.list_for_owner.return_value = [
            make_owned_claim(status=VClusterClaimStatus(phase=Phase.RUNNING))
        ]
        vcc_service.list_shared_with.return_value = []

        res = client.get("/clusters/list")

        assert "wake it up" not in res.text


class TestKeepClusterAlive:
    def test_confirming_invalid_token_shows_error_message(self, client, vcc_service):
        vcc_service.confirm_keep_alive.return_value = None

        res = client.get("/keep-alive/confirm", params={"token": "invalid-token"})

        assert "invalid or has expired" in res.text

    def test_confirming_valid_token_shows_success_message(
        self, client, vcc_service, make_vcluster_claim
    ):
        vcc_service.confirm_keep_alive.return_value = make_vcluster_claim()

        res = client.get("/keep-alive/confirm", params={"token": "good-token"})

        assert "marked as active" in res.text

    @pytest.mark.parametrize(
        ("reason", "message"),
        [
            (Reason.FROZEN, "is locked because its owner&#39;s account is restricted"),
            (Reason.RULES_UNAVAILABLE, "couldn&#39;t be kept alive right now"),
            (Reason.ROLE, "can&#39;t be kept alive with this link"),
        ],
    )
    def test_a_refused_link_says_why(
        self, client, vcc_service, make_vcluster_claim, reason, message
    ):
        vcc_service.confirm_keep_alive.side_effect = ActionNotAllowedError(
            make_vcluster_claim(name="locked-cluster"), reason
        )

        res = client.get("/keep-alive/confirm", params={"token": "good-token"})

        assert "Cluster &#39;locked-cluster&#39; " + message in res.text
        assert "marked as active" not in res.text


class TestDownloadKubeconfig:
    def test_shows_error_message_when_not_available(self, client, vcc_service):
        vcc_service.get_kubeconfig.return_value = None

        res = client.get("/clusters/u123-test-cluster/kubeconfig")

        assert escape(KUBECONFIG_NOT_READY_MESSAGE) in res.text

    def test_returns_kubeconfig_as_a_download(self, client, vcc_service):
        vcc_service.get_kubeconfig.return_value = ("test-cluster", "apiVersion: v1")

        res = client.get("/clusters/u123-test-cluster/kubeconfig")

        assert res.status_code == 200
        assert res.text == "apiVersion: v1"
        assert "application/yaml" in str(res.headers)
        assert "test-cluster-kubeconfig.yaml" in str(res.headers)


class TestDownloadData:
    def test_shows_error_message_when_not_available(self, client, vcc_service):
        vcc_service.get_mounted_volume_contents.return_value = None

        res = client.get("/clusters/u123-test-cluster/data")

        assert escape(NO_VOLUME_DATA_MESSAGE) in res.text

    def test_returns_data_as_a_download(self, client, vcc_service):
        vcc_service.get_mounted_volume_contents.return_value = ("test-cluster", b"tar-bytes")

        res = client.get("/clusters/u123-test-cluster/data")

        assert res.status_code == 200
        assert res.content == b"tar-bytes"
        assert "application/x-tar" in str(res.headers)
        assert "test-cluster-data.tar" in str(res.headers)


class TestValidateNewCluster:
    def test_accepts_a_valid_name(self):
        assert _validate_new_cluster("test-cluster") is None

    def test_rejects_an_empty_name(self):
        assert _validate_new_cluster("") is not None

    def test_rejects_uppercase_letters(self):
        assert _validate_new_cluster("TestCluster") is not None

    def test_rejects_a_leading_and_trailing_hyphen(self):
        assert _validate_new_cluster("-test-cluster") is not None
        assert _validate_new_cluster("test-cluster-") is not None

    def test_rejects_underscores(self):
        assert _validate_new_cluster("test_cluster") is not None

    def test_accepts_max_32_characters(self):
        assert _validate_new_cluster("a" * 32) is None
        assert _validate_new_cluster("a" * 33) is not None


class TestSuspendedUsersAreRefusedBeforeTheService:
    """A suspended user gets 403 on every action route."""

    @pytest.mark.parametrize(
        ("method", "path"),
        [
            ("post", "/clusters"),
            ("post", "/clusters/u123-test-cluster/sleep"),
            ("post", "/clusters/u123-test-cluster/wake"),
            ("post", "/clusters/u123-test-cluster/renew"),
            ("post", "/clusters/u123-test-cluster/delete"),
            ("get", "/clusters/u123-test-cluster/kubeconfig"),
            ("get", "/clusters/u123-test-cluster/data"),
            ("post", "/clusters/u123-test-cluster/members"),
            ("post", "/clusters/u123-test-cluster/members/remove"),
        ],
    )
    def test_403(self, client, vcc_service, user, roles, method, path):
        roles[user.email] = Role.SUSPENDED

        form = {"name": "x", "email": "a@example.com"}
        res = client.post(path, data=form) if method == "post" else client.get(path)

        assert res.status_code == 403
        vcc_service.set_state.assert_not_called()
        vcc_service.delete.assert_not_called()
        vcc_service.renew.assert_not_called()
        vcc_service.create.assert_not_called()


class TestRenewCluster:
    def test_renews_via_vcc_service(self, client, vcc_service, user):
        client.post("/clusters/u123-test-cluster/renew")

        vcc_service.renew.assert_called_once()
        object_name, perms = vcc_service.renew.call_args.args
        assert object_name == "u123-test-cluster"
        assert (perms.sub, perms.email) == (user.sub, user.email)


class TestListsMorphInsteadOfReplacing:
    def test_the_morph_extension_is_loaded(self, client):
        res = client.get("/clusters")

        assert 'hx-ext="morph"' in res.text
        assert "vendor/htmx/idiomorph-ext.min.js" in res.text

    def test_own_list_and_its_row_actions_morph(self, client, vcc_service, make_owned_claim):
        vcc_service.list_for_owner.return_value = [
            make_owned_claim(name="running", status=VClusterClaimStatus(phase=Phase.RUNNING))
        ]

        res = client.get("/clusters/list")

        assert 'hx-swap="outerHTML"' not in res.text
        # The list itself, Sleep and Delete
        assert res.text.count('hx-swap="morph:outerHTML"') == 3

    def test_shared_list_morphs(self, client):
        res = client.get("/clusters/shared/list")

        assert 'hx-swap="outerHTML"' not in res.text
        assert 'hx-swap="morph:outerHTML"' in res.text

    def test_rows_have_ids_so_morph_keeps_them_apart(self, client, vcc_service, make_owned_claim):
        vcc_service.list_for_owner.return_value = [
            make_owned_claim(name="first"),
            make_owned_claim(name="second"),
        ]

        res = client.get("/clusters/list")

        assert 'id="cluster-list-row-u123-first"' in res.text
        assert 'id="cluster-list-row-u123-second"' in res.text

    def test_the_vendored_extension_is_served(self, client):
        res = client.get("/static/vendor/htmx/idiomorph-ext.min.js")

        assert res.status_code == 200
        assert 'defineExtension("morph"' in res.text


class TestRowActionsConfirmWithAToast:
    OOB = 'hx-swap-oob="beforeend:#toast-container"'

    @pytest.mark.parametrize(
        ("action", "service_method", "message"),
        [
            ("sleep", "set_state", "Cluster 'my-cluster' is going to sleep."),
            ("wake", "set_state", "Cluster 'my-cluster' is waking up."),
            ("renew", "renew", "Cluster 'my-cluster' marked as active."),
            ("delete", "delete", "Cluster 'my-cluster' is being deleted."),
        ],
    )
    def test_success_shows_a_toast(
        self, client, vcc_service, make_vcluster_claim, action, service_method, message
    ):
        getattr(vcc_service, service_method).return_value = make_vcluster_claim(name="my-cluster")

        res = client.post(f"/clusters/u123-my-cluster/{action}")

        assert self.OOB in res.text
        assert "text-bg-success" in res.text
        assert escape(message) in res.text

    @pytest.mark.parametrize(
        ("action", "service_method"),
        [("sleep", "set_state"), ("wake", "set_state"), ("renew", "renew"), ("delete", "delete")],
    )
    def test_error_toast_if_nothing_was_done(self, client, vcc_service, action, service_method):
        getattr(vcc_service, service_method).return_value = None

        res = client.post(f"/clusters/u123-my-cluster/{action}")

        # The table is re-rendered
        assert res.status_code == 200
        assert 'id="cluster-list"' in res.text
        assert self.OOB in res.text
        assert "text-bg-danger" in res.text
        assert "no longer exists or you no longer have access" in res.text

    def test_the_toast_also_comes_with_the_shared_table(
        self, client, vcc_service, make_vcluster_claim
    ):
        vcc_service.set_state.return_value = make_vcluster_claim(name="their-cluster")

        res = client.post(
            "/clusters/u123-their-cluster/sleep", headers={"HX-Target": "shared-cluster-list"}
        )

        assert 'id="shared-cluster-list"' in res.text
        assert escape("Cluster 'their-cluster' is going to sleep.") in res.text

    def test_the_poll_shows_no_toast(self, client):
        res = client.get("/clusters/list")

        assert self.OOB not in res.text


class TestCheckPendingRenewals:
    def test_excludes_claims_with_no_expiry_annotations(self, make_vcluster_claim):
        claim = make_vcluster_claim(annotations={})

        assert _pending_renewal([claim]) == {}

    def test_includes_claims_with_sleep_warning_as_not_yet_expired(self, make_vcluster_claim):
        claim = make_vcluster_claim(annotations={ExpiryAnnotation.SLEEP_WARNING: "True"})
        result = _pending_renewal([claim])

        assert result[claim.object_name]["expired"] is False

    def test_includes_claims_with_expired_annotation_as_expired(self, make_vcluster_claim):
        claim = make_vcluster_claim(
            annotations={ExpiryAnnotation.SLEEP_WARNING: "True", ExpiryAnnotation.EXPIRED: "True"}
        )
        result = _pending_renewal([claim])

        assert result[claim.object_name]["expired"] is True

    def test_deletion_date_equals_expiry_period_plus_grace_period_from_renewal(
        self, make_vcluster_claim
    ):
        claim = make_vcluster_claim(
            annotations={
                ExpiryAnnotation.RENEWED_AT: "2024-01-01T00:00:00Z",
                ExpiryAnnotation.SLEEP_WARNING: "True",
            }
        )

        expected_date = (
            datetime(2024, 1, 1, tzinfo=UTC)
            + timedelta(days=config.expiry_period_days + config.grace_period_days)
        ).strftime("%Y-%m-%d")
        assert _pending_renewal([claim])[claim.object_name]["date"] == expected_date

    def test_deletion_date_uses_the_owners_expiry_period(self, make_vcluster_claim):
        claim = make_vcluster_claim(
            annotations={
                ExpiryAnnotation.RENEWED_AT: "2024-01-01T00:00:00Z",
                ExpiryAnnotation.SLEEP_WARNING: "True",
            }
        )
        settings_logic_service = create_autospec(SettingsLogicService, instance=True)
        settings_logic_service.expiry_period_days.return_value = 200

        expected_date = (
            datetime(2024, 1, 1, tzinfo=UTC) + timedelta(days=200 + config.grace_period_days)
        ).strftime("%Y-%m-%d")
        assert (
            _pending_renewal([claim], settings_logic_service)[claim.object_name]["date"]
            == expected_date
        )
        settings_logic_service.expiry_period_days.assert_called_once_with(claim.spec.owner_email)
