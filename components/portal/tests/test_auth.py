from starlette.requests import Request
import pytest

from auth import (
    NotAuthenticatedError,
    NotAuthorizedError,
    User,
    add_permissions,
    clear_session_user,
    get_permissions,
    get_session_user,
    permissions_for,
    require,
    require_user,
    set_session_user,
)
from kube.authz_service import AuthzService
from permissions import Action
from roles import Role


def make_request() -> Request:
    return Request({"type": "http", "session": {}})


def make_user(sub: str = "user-1", email: str = "bob@example.com", name: str = "bob") -> User:
    return User(sub=sub, email=email, name=name)


class TestFromClaims:
    def test_uses_all_standard_fields(self):
        user = User.from_oidc_claims({"sub": "abc", "email": "bob@example.com", "name": "bob"})
        assert user == User(sub="abc", email="bob@example.com", name="bob")

    def test_falls_back_to_preferred_username_when_name_missing(self):
        user = User.from_oidc_claims(
            {"sub": "abc", "email": "bob@example.com", "preferred_username": "bob"}
        )
        assert user.name == "bob"

    def test_falls_back_to_email_when_name_and_preferred_username_missing(self):
        user = User.from_oidc_claims({"sub": "abc", "email": "bob@example.com"})
        assert user.name == "bob@example.com"


class TestSessionHelpers:
    def test_set_then_get_round_trip(self):
        request = make_request()
        user = make_user()

        set_session_user(request, user)

        assert get_session_user(request) == user

    def test_clear_removes_the_session_entry(self):
        request = make_request()
        set_session_user(request, make_user())

        clear_session_user(request)
        assert get_session_user(request) is None

        clear_session_user(request)  # calling again doesn't raise


class TestRequireUser:
    def test_returns_the_logged_in_user(self):
        request = make_request()
        user = make_user()
        set_session_user(request, user)

        assert require_user(request) == user

    def test_raises_when_not_logged_in(self):
        with pytest.raises(NotAuthenticatedError):
            require_user(make_request())


class TestPermissionsFor:
    def test_reads_the_role_and_the_rules(self, authz_service, roles):
        roles["bob@example.com"] = Role.LECTURER

        perms = permissions_for(make_user(), authz_service)

        assert (perms.sub, perms.email, perms.role) == ("user-1", "bob@example.com", Role.LECTURER)
        assert perms.rules == authz_service.permission_rules.return_value
        assert perms.can(Action.VIEW_TEACHING_OVERVIEW)

    def test_owner_roles_come_from_the_same_service(
        self, authz_service, roles, make_vcluster_claim
    ):
        roles["owner@example.com"] = Role.SUSPENDED

        perms = permissions_for(make_user(), authz_service)

        assert perms.is_frozen(make_vcluster_claim(owner_email="owner@example.com"))

    def test_get_permissions_is_the_same_for_the_logged_in_user(self, authz_service):
        user = make_user()

        assert get_permissions(make_request(), user, authz_service) == permissions_for(
            user, authz_service
        )

    def test_get_permissions_keeps_them_for_the_templates(self, authz_service):
        request = make_request()

        perms = get_permissions(request, make_user(), authz_service)

        assert add_permissions(request) == {"perms": perms}


class TestAddPermissions:
    def test_none_without_a_logged_in_user(self):
        assert add_permissions(make_request()) == {"perms": None}

    def test_builds_them_from_the_session(self, use_roles_everywhere, roles):
        roles["bob@example.com"] = Role.ADMIN
        request = make_request()
        set_session_user(request, make_user())

        perms = add_permissions(request)["perms"]

        assert perms.role == Role.ADMIN

    def test_none_when_the_role_lookup_fails(self, monkeypatch):
        def kubernetes_down(self):
            raise RuntimeError("Kubernetes API unreachable")

        monkeypatch.setattr(AuthzService, "list_roles", kubernetes_down)
        request = make_request()
        set_session_user(request, make_user())

        assert add_permissions(request) == {"perms": None}


class TestRequire:
    def test_returns_the_permissions_when_the_role_allows_the_action(self, authz_service):
        perms = permissions_for(make_user(), authz_service)

        assert require(Action.CREATE_CLUSTER)(perms) is perms

    @pytest.mark.parametrize(
        ("role", "action"),
        [
            (Role.DEFAULT, Action.VIEW_ADMIN),
            (Role.LECTURER, Action.MANAGE_ROLES),
            (Role.SUSPENDED, Action.SLEEP),
            (Role.SUSPENDED, Action.CREATE_CLUSTER),
        ],
    )
    def test_raises_when_the_role_does_not_allow_it(self, authz_service, roles, role, action):
        roles["bob@example.com"] = role
        perms = permissions_for(make_user(), authz_service)

        with pytest.raises(NotAuthorizedError):
            require(action)(perms)

    def test_a_cluster_action_only_checks_the_role(self, authz_service):
        perms = permissions_for(make_user(), authz_service)

        assert require(Action.DELETE)(perms) is perms
