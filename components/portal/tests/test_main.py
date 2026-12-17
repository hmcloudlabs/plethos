from unittest.mock import AsyncMock, MagicMock, create_autospec
from urllib.parse import parse_qs, urlparse
import pytest
from fastapi.testclient import TestClient
from markupsafe import escape

import auth
from auth import User, require_user
from config import config
from conftest import make_test_client, session_cookie
from htmx_errors import (
    FORBIDDEN_MESSAGE,
    NOT_FOUND_MESSAGE,
    SERVER_ERROR_MESSAGE,
    SESSION_EXPIRED_MESSAGE,
)
from kube.authz_service import AuthzService
from kube.settings_logic_service import SettingsLogicService
from kube.vclusterclaim_service import VClusterClaimUserService
from main import app
from pages.clusters import get_settings_logic_service, get_vcc_user_service
from roles import Role


@pytest.fixture
def client():
    yield TestClient(app)
    app.dependency_overrides.clear()


class TestAuthExceptionHandlers:
    def test_redirects_to_login_when_not_authenticated(self, client):
        res = client.get("/clusters", follow_redirects=False)

        assert res.status_code == 303
        assert res.headers["location"] == "/login"

    @pytest.mark.parametrize("role", [Role.SUSPENDED, Role.DEFAULT, Role.LECTURER])
    @pytest.mark.parametrize(
        "path", ["/admin", "/admin/clusters/list", "/admin/clusters/u123-test-cluster/logs"]
    )
    def test_prevents_non_admins_to_access_admin_area(
        self, client, role, path, roles, authz_service
    ):
        user = User(sub="user-1-sub", email="bob@example.com", name="bob")
        client.cookies.set("session", session_cookie(user))

        roles[user.email] = role
        app.dependency_overrides[auth.get_authz_service] = lambda: authz_service

        res = client.get(path)

        assert res.status_code == 403
        assert "Forbidden" in res.text


class TestNotFoundHandler:
    def test_renders_404_page_for_unknown_route(self, client):
        res = client.get("/does-not-exist")

        assert res.status_code == 404
        assert "text/html" in res.headers["content-type"]
        assert "404.svg" in res.text


class TestHtmxErrorToasts:
    """Failed htmx requests get an error toast."""

    OOB = 'hx-swap-oob="beforeend:#toast-container"'

    def _assert_error_toast(self, res, status_code: int, message: str) -> None:
        assert res.status_code == status_code
        assert res.headers["HX-Reswap"] == "none"
        assert self.OOB in res.text
        assert "text-bg-danger" in res.text
        assert str(escape(message)) in res.text

    def test_not_found(self, client):
        res = client.get("/does-not-exist", headers={"HX-Request": "true"})

        self._assert_error_toast(res, 404, NOT_FOUND_MESSAGE)

    def test_not_found_raised_by_a_route(self, authz_service):
        """The two `HTTPException(404)` of the member panel."""

        user = User(sub="user-1-sub", email="bob@example.com", name="bob")
        app.dependency_overrides[require_user] = lambda: user
        app.dependency_overrides[auth.get_authz_service] = lambda: authz_service
        vcc_service = create_autospec(VClusterClaimUserService, instance=True)
        vcc_service.remove_member.return_value = None
        app.dependency_overrides[get_vcc_user_service] = lambda: vcc_service
        app.dependency_overrides[get_settings_logic_service] = lambda: create_autospec(
            SettingsLogicService, instance=True
        )
        client = make_test_client("/healthz")

        res = client.post(
            "/clusters/u123-gone/members/remove",
            data={"email": "alice@example.com"},
            headers={"HX-Request": "true"},
            follow_redirects=False,
        )

        self._assert_error_toast(res, 404, NOT_FOUND_MESSAGE)
        vcc_service.remove_member.assert_called_once()

    def test_forbidden_after_a_role_change(self, client, authz_service):
        user = User(sub="user-1-sub", email="bob@example.com", name="bob")
        client.cookies.set("session", session_cookie(user))
        app.dependency_overrides[auth.get_authz_service] = lambda: authz_service

        res = client.get("/admin/clusters/list", headers={"HX-Request": "true"})

        self._assert_error_toast(res, 403, FORBIDDEN_MESSAGE)

    def test_missing_csrf_token(self, client):
        res = client.post("/clusters/u123-test-cluster/sleep", headers={"HX-Request": "true"})

        self._assert_error_toast(res, 403, SESSION_EXPIRED_MESSAGE)

    def test_wrong_csrf_token(self, client):
        client.get("/healthz")  # sets the csrftoken cookie

        res = client.post(
            "/clusters/u123-test-cluster/sleep",
            headers={"HX-Request": "true", "X-CSRFToken": "not-the-token"},
        )

        self._assert_error_toast(res, 403, SESSION_EXPIRED_MESSAGE)

    def test_non_htmx_requests_keep_their_plain_responses(self, client):
        assert client.post("/clusters/u123-test-cluster/sleep").text == (
            "CSRF token verification failed"
        )
        assert "404.svg" in client.get("/does-not-exist").text


class TestLogout:
    @staticmethod
    def _mock_sso(monkeypatch, metadata: dict):
        sso = MagicMock()
        sso.load_server_metadata = AsyncMock(return_value=metadata)
        monkeypatch.setattr("main.sso_client", lambda: sso)

    def test_clears_session_and_ends_idp_session(self, client, monkeypatch):
        self._mock_sso(monkeypatch, {"end_session_endpoint": "http://idp.example/logout"})
        user = User(sub="user-1-sub", email="bob@example.com", name="bob")
        client.cookies.set("session", session_cookie(user))

        res = client.get("/logout", follow_redirects=False)

        assert res.status_code == 303
        location = urlparse(res.headers["location"])
        assert (
            f"{location.scheme}://{location.netloc}{location.path}" == "http://idp.example/logout"
        )
        assert parse_qs(location.query) == {
            "client_id": [config.oidc_client_id],
            "post_logout_redirect_uri": ["http://testserver/"],
        }
        assert "session=null" in res.headers["set-cookie"]

    def test_redirects_home_when_idp_has_no_end_session_endpoint(self, client, monkeypatch):
        self._mock_sso(monkeypatch, {})
        user = User(sub="user-1-sub", email="bob@example.com", name="bob")
        client.cookies.set("session", session_cookie(user))

        res = client.get("/logout", follow_redirects=False)

        assert res.status_code == 303
        assert res.headers["location"] == "/"
        assert "session=null" in res.headers["set-cookie"]


class TestServerErrorHandler:
    @pytest.fixture
    def failing_client(self, authz_service):
        user = User(sub="user-1-sub", email="bob@example.com", name="bob")
        app.dependency_overrides[require_user] = lambda: user
        app.dependency_overrides[auth.get_authz_service] = lambda: authz_service
        vcc_service = create_autospec(VClusterClaimUserService, instance=True)
        vcc_service.list_for_owner.side_effect = RuntimeError("Kubernetes API unreachable")
        vcc_service.set_state.side_effect = RuntimeError("Kubernetes API unreachable")
        app.dependency_overrides[get_vcc_user_service] = lambda: vcc_service

        client = TestClient(app, base_url="https://testserver", raise_server_exceptions=False)
        client.get("/healthz")
        client.headers["x-csrftoken"] = client.cookies["csrftoken"]
        yield client
        app.dependency_overrides.clear()

    def test_renders_500_page(self, failing_client):
        res = failing_client.get("/clusters")

        assert res.status_code == 500
        assert "text/html" in res.headers["content-type"]
        assert "Something went wrong" in res.text
        assert 'href="/"' in res.text

    def test_htmx_requests_get_an_error_toast(self, failing_client):
        res = failing_client.post(
            "/clusters/u123-test-cluster/sleep", headers={"HX-Request": "true"}
        )

        assert res.status_code == 500
        assert res.headers["HX-Reswap"] == "none"
        assert 'hx-swap-oob="beforeend:#toast-container"' in res.text
        assert str(escape(SERVER_ERROR_MESSAGE)) in res.text

    def test_shows_the_signed_in_user(self, failing_client, monkeypatch):
        monkeypatch.setattr(AuthzService, "list_roles", lambda self: {})
        failing_client.cookies.set(
            "session", session_cookie(User(sub="user-1-sub", email="bob@example.com", name="bob"))
        )

        res = failing_client.get("/clusters")

        assert res.status_code == 500
        assert "bob@example.com" in res.text

    def test_still_renders_when_the_role_lookup_fails_too(self, failing_client, monkeypatch):
        def kubernetes_down(self):
            raise RuntimeError("Kubernetes API unreachable")

        monkeypatch.setattr(AuthzService, "list_roles", kubernetes_down)
        failing_client.cookies.set(
            "session", session_cookie(User(sub="user-1-sub", email="bob@example.com", name="bob"))
        )

        res = failing_client.get("/clusters")

        assert res.status_code == 500
        assert "Something went wrong" in res.text
