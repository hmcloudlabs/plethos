from unittest.mock import MagicMock, call, create_autospec

import pytest

from kube.settings_logic_service import SettingsLogicService
from kube.vclusterclaim_model import ExpiryAnnotation
from kube.vclusterclaim_repository import VClusterClaimRepository
from kube.vclusterclaim_service import (
    ActionNotAllowedError,
    VClusterClaimAdminService,
    VClusterClaimUserService,
)
from permissions import Reason
from roles import Role
from shared.vclusterclaim import Member, State
from tokens import invite_tokens, keep_alive_tokens


@pytest.fixture
def repo():
    return create_autospec(VClusterClaimRepository, instance=True)


@pytest.fixture
def service(repo):
    return VClusterClaimUserService(repo=repo)


@pytest.fixture
def admin_service(repo):
    return VClusterClaimAdminService(repo=repo)


@pytest.fixture
def settings_logic_service():
    return MagicMock(spec=SettingsLogicService)


def _assert_marked_as_renewed(repo, object_name: str) -> None:
    repo.patch_annotations.assert_called_once()
    called_object_name, annotations = repo.patch_annotations.call_args.args

    assert called_object_name == object_name
    assert ExpiryAnnotation.RENEWED_AT in annotations
    assert annotations[ExpiryAnnotation.SLEEP_WARNING] is None
    assert annotations[ExpiryAnnotation.EXPIRED] is None
    assert annotations[ExpiryAnnotation.DELETION_WARNING] is None


class TestList:
    def test_list_for_owner_returns_the_owners_claims(self, service, repo, make_vcluster_claim):
        claim = make_vcluster_claim(owner_subject="alice-sub")

        repo.list_for_owner.return_value = [claim]
        assert service.list_for_owner("alice-sub") == [claim]

    def test_list_shared_with_returns_claims_where_email_is_a_member(
        self, service, repo, make_vcluster_claim
    ):
        claim = make_vcluster_claim(members=[Member(email="bob@example.com")])
        repo.list_shared_with.return_value = [claim]

        assert service.list_shared_with("bob@example.com") == [claim]

    def test_list_shared_with_excludes_claims_where_the_email_is_the_owner(
        self, service, repo, make_vcluster_claim
    ):
        claim = make_vcluster_claim(
            owner_email="bob@example.com", members=[Member(email="bob@example.com")]
        )

        repo.list_shared_with.return_value = [claim]
        assert service.list_shared_with("bob@example.com") == []


class TestSetState:
    def test_owner_can_change_state(self, service, repo, make_vcluster_claim, make_permissions):
        repo.get.return_value = make_vcluster_claim(owner_subject="owner-sub")

        service.set_state("u123-test-cluster", make_permissions("owner-sub"), State.SLEEPING)
        repo.patch_state.assert_called_once_with("u123-test-cluster", State.SLEEPING)

    def test_shared_member_can_change_state(
        self, service, repo, make_vcluster_claim, make_permissions
    ):
        repo.get.return_value = make_vcluster_claim(members=[Member(email="bob@example.com")])

        service.set_state(
            "u123-test-cluster", make_permissions("bobs-sub", "bob@example.com"), State.SLEEPING
        )
        repo.patch_state.assert_called_once_with("u123-test-cluster", State.SLEEPING)

    def test_stranger_cannot_change_state(
        self, service, repo, make_vcluster_claim, make_permissions
    ):
        repo.get.return_value = make_vcluster_claim()

        service.set_state("u123-test-cluster", make_permissions("strangers-sub"), State.SLEEPING)
        repo.patch_state.assert_not_called()


class TestDelete:
    def test_owner_can_delete(self, service, repo, make_vcluster_claim, make_permissions):
        repo.get.return_value = make_vcluster_claim(owner_subject="owner-sub")

        service.delete("u123-test-cluster", make_permissions("owner-sub"))
        repo.delete.assert_called_once_with("u123-test-cluster")

    def test_shared_member_cannot_delete(
        self, service, repo, make_vcluster_claim, make_permissions
    ):
        repo.get.return_value = make_vcluster_claim(members=[Member(email="bob@example.com")])

        service.delete("u123-test-cluster", make_permissions("bobs-sub"))
        repo.delete.assert_not_called()


class TestActionsReturnTheClaim:
    """Sleep/wake/renew/delete return the claim they acted on."""

    def test_set_state_returns_the_claim(
        self, service, repo, make_vcluster_claim, make_permissions
    ):
        claim = make_vcluster_claim(owner_subject="owner-sub")
        repo.get.return_value = claim

        assert (
            service.set_state("u123-test-cluster", make_permissions("owner-sub"), State.SLEEPING)
            == claim
        )

    def test_set_state_returns_none_for_a_stranger(
        self, service, repo, make_vcluster_claim, make_permissions
    ):
        repo.get.return_value = make_vcluster_claim()

        assert (
            service.set_state(
                "u123-test-cluster", make_permissions("strangers-sub"), State.SLEEPING
            )
            is None
        )

    def test_renew_returns_the_claim(self, service, repo, make_vcluster_claim, make_permissions):
        claim = make_vcluster_claim(owner_subject="owner-sub")
        repo.get.return_value = claim

        assert service.renew("u123-test-cluster", make_permissions("owner-sub")) == claim

    def test_renew_returns_none_if_the_cluster_is_gone(self, service, repo, make_permissions):
        repo.get.return_value = None

        assert service.renew("u123-test-cluster", make_permissions("owner-sub")) is None

    def test_delete_returns_the_claim(self, service, repo, make_vcluster_claim, make_permissions):
        claim = make_vcluster_claim(owner_subject="owner-sub")
        repo.get.return_value = claim

        assert service.delete("u123-test-cluster", make_permissions("owner-sub")) == claim

    def test_delete_returns_none_for_a_shared_member(
        self, service, repo, make_vcluster_claim, make_permissions
    ):
        repo.get.return_value = make_vcluster_claim(members=[Member(email="bob@example.com")])

        assert service.delete("u123-test-cluster", make_permissions("bobs-sub")) is None


class TestAdminActionsReturnTheClaim:
    def test_set_state_returns_the_claim(self, admin_service, repo, make_vcluster_claim):
        claim = make_vcluster_claim()
        repo.get.return_value = claim

        assert admin_service.set_state("u123-test-cluster", State.SLEEPING) == claim
        repo.patch_state.assert_called_once_with("u123-test-cluster", State.SLEEPING)

    def test_set_state_does_nothing_if_the_cluster_is_gone(self, admin_service, repo):
        repo.get.return_value = None

        assert admin_service.set_state("u123-test-cluster", State.SLEEPING) is None
        repo.patch_state.assert_not_called()

    def test_delete_returns_the_claim(self, admin_service, repo, make_vcluster_claim):
        claim = make_vcluster_claim()
        repo.get.return_value = claim

        assert admin_service.delete("u123-test-cluster") == claim
        repo.delete.assert_called_once_with("u123-test-cluster")

    def test_delete_does_nothing_if_the_cluster_is_gone(self, admin_service, repo):
        repo.get.return_value = None

        assert admin_service.delete("u123-test-cluster") is None
        repo.delete.assert_not_called()


class TestInviteMember:
    def test_owner_can_invite(
        self, service, repo, make_vcluster_claim, make_permissions, authz_service
    ):
        claim = make_vcluster_claim(owner_subject="owner-sub")
        repo.get.return_value = claim

        result = service.invite_member(
            "u123-test-cluster", make_permissions("owner-sub"), "new@example.com", authz_service
        )
        assert result is not None and result[0] == claim

    def test_non_owner_cannot_invite(
        self, service, repo, make_vcluster_claim, make_permissions, authz_service
    ):
        repo.get.return_value = make_vcluster_claim(members=[Member(email="bob@example.com")])
        assert (
            service.invite_member(
                "u123-test-cluster", make_permissions("bobs-sub"), "new@example.com", authz_service
            )
            is None
        )

    def test_refuses_an_email_that_may_not_join(
        self, service, repo, authz_service, roles, make_vcluster_claim, make_permissions
    ):
        roles["suspended@example.com"] = Role.SUSPENDED
        repo.get.return_value = make_vcluster_claim(owner_subject="owner-sub")

        with pytest.raises(ActionNotAllowedError) as refused:
            service.invite_member(
                "u123-test-cluster",
                make_permissions("owner-sub"),
                "Suspended@Example.com",
                authz_service,
            )

        assert refused.value.reason == Reason.ROLE

    def test_refuses_without_rules(
        self, service, repo, authz_service, make_vcluster_claim, make_permissions
    ):
        authz_service.permission_rules.return_value = None
        repo.get.return_value = make_vcluster_claim(owner_subject="owner-sub")

        with pytest.raises(ActionNotAllowedError) as refused:
            service.invite_member(
                "u123-test-cluster", make_permissions("owner-sub"), "new@example.com", authz_service
            )

        assert refused.value.reason == Reason.RULES_UNAVAILABLE


class TestAcceptInvite:
    def test_adds_the_invited_email_as_a_member(
        self, service, repo, settings_logic_service, authz_service, make_vcluster_claim
    ):
        repo.get.return_value = make_vcluster_claim(object_name="u123-test-cluster")
        settings_logic_service.max_team_size.return_value = 5

        token = invite_tokens.generate(
            {"object_name": "u123-test-cluster", "email": "new@example.com"}
        )

        service.accept_invite(token, settings_logic_service, authz_service)
        repo.add_member.assert_called_once_with(
            "u123-test-cluster", [Member(email="new@example.com")], "new@example.com"
        )

    def test_returns_none_for_an_invalid_token(
        self, service, repo, settings_logic_service, authz_service
    ):
        assert service.accept_invite("invalid-token", settings_logic_service, authz_service) is None
        repo.get.assert_not_called()

    def test_returns_none_if_the_claim_no_longer_exists(
        self, service, repo, settings_logic_service, authz_service
    ):
        repo.get.return_value = None

        token = invite_tokens.generate(
            {"object_name": "u123-test-cluster", "email": "new@example.com"}
        )

        assert service.accept_invite(token, settings_logic_service, authz_service) is None

    def test_skips_if_already_a_member(
        self, service, repo, settings_logic_service, authz_service, make_vcluster_claim
    ):
        claim = make_vcluster_claim(members=[Member(email="new@example.com")])
        repo.get.return_value = claim

        token = invite_tokens.generate(
            {"object_name": "u123-test-cluster", "email": "new@example.com"}
        )

        result = service.accept_invite(token, settings_logic_service, authz_service)
        assert result == claim
        repo.add_member.assert_not_called()

    def test_rejects_when_the_team_quota_is_reached(
        self, service, repo, settings_logic_service, authz_service, make_vcluster_claim
    ):
        repo.get.return_value = make_vcluster_claim(members=[Member(email="existing@example.com")])
        token = invite_tokens.generate(
            {"object_name": "u123-test-cluster", "email": "new@example.com"}
        )

        settings_logic_service.max_team_size.return_value = 1

        result = service.accept_invite(token, settings_logic_service, authz_service)

        assert result is None
        repo.add_member.assert_not_called()

    def test_refuses_an_email_that_may_not_join(
        self, service, repo, settings_logic_service, authz_service, roles, make_vcluster_claim
    ):
        roles["suspended@example.com"] = Role.SUSPENDED
        repo.get.return_value = make_vcluster_claim(object_name="u123-test-cluster")
        settings_logic_service.max_team_size.return_value = 5
        token = invite_tokens.generate(
            {"object_name": "u123-test-cluster", "email": "suspended@example.com"}
        )

        with pytest.raises(ActionNotAllowedError):
            service.accept_invite(token, settings_logic_service, authz_service)

        repo.add_member.assert_not_called()

    def test_refuses_a_suspended_member_before_saying_they_are_already_in(
        self, service, repo, settings_logic_service, authz_service, roles, make_vcluster_claim
    ):
        roles["suspended@example.com"] = Role.SUSPENDED
        repo.get.return_value = make_vcluster_claim(members=[Member(email="suspended@example.com")])
        token = invite_tokens.generate(
            {"object_name": "u123-test-cluster", "email": "suspended@example.com"}
        )

        with pytest.raises(ActionNotAllowedError):
            service.accept_invite(token, settings_logic_service, authz_service)


class TestRemoveMember:
    def test_owner_can_remove_a_member(self, service, repo, make_vcluster_claim, make_permissions):
        repo.get.return_value = make_vcluster_claim(
            owner_subject="owner-sub", members=[Member(email="bob@example.com")]
        )

        service.remove_member("u123-test-cluster", make_permissions("owner-sub"), "bob@example.com")
        repo.remove_member.assert_called_once_with("u123-test-cluster", [], "bob@example.com")

    def test_member_cannot_remove_a_member(
        self, service, repo, make_vcluster_claim, make_permissions
    ):
        repo.get.return_value = make_vcluster_claim(members=[Member(email="bob@example.com")])

        service.remove_member("u123-test-cluster", make_permissions("bobs-sub"), "bob@example.com")
        repo.remove_member.assert_not_called()


class TestGetKubeconfig:
    def test_returns_none_if_the_kubeconfig_is_missing(
        self, service, repo, make_vcluster_claim, make_permissions
    ):
        repo.get.return_value = make_vcluster_claim(owner_subject="owner-sub")
        repo.get_kubeconfig.return_value = None

        assert service.get_kubeconfig("u123-test-cluster", make_permissions("owner-sub")) is None

    def test_returns_the_claim_name_and_kubeconfig(
        self, service, repo, make_vcluster_claim, make_permissions
    ):
        repo.get.return_value = make_vcluster_claim(owner_subject="owner-sub")
        repo.get_kubeconfig.return_value = "some-kubeconfig-yaml"

        result = service.get_kubeconfig("u123-test-cluster", make_permissions("owner-sub"))
        assert result == ("test-cluster", "some-kubeconfig-yaml")


class TestGetMountedVolumeContents:
    def test_returns_none_if_there_is_no_data(
        self, service, repo, make_vcluster_claim, make_permissions
    ):
        repo.get.return_value = make_vcluster_claim(owner_subject="owner-sub")
        repo.get_mounted_volume_contents.return_value = None

        assert (
            service.get_mounted_volume_contents("u123-test-cluster", make_permissions("owner-sub"))
            is None
        )

    def test_returns_the_claim_name_and_data(
        self, service, repo, make_vcluster_claim, make_permissions
    ):
        repo.get.return_value = make_vcluster_claim(owner_subject="owner-sub")
        repo.get_mounted_volume_contents.return_value = b"some-bytes"

        result = service.get_mounted_volume_contents(
            "u123-test-cluster", make_permissions("owner-sub")
        )
        assert result == ("test-cluster", b"some-bytes")


class TestAdminGetKubeconfig:
    def test_returns_none_if_the_claim_doesnt_exist(self, admin_service, repo):
        repo.get.return_value = None

        assert admin_service.get_kubeconfig("u123-test-cluster") is None

    def test_returns_none_if_the_kubeconfig_is_missing(
        self, admin_service, repo, make_vcluster_claim
    ):
        repo.get.return_value = make_vcluster_claim()
        repo.get_kubeconfig.return_value = None

        assert admin_service.get_kubeconfig("u123-test-cluster") is None

    def test_returns_the_claim_name_and_kubeconfig(self, admin_service, repo, make_vcluster_claim):
        repo.get.return_value = make_vcluster_claim()
        repo.get_kubeconfig.return_value = "some-kubeconfig-yaml"

        result = admin_service.get_kubeconfig("u123-test-cluster")
        assert result == ("test-cluster", "some-kubeconfig-yaml")


class TestAdminDeleteAllForOwner:
    def test_deletes_only_claims_owned_by_the_given_email(
        self, admin_service, repo, make_vcluster_claim
    ):
        owner_a_first = make_vcluster_claim(
            object_name="u1-first-cluster", owner_email="bob@example.com"
        )
        owner_a_second = make_vcluster_claim(
            object_name="u1-second-cluster", owner_email="bob@example.com"
        )
        owner_b_first = make_vcluster_claim(
            object_name="u2-first-cluster", owner_email="ted@example.com"
        )

        repo.list_all.return_value = [owner_a_first, owner_a_second, owner_b_first]

        count = admin_service.delete_all_for_owner("bob@example.com")

        assert count == 2
        assert repo.delete.call_args_list == [call("u1-first-cluster"), call("u1-second-cluster")]

    def test_matches_owner_email_case_insensitively(self, admin_service, repo, make_vcluster_claim):
        repo.list_all.return_value = [
            make_vcluster_claim(object_name="u1-first-cluster", owner_email="Bob@Example.com")
        ]

        count = admin_service.delete_all_for_owner("bob@example.com")

        assert count == 1
        repo.delete.assert_called_once_with("u1-first-cluster")


class TestConfirmKeepClusterAlive:
    TOKEN = keep_alive_tokens.generate({"object_name": "u123-test-cluster"})

    def test_resets_activity_for_valid_token(
        self, service, repo, authz_service, make_vcluster_claim
    ):
        repo.get.return_value = make_vcluster_claim(object_name="u123-test-cluster")

        service.confirm_keep_alive(self.TOKEN, authz_service)

        _assert_marked_as_renewed(repo, "u123-test-cluster")

    def test_returns_none_for_invalid_token(self, service, repo, authz_service):
        assert service.confirm_keep_alive("invalid-token", authz_service) is None
        repo.patch_annotations.assert_not_called()

    def test_returns_none_if_claim_no_longer_exists(self, service, repo, authz_service):
        repo.get.return_value = None

        assert service.confirm_keep_alive(self.TOKEN, authz_service) is None
        repo.patch_annotations.assert_not_called()

    def test_refuses_a_cluster_whose_owner_is_suspended(
        self, service, repo, authz_service, roles, make_vcluster_claim
    ):
        roles["owner@example.com"] = Role.SUSPENDED
        repo.get.return_value = make_vcluster_claim(
            object_name="u123-test-cluster", owner_email="owner@example.com"
        )

        with pytest.raises(ActionNotAllowedError) as refused:
            service.confirm_keep_alive(self.TOKEN, authz_service)

        assert refused.value.reason == Reason.FROZEN
        repo.patch_annotations.assert_not_called()

    def test_refuses_without_rules(self, service, repo, authz_service, make_vcluster_claim):
        authz_service.permission_rules.return_value = None
        repo.get.return_value = make_vcluster_claim(object_name="u123-test-cluster")

        with pytest.raises(ActionNotAllowedError) as refused:
            service.confirm_keep_alive(self.TOKEN, authz_service)

        assert refused.value.reason == Reason.RULES_UNAVAILABLE
        repo.patch_annotations.assert_not_called()


class TestRenew:
    def test_owner_can_renew(self, service, repo, make_vcluster_claim, make_permissions):
        repo.get.return_value = make_vcluster_claim(owner_subject="owner-sub")

        service.renew("u123-test-cluster", make_permissions("owner-sub"))
        _assert_marked_as_renewed(repo, "u123-test-cluster")

    def test_shared_member_can_renew(self, service, repo, make_vcluster_claim, make_permissions):
        repo.get.return_value = make_vcluster_claim(members=[Member(email="bob@example.com")])

        service.renew("u123-test-cluster", make_permissions("bobs-sub", "bob@example.com"))
        _assert_marked_as_renewed(repo, "u123-test-cluster")

    def test_stranger_cannot_renew(self, service, repo, make_vcluster_claim, make_permissions):
        repo.get.return_value = make_vcluster_claim(
            owner_subject="owner-sub", members=[Member(email="bob@example.com")]
        )

        service.renew("u123-test-cluster", make_permissions("strangers-sub", "strangers@mail.com"))
        repo.patch_annotations.assert_not_called()


class TestFrozenClusters:
    """A cluster whose owner is suspended can't be used by its shared members."""

    @pytest.fixture
    def suspended_owner(self, roles):
        roles["owner@example.com"] = Role.SUSPENDED

    @pytest.fixture
    def shared_claim(self, repo, make_vcluster_claim):
        claim = make_vcluster_claim(
            owner_email="owner@example.com", members=[Member(email="bob@example.com")]
        )
        repo.get.return_value = claim
        return claim

    def test_member_cannot_change_state(
        self, service, repo, suspended_owner, shared_claim, make_permissions
    ):
        service.set_state(
            "u123-test-cluster", make_permissions("bobs-sub", "bob@example.com"), State.RUNNING
        )
        repo.patch_state.assert_not_called()

    def test_member_cannot_renew(
        self, service, repo, suspended_owner, shared_claim, make_permissions
    ):
        service.renew("u123-test-cluster", make_permissions("bobs-sub", "bob@example.com"))
        repo.patch_annotations.assert_not_called()

    def test_member_cannot_download_the_kubeconfig(
        self, service, repo, suspended_owner, shared_claim, make_permissions
    ):
        assert (
            service.get_kubeconfig(
                "u123-test-cluster", make_permissions("bobs-sub", "bob@example.com")
            )
            is None
        )
        repo.get_kubeconfig.assert_not_called()

    def test_member_cannot_download_data(
        self, service, repo, suspended_owner, shared_claim, make_permissions
    ):
        assert (
            service.get_mounted_volume_contents(
                "u123-test-cluster", make_permissions("bobs-sub", "bob@example.com")
            )
            is None
        )
        repo.get_mounted_volume_contents.assert_not_called()


class TestAdminSleepAllForOwner:
    def test_sleeps_only_the_owners_awake_clusters(self, admin_service, repo, make_vcluster_claim):
        repo.list_all.return_value = [
            make_vcluster_claim(object_name="u1-running", owner_email="Bob@Example.com"),
            make_vcluster_claim(
                object_name="u1-asleep", owner_email="bob@example.com", state=State.SLEEPING
            ),
            make_vcluster_claim(object_name="u2-other", owner_email="ted@example.com"),
        ]

        count = admin_service.sleep_all_for_owner("bob@example.com")

        assert count == 1
        repo.patch_state.assert_called_once_with("u1-running", State.SLEEPING)
