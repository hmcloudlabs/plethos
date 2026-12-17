from unittest.mock import create_autospec
import pytest
from markupsafe import escape

from auth import User, require_user
from conftest import make_test_client
from kube.mutable_data_service import MutableDataService
from kube.settings_logic_service import SettingsLogicService
from kube.vclusterclaim_repository import VolumeExportError
from kube.vclusterclaim_service import VClusterClaimAdminService
from main import app
from pages.admin import (
    get_authz_service,
    get_mutable_data_service,
    get_settings_logic_service,
    get_vcc_admin_service,
)
from roles import Role
from shared.vclusterclaim import Phase, State, VClusterClaimStatus
from utils import KUBECONFIG_NOT_READY_MESSAGE, NO_VOLUME_DATA_MESSAGE


@pytest.fixture(autouse=True)
def admin_role(use_roles_everywhere, roles):
    roles["admin@example.com"] = Role.ADMIN


@pytest.fixture
def user():
    return User(sub="admin-1-sub", email="admin@example.com", name="admin")


@pytest.fixture
def vcc_service():
    service = create_autospec(VClusterClaimAdminService, instance=True)
    service.list_all.return_value = []
    return service


@pytest.fixture
def settings_logic_service():
    service = create_autospec(SettingsLogicService, instance=True)
    service.max_clusters_per_user.return_value = 5
    service.max_clusters_lecturer.return_value = 10
    service.max_team_size.return_value = 3
    service.max_clusters_overrides.return_value = {}
    service.max_team_size_overrides.return_value = {}
    return service


@pytest.fixture
def mutable_data_service():
    service = create_autospec(MutableDataService, instance=True)
    service.export.return_value = "kind: ConfigMap\n"
    return service


@pytest.fixture
def client(user, vcc_service, settings_logic_service, authz_service, mutable_data_service):
    app.dependency_overrides[require_user] = lambda: user
    app.dependency_overrides[get_mutable_data_service] = lambda: mutable_data_service
    app.dependency_overrides[get_vcc_admin_service] = lambda: vcc_service
    app.dependency_overrides[get_settings_logic_service] = lambda: settings_logic_service
    app.dependency_overrides[get_authz_service] = lambda: authz_service
    yield make_test_client("/admin")
    app.dependency_overrides.clear()


class TestAdminDashboard:
    def test_list_clusters(self, client, vcc_service, make_vcluster_claim):
        vcc_service.list_all.return_value = [
            make_vcluster_claim(owner_email="owner1@example.com"),
            make_vcluster_claim(owner_email="owner2@example.com"),
        ]

        res = client.get("/admin")

        assert "owner1@example.com" in res.text
        assert "owner2@example.com" in res.text

    def test_lists_every_cluster_regardless_of_owner(
        self, client, vcc_service, make_vcluster_claim
    ):
        vcc_service.list_all.return_value = [make_vcluster_claim(name="someones-cluster")]

        res = client.get("/admin/clusters/list")

        assert "someones-cluster" in res.text

    def test_badges_clusters_of_suspended_owners(
        self, client, vcc_service, make_vcluster_claim, roles
    ):
        roles["suspended@example.com"] = Role.SUSPENDED
        vcc_service.list_all.return_value = [
            make_vcluster_claim(owner_email="Suspended@example.com")
        ]

        res = client.get("/admin/clusters/list")

        assert ">Suspended</span>" in res.text
        assert "in Plethos, only admins can act on this cluster" in res.text
        assert "still works whenever the cluster is awake, so keep it asleep" in res.text

    def test_no_badge_for_clusters_of_other_owners(
        self, client, vcc_service, make_vcluster_claim, roles
    ):
        roles["suspended@example.com"] = Role.SUSPENDED
        vcc_service.list_all.return_value = [make_vcluster_claim(owner_email="user@example.com")]

        res = client.get("/admin/clusters/list")

        assert ">Suspended</span>" not in res.text


class TestAdminRowActionsLockWhileRunning:
    def test_sleep_and_delete_lock_the_row(self, client, vcc_service, make_vcluster_claim):
        vcc_service.list_all.return_value = [
            make_vcluster_claim(status=VClusterClaimStatus(phase=Phase.RUNNING))
        ]

        res = client.get("/admin/clusters/list")

        assert '<fieldset class="row-actions' in res.text
        assert res.text.count('hx-disabled-elt="closest fieldset"') == 2
        assert res.text.count('hx-indicator="closest tr"') == 2

    def test_wake_locks_the_row(self, client, vcc_service, make_vcluster_claim):
        vcc_service.list_all.return_value = [
            make_vcluster_claim(
                state=State.SLEEPING, status=VClusterClaimStatus(phase=Phase.SLEEPING)
            )
        ]

        res = client.get("/admin/clusters/list")

        # Wake + Delete
        assert res.text.count('hx-disabled-elt="closest fieldset"') == 2

    def test_the_poll_waits_while_a_row_action_is_running(self, client):
        res = client.get("/admin/clusters/list")

        assert "#admin-cluster-list .htmx-request" in res.text


class TestAdminUnavailableActions:
    def test_running_cluster_has_no_unavailable_actions(
        self, client, vcc_service, make_vcluster_claim
    ):
        vcc_service.list_all.return_value = [
            make_vcluster_claim(status=VClusterClaimStatus(phase=Phase.RUNNING))
        ]

        res = client.get("/admin/clusters/list")

        assert "btn-unavailable" not in res.text

    def test_provisioning_cluster_greys_out_sleep_and_kubeconfig(
        self, client, vcc_service, make_vcluster_claim
    ):
        vcc_service.list_all.return_value = [
            make_vcluster_claim(status=VClusterClaimStatus(phase=Phase.PROVISIONING))
        ]

        res = client.get("/admin/clusters/list")

        assert res.text.count("btn-unavailable") == 3
        assert 'title="Not available in the cluster&#39;s current state"' in res.text
        assert 'title="Available once the cluster is ready"' in res.text
        assert 'title="Available while the cluster is running"' in res.text
        assert "/kubeconfig" not in res.text
        assert "/data" not in res.text

    def test_deleting_cluster_greys_out_delete(self, client, vcc_service, make_vcluster_claim):
        vcc_service.list_all.return_value = [
            make_vcluster_claim(status=VClusterClaimStatus(phase=Phase.DELETING))
        ]

        res = client.get("/admin/clusters/list")

        assert "dropdown-item--unavailable" in res.text
        assert "This cluster is already being deleted" in res.text
        assert "admin-delete-modal-" not in res.text


class TestAdminClustersActions:
    def test_sleep_puts_any_cluster_to_sleep(self, client, vcc_service):
        client.post("/admin/clusters/u123-test-cluster/sleep")
        vcc_service.set_state.assert_called_once_with("u123-test-cluster", State.SLEEPING)

    def test_wake_wakes_any_cluster(self, client, vcc_service):
        client.post("/admin/clusters/u123-test-cluster/wake")
        vcc_service.set_state.assert_called_once_with("u123-test-cluster", State.RUNNING)

    def test_delete_deletes_any_cluster(self, client, vcc_service):
        client.post("/admin/clusters/u123-test-cluster/delete")
        vcc_service.delete.assert_called_once_with("u123-test-cluster")

    def test_shows_logs_when_available(self, client, vcc_service, make_vcluster_claim):
        vcc_service.get.return_value = make_vcluster_claim(name="test-cluster")
        vcc_service.get_control_plane_logs.return_value = "interesting logs"

        res = client.get("/admin/clusters/u123-test-cluster/logs")

        assert "test-cluster" in res.text
        assert "interesting logs" in res.text

    def test_shows_not_available_message_when_no_logs_found(
        self, client, vcc_service, make_vcluster_claim
    ):
        vcc_service.get.return_value = make_vcluster_claim()
        vcc_service.get_control_plane_logs.return_value = None

        res = client.get("/admin/clusters/u123-test-cluster/logs")

        assert "No logs available yet" in res.text

    def test_redirects_with_message_when_kubeconfig_not_available(self, client, vcc_service):
        vcc_service.get_kubeconfig.return_value = None

        res = client.get("/admin/clusters/u123-test-cluster/kubeconfig")

        assert escape(KUBECONFIG_NOT_READY_MESSAGE) in res.text

    def test_returns_kubeconfig_of_any_cluster_as_a_download(self, client, vcc_service):
        vcc_service.get_kubeconfig.return_value = ("test-cluster", "apiVersion: v1")

        res = client.get("/admin/clusters/u123-test-cluster/kubeconfig")

        assert res.status_code == 200
        assert res.text == "apiVersion: v1"
        assert "application/yaml" in str(res.headers)
        assert "test-cluster-kubeconfig.yaml" in str(res.headers)
        vcc_service.get_kubeconfig.assert_called_once_with("u123-test-cluster")


class TestAdminDownloadData:
    def test_returns_the_data_of_any_cluster_as_a_download(self, client, vcc_service):
        vcc_service.get_mounted_volume_contents.return_value = ("test-cluster", b"tar-bytes")

        res = client.get("/admin/clusters/u123-test-cluster/data")

        assert res.status_code == 200
        assert res.content == b"tar-bytes"
        assert "application/x-tar" in str(res.headers)
        assert "test-cluster-data.tar" in str(res.headers)
        vcc_service.get_mounted_volume_contents.assert_called_once_with(
            "u123-test-cluster", "admin@example.com"
        )

    def test_redirects_with_message_when_there_is_no_data(self, client, vcc_service):
        vcc_service.get_mounted_volume_contents.return_value = None

        res = client.get("/admin/clusters/u123-test-cluster/data")

        assert escape(NO_VOLUME_DATA_MESSAGE) in res.text

    def test_redirects_with_error_when_the_export_fails(self, client, vcc_service):
        vcc_service.get_mounted_volume_contents.side_effect = VolumeExportError("tar failed")

        res = client.get("/admin/clusters/u123-test-cluster/data")

        assert escape("Could not export the cluster's data.") in res.text

    def test_is_refused_for_non_admins(self, client, vcc_service, roles):
        roles["admin@example.com"] = Role.LECTURER

        res = client.get("/admin/clusters/u123-test-cluster/data", follow_redirects=False)

        assert res.status_code == 403
        vcc_service.get_mounted_volume_contents.assert_not_called()


class TestAdminDeleteOffersExport:
    def test_running_cluster_links_the_admin_export(self, client, vcc_service, make_vcluster_claim):
        vcc_service.list_all.return_value = [
            make_vcluster_claim(status=VClusterClaimStatus(phase=Phase.RUNNING))
        ]

        res = client.get("/admin/clusters/list")

        assert 'href="/admin/clusters/u123-test-cluster/data"' in res.text
        assert "Export data first" in res.text

    def test_running_cluster_has_a_data_button(self, client, vcc_service, make_vcluster_claim):
        vcc_service.list_all.return_value = [
            make_vcluster_claim(status=VClusterClaimStatus(phase=Phase.RUNNING))
        ]

        res = client.get("/admin/clusters/list")

        assert (
            'aria-label="Download mounted volume data" href="/admin/clusters/u123-test-cluster/data"'
            in res.text
        )

    def test_sleeping_cluster_has_no_export_link(self, client, vcc_service, make_vcluster_claim):
        vcc_service.list_all.return_value = [
            make_vcluster_claim(
                state=State.SLEEPING, status=VClusterClaimStatus(phase=Phase.SLEEPING)
            )
        ]

        res = client.get("/admin/clusters/list")

        assert "Export data first" not in res.text
        assert "To export its data first, wake it up." in res.text


class TestAdminListMorphs:
    def test_list_and_row_actions_morph_and_rows_have_ids(
        self, client, vcc_service, make_vcluster_claim
    ):
        vcc_service.list_all.return_value = [
            make_vcluster_claim(name="running", status=VClusterClaimStatus(phase=Phase.RUNNING))
        ]

        res = client.get("/admin/clusters/list")

        assert 'hx-swap="outerHTML"' not in res.text
        # The list itself, Sleep and Delete
        assert res.text.count('hx-swap="morph:outerHTML"') == 3
        assert 'id="admin-row-u123-running"' in res.text


class TestAdminRowActionsConfirmWithAToast:
    OOB = 'hx-swap-oob="beforeend:#toast-container"'

    @pytest.mark.parametrize(
        ("action", "service_method", "what_happens"),
        [
            ("sleep", "set_state", "is going to sleep"),
            ("wake", "set_state", "is waking up"),
            ("delete", "delete", "is being deleted"),
        ],
    )
    def test_success_shows_a_toast_naming_cluster_and_owner(
        self, client, vcc_service, make_vcluster_claim, action, service_method, what_happens
    ):
        getattr(vcc_service, service_method).return_value = make_vcluster_claim(
            name="my-cluster", owner_email="owner@example.com"
        )

        res = client.post(f"/admin/clusters/u123-my-cluster/{action}")

        assert self.OOB in res.text
        assert escape(f"Cluster 'my-cluster' (owner@example.com) {what_happens}.") in res.text

    @pytest.mark.parametrize(
        ("action", "service_method"),
        [("sleep", "set_state"), ("wake", "set_state"), ("delete", "delete")],
    )
    def test_error_toast_if_the_cluster_is_gone(self, client, vcc_service, action, service_method):
        getattr(vcc_service, service_method).return_value = None

        res = client.post(f"/admin/clusters/u123-my-cluster/{action}")

        assert 'id="admin-cluster-list"' in res.text
        assert "text-bg-danger" in res.text
        assert "This cluster no longer exists." in res.text


class TestAdminOwnersActions:
    def test_deletes_every_cluster_owned_by_a_given_email(self, client, vcc_service):
        client.post("/admin/owners/delete", data={"email": "Owner@Example.com"})

        vcc_service.delete_all_for_owner.assert_called_once_with("owner@example.com")


class TestAdminSettings:
    def test_rejects_a_max_clusters_value_below_one(self, client, settings_logic_service):
        res = client.post("/admin/settings/max-clusters", data={"max_clusters_per_user": "0"})

        assert "must be at least 1" in res.text
        settings_logic_service.set_max_clusters_per_user.assert_not_called()

    def test_sets_the_max_clusters_value(self, client, settings_logic_service):
        res = client.post("/admin/settings/max-clusters", data={"max_clusters_per_user": "10"})

        settings_logic_service.set_max_clusters_per_user.assert_called_once_with(10)
        assert "set to 10" in res.text

    def test_rejects_a_max_clusters_lecturer_value_below_one(self, client, settings_logic_service):
        res = client.post(
            "/admin/settings/max-clusters-lecturer", data={"max_clusters_lecturer": "0"}
        )

        assert "must be at least 1" in res.text
        settings_logic_service.set_max_clusters_lecturer.assert_not_called()

    def test_sets_the_max_clusters_lecturer_value(self, client, settings_logic_service):
        res = client.post(
            "/admin/settings/max-clusters-lecturer", data={"max_clusters_lecturer": "12"}
        )

        settings_logic_service.set_max_clusters_lecturer.assert_called_once_with(12)
        assert "per lecturer set to 12" in res.text

    def test_rejects_a_max_team_size_value_below_one(self, client, settings_logic_service):
        res = client.post("/admin/settings/max-team-size", data={"max_team_size": "0"})

        assert "must be at least 1" in res.text
        settings_logic_service.set_max_team_size.assert_not_called()

    def test_sets_the_max_team_size_value(self, client, settings_logic_service):
        res = client.post("/admin/settings/max-team-size", data={"max_team_size": "8"})

        settings_logic_service.set_max_team_size.assert_called_once_with(8)
        assert "set to 8" in res.text


class TestAdminExportPortalData:
    def test_returns_the_data_as_a_download(self, client):
        res = client.get("/admin/settings/export")

        assert res.status_code == 200
        assert res.text == "kind: ConfigMap\n"
        assert "plethos-portal-mutable-data.yaml" in res.headers["content-disposition"]

    def test_is_refused_for_non_admins(self, client, mutable_data_service, roles):
        roles["admin@example.com"] = Role.LECTURER

        res = client.get("/admin/settings/export", follow_redirects=False)

        assert res.status_code == 403
        mutable_data_service.export.assert_not_called()


class TestAdminMaxClustersOverrides:
    def test_the_add_button_is_labelled(self, client):
        res = client.get("/admin/settings/max-clusters/overrides")

        assert 'aria-label="Add override"' in res.text

    def test_rejects_an_invalid_email(self, client, settings_logic_service):
        res = client.post(
            "/admin/settings/max-clusters/override",
            data={"email": "not-an-email", "max_clusters": "5"},
        )

        assert "Enter a valid email address" in res.text
        settings_logic_service.set_max_clusters_override.assert_not_called()

    def test_rejects_a_value_below_one(self, client, settings_logic_service):
        res = client.post(
            "/admin/settings/max-clusters/override",
            data={"email": "bob@example.com", "max_clusters": "0"},
        )

        assert "must be at least 1" in res.text
        settings_logic_service.set_max_clusters_override.assert_not_called()

    def test_adds_the_override(self, client, settings_logic_service):
        client.post(
            "/admin/settings/max-clusters/override",
            data={"email": "Bob@Example.com", "max_clusters": "7"},
        )

        settings_logic_service.set_max_clusters_override.assert_called_once_with(
            "bob@example.com", 7
        )

    def test_removes_the_override(self, client, settings_logic_service):
        client.post(
            "/admin/settings/max-clusters/override/remove", data={"email": "Bob@Example.com"}
        )

        settings_logic_service.set_max_clusters_override.assert_called_once_with(
            "bob@example.com", None
        )


class TestAdminMaxTeamSizeOverrides:
    def test_rejects_an_invalid_email(self, client, settings_logic_service):
        res = client.post(
            "/admin/settings/max-team-size/override",
            data={"email": "not-an-email", "max_team_size": "5"},
        )

        assert "Enter a valid email address" in res.text
        settings_logic_service.set_max_team_size_override.assert_not_called()

    def test_rejects_a_value_below_one(self, client, settings_logic_service):
        res = client.post(
            "/admin/settings/max-team-size/override",
            data={"email": "bob@example.com", "max_team_size": "0"},
        )

        assert "must be at least 1" in res.text
        settings_logic_service.set_max_team_size_override.assert_not_called()

    def test_adds_the_override(self, client, settings_logic_service):
        client.post(
            "/admin/settings/max-team-size/override",
            data={"email": "Bob@Example.com", "max_team_size": "7"},
        )

        settings_logic_service.set_max_team_size_override.assert_called_once_with(
            "bob@example.com", 7
        )

    def test_removes_the_override(self, client, settings_logic_service):
        client.post(
            "/admin/settings/max-team-size/override/remove", data={"email": "Bob@Example.com"}
        )

        settings_logic_service.set_max_team_size_override.assert_called_once_with(
            "bob@example.com", None
        )


class TestAdminManageRoles:
    def test_the_role_button_says_what_it_does(self, client):
        res = client.get("/admin")

        assert ">Set role</button>" in res.text

    def test_page_has_the_suspended_evidence_modal(self, client):
        res = client.get("/admin")

        assert 'id="role-form"' in res.text
        assert 'id="suspended-modal"' in res.text
        assert "velero backup create" in res.text

    def test_rejects_an_invalid_email(self, client, authz_service):
        res = client.post(
            "/admin/settings/roles/set", data={"email": "not-an-email", "role": "lecturer"}
        )

        assert "Enter a valid email address" in res.text
        authz_service.set_role.assert_not_called()

    def test_rejects_an_invalid_role(self, client, authz_service):
        res = client.post(
            "/admin/settings/roles/set", data={"email": "new-user@example.com", "role": "wizard"}
        )

        assert res.status_code == 422
        authz_service.set_role.assert_not_called()

    def test_rejects_lowering_your_own_role_as_the_only_admin(self, client, authz_service, user):
        res = client.post(
            "/admin/settings/roles/set", data={"email": user.email, "role": "lecturer"}
        )

        assert "the only admin" in res.text
        authz_service.set_role.assert_not_called()

    def test_rejects_keeping_or_raising_your_own_role(self, client, authz_service, user, roles):
        roles["other-admin@example.com"] = Role.ADMIN

        res = client.post("/admin/settings/roles/set", data={"email": user.email, "role": "admin"})

        assert "You can only lower your own role." in res.text
        authz_service.set_role.assert_not_called()

    def test_lowers_your_own_role_if_another_admin_is_left(
        self, client, authz_service, user, roles
    ):
        roles["other-admin@example.com"] = Role.ADMIN

        res = client.post(
            "/admin/settings/roles/set", data={"email": user.email, "role": "lecturer"}
        )

        authz_service.set_role.assert_called_once_with(user.email, Role.LECTURER)
        assert res.headers["HX-Redirect"] == "/clusters"

    def test_sets_the_role_for_a_valid_email(self, client, authz_service):
        res = client.post(
            "/admin/settings/roles/set", data={"email": "new-user@example.com", "role": "lecturer"}
        )

        authz_service.set_role.assert_called_once_with("new-user@example.com", Role.LECTURER)
        assert "Role of new-user@example.com set to lecturer." in res.text

    def test_setting_suspended_puts_their_clusters_to_sleep(
        self, client, authz_service, vcc_service
    ):
        vcc_service.sleep_all_for_owner.return_value = 2

        res = client.post(
            "/admin/settings/roles/set", data={"email": "Mallory@Example.com", "role": "suspended"}
        )

        authz_service.set_role.assert_called_once_with("mallory@example.com", Role.SUSPENDED)
        vcc_service.sleep_all_for_owner.assert_called_once_with("mallory@example.com")
        assert "2 cluster(s) put to sleep" in res.text

    def test_setting_another_role_leaves_the_clusters_alone(self, client, vcc_service):
        client.post(
            "/admin/settings/roles/set", data={"email": "new-user@example.com", "role": "lecturer"}
        )

        vcc_service.sleep_all_for_owner.assert_not_called()

    def test_setting_default_explains_why_the_user_is_not_listed(self, client, authz_service):
        res = client.post(
            "/admin/settings/roles/set",
            data={"email": "old-lecturer@example.com", "role": "default"},
        )

        authz_service.set_role.assert_called_once_with("old-lecturer@example.com", Role.DEFAULT)
        assert "old-lecturer@example.com now has the default role" in res.text

    def test_rejects_removing_your_own_role_as_the_only_admin(self, client, authz_service, user):
        res = client.post("/admin/settings/roles/remove", data={"email": user.email})

        assert "the only admin" in res.text
        authz_service.remove_role.assert_not_called()

    def test_removes_your_own_role_if_another_admin_is_left(
        self, client, authz_service, user, roles
    ):
        roles["other-admin@example.com"] = Role.ADMIN

        res = client.post("/admin/settings/roles/remove", data={"email": user.email})

        authz_service.remove_role.assert_called_once_with(user.email)
        assert res.headers["HX-Redirect"] == "/clusters"

    def test_the_only_admin_gets_no_reset_button_for_themselves(self, client):
        res = client.get("/admin")

        assert "the only admin, so you can't change your role" in res.text
        assert "Reset your own role" not in res.text

    def test_offers_to_reset_your_own_role_if_another_admin_is_left(self, client, roles):
        roles["other-admin@example.com"] = Role.ADMIN

        res = client.get("/admin")

        assert "Reset your own role to the default?" in res.text

    def test_removes_the_role_for_an_email(self, client, authz_service):
        res = client.post(
            "/admin/settings/roles/remove", data={"email": "old-lecturer@example.com"}
        )

        authz_service.remove_role.assert_called_once_with("old-lecturer@example.com")
        assert "old-lecturer@example.com was reset to the default role." in res.text


class TestRolesExplainThemselves:
    def test_user_roles_has_an_info_button(self, client):
        res = client.get("/admin")

        heading = res.text[res.text.index('class="bento__label">User roles') :][:400]
        assert 'popovertarget="roles-help"' in heading

    @pytest.mark.parametrize("role", ["default", "lecturer", "admin", "suspended"])
    def test_the_popover_lists_every_role(self, client, role):
        res = client.get("/admin")

        popover = res.text[res.text.index('id="roles-help"') :]
        assert f"<td>{role}</td>" in popover

    def test_the_popover_sits_outside_the_settings_panel(self, client):
        res = client.get("/admin")

        popover = res.text[res.text.index('id="roles-help"') :]
        assert 'class="info-popover info-popover--wide"' in res.text
        assert "all their clusters are put to sleep" in popover
        assert "so only admins can wake them" in popover
        assert "not in the HM account" in popover
        assert res.text.index('id="roles-help"') > res.text.index('id="admin-pane-settings"')
        assert 'href="/explanations#roles-and-permissions"' in popover

    def test_the_re_rendered_settings_panel_keeps_the_button_but_not_the_popover(self, client):
        res = client.post(
            "/admin/settings/roles/set", data={"email": "ted@example.com", "role": "lecturer"}
        )

        assert 'popovertarget="roles-help"' in res.text
        assert 'id="roles-help"' not in res.text


class TestAdminPanelExplainsItself:
    @pytest.fixture
    def running(self, vcc_service, make_vcluster_claim):
        vcc_service.list_all.return_value = [
            make_vcluster_claim(
                owner_email="owner@example.com", status=VClusterClaimStatus(phase=Phase.RUNNING)
            )
        ]

    def test_the_limits_say_what_lowering_them_does(self, client):
        res = client.get("/admin")

        assert res.text.count("Lowering it keeps existing clusters") == 2
        assert "Lowering it keeps existing members" in res.text

    def test_manage_overrides_has_an_info_button_and_popover(self, client):
        res = client.get("/admin")

        assert res.text.count('class="info-button" popovertarget="overrides-help"') == 2
        popover = res.text[res.text.index('id="overrides-help"') :]
        assert "It wins over the default and over the lecturer limit" in popover
        assert res.text.index('id="overrides-help"') > res.text.index('id="admin-pane-settings"')

    def test_removing_an_owner_says_it_does_not_block(self, client, running):
        res = client.get("/admin")

        dialog = res.text[res.text.index('id="remove-owner-modal-1"') :]
        assert "This does not" in dialog and "block the person" in dialog
        assert "set their role to" in dialog and "puts them to sleep" in dialog

    def test_logs_and_admin_kubeconfig_say_what_they_give(self, client, running):
        res = client.get("/admin")

        assert (
            'title="Logs of the vCluster control plane, not of the user&#39;s applications"'
            in (res.text)
            or 'title="Logs of the vCluster control plane, not of the user\'s applications"'
            in res.text
        )
        assert 'aria-label="Logs"' in res.text
        assert "full access to this person&#39;s cluster" in res.text or (
            "full access to this person's cluster" in res.text
        )
        assert 'aria-label="Download kubeconfig"' in res.text


class TestAdminSleepAndWakeExplainThemselves:
    @pytest.mark.parametrize(
        ("state", "phase", "tooltip"),
        [
            (
                State.RUNNING,
                Phase.RUNNING,
                "Pauses the cluster; its data is kept and Wake starts it again",
            ),
            (State.SLEEPING, Phase.SLEEPING, "Starts the cluster again; takes about a minute"),
        ],
        ids=["sleep", "wake"],
    )
    def test_the_button_has_a_tooltip(
        self, client, vcc_service, make_vcluster_claim, state, phase, tooltip
    ):
        vcc_service.list_all.return_value = [
            make_vcluster_claim(state=state, status=VClusterClaimStatus(phase=phase))
        ]

        res = client.get("/admin")

        assert f'title="{tooltip}"' in res.text


class TestAdminClusterListExplainsItself:
    @pytest.fixture(autouse=True)
    def one_cluster(self, vcc_service, make_vcluster_claim):
        vcc_service.list_all.return_value = [
            make_vcluster_claim(status=VClusterClaimStatus(phase=Phase.RUNNING))
        ]

    def test_status_and_actions_headers_have_info_buttons(self, client):
        res = client.get("/admin/clusters/list")

        assert 'class="info-button" popovertarget="admin-status-help"' in res.text
        assert 'class="info-button" popovertarget="admin-actions-help"' in res.text
        assert 'id="admin-actions-help"' not in res.text

    @pytest.mark.parametrize(
        "action", ["Sleep", "Wake", "Kubeconfig", "Data", "Logs", "More actions"]
    )
    def test_the_actions_popover_lists_every_admin_action(self, client, action):
        res = client.get("/admin")

        popover = res.text[res.text.index('id="admin-actions-help"') :]
        assert f"{action}</dt>" in popover

    def test_the_actions_popover_explains_the_admin_actions(self, client):
        res = client.get("/admin")

        assert res.text.index('id="admin-actions-help"') > res.text.index('id="admin-cluster-list"')
        popover = res.text[res.text.index('id="admin-actions-help"') :]
        assert "logged with your name and the owner" in popover
        assert "including locked ones of suspended owners" in popover
        assert 'href="/explanations#managing-your-cluster"' in popover

    def test_the_status_popover_reuses_the_status_list(self, client):
        res = client.get("/admin")

        popover = res.text[res.text.index('id="admin-status-help"') :]
        assert '<dl class="status-list">' in popover
        assert 'href="/explanations#cluster-status"' in popover

    def test_small_screens_get_labelled_buttons_above_the_list(self, client):
        res = client.get("/admin")

        pane = res.text[
            res.text.index('id="admin-pane-clusters"') : res.text.index('id="admin-cluster-list"')
        ]
        assert '<span class="small">Status</span>' in pane
        assert '<span class="small">Actions</span>' in pane
