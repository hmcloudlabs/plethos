import os

# Must be set before `config` is first imported.
os.environ.setdefault("PORTAL_SESSION_SECRET", "test-session-secret-at-least-32-chars")
os.environ.setdefault("CSRF_TOKEN_SECRET", "test-csrf-token-secret-at-least-32-chars")

import json
from base64 import b64encode
from pathlib import Path
from unittest.mock import create_autospec
import itsdangerous
import pytest
from fastapi.testclient import TestClient

from auth import User
from config import config
from kube.authz_service import AuthzService
from kube.vclusterclaim_model import VClusterClaim
from main import app
from permissions import Permissions, Rules, parse_rules
from roles import DEFAULT_ROLE, Role
from shared.vclusterclaim import Member, State, VClusterClaimSpec, VClusterClaimStatus


DEFAULT_RULES_PATH = (
    Path(__file__).parents[3] / "charts" / "plethos" / "files" / "permission-rules.json"
)


def default_rules_json() -> str:
    return DEFAULT_RULES_PATH.read_text(encoding="utf-8")


def default_rules() -> Rules:
    return parse_rules(default_rules_json())


def session_cookie(user: User) -> str:
    """Signed session cookie for `user`, for tests that don't override the auth dependencies."""

    signer = itsdangerous.TimestampSigner(config.session_secret)
    payload = b64encode(json.dumps({"user": user.to_session()}).encode("utf-8"))
    return signer.sign(payload).decode("utf-8")


def make_test_client(seed_url: str) -> TestClient:
    """Custom TestClient that carries CSRF token."""

    client = TestClient(app, base_url="https://testserver")

    client.get(seed_url)
    client.headers["x-csrftoken"] = client.cookies["csrftoken"]

    return client


@pytest.fixture
def make_vcluster_claim():
    def _make(
        name: str = "test-cluster",
        object_name: str | None = None,
        owner_subject: str = "owner-sub",
        owner_email: str = "owner@example.com",
        members: list[Member] | None = None,
        state: State = State.RUNNING,
        status: VClusterClaimStatus | None = None,
        annotations: dict[str, str] | None = None,
        creation_timestamp: str | None = "2024-01-01T00:00:00Z",
        v_cluster_version: str = "0.35.0",
    ) -> VClusterClaim:
        return VClusterClaim(
            # In reality object_name is derived from the given name but still
            # allow passing fabricated object_name for tests that need one.
            object_name=object_name or f"u123-{name}",
            spec=VClusterClaimSpec(
                name=name,
                owner_subject=owner_subject,
                owner_email=owner_email,
                members=members or [],
                state=state,
                v_cluster_version=v_cluster_version,
            ),
            status=status or VClusterClaimStatus(),
            creation_timestamp=creation_timestamp,
            annotations=annotations or {},
        )

    return _make


@pytest.fixture
def roles() -> dict[str, Role]:
    """
    The roles of a test (lowercased email -> role), everyone else has the default role.
    """

    return {}


def _role_of(roles: dict[str, Role], email: str) -> Role:
    return roles.get(email.strip().lower(), DEFAULT_ROLE)


@pytest.fixture
def authz_service(roles):
    """An AuthzService mock that reads `roles` and serves the chart's default permission rules."""

    service = create_autospec(AuthzService, instance=True)
    service.list_roles.side_effect = lambda: dict(roles)
    service.get_role.side_effect = lambda email: _role_of(roles, email)
    service.permission_rules.return_value = default_rules()
    return service


@pytest.fixture
def use_roles_everywhere(monkeypatch, roles):

    monkeypatch.setattr(AuthzService, "list_roles", lambda self: dict(roles))
    monkeypatch.setattr(AuthzService, "permission_rules", lambda self: default_rules())


@pytest.fixture
def make_permissions(roles):
    """Builds the `Permissions` of a caller."""

    def _make(sub: str, email: str = "", role: Role | None = None) -> Permissions:
        return Permissions(
            sub=sub,
            email=email,
            role=role if role is not None else _role_of(roles, email),
            rules=default_rules(),
            owner_role=lambda owner_email: _role_of(roles, owner_email),
        )

    return _make
