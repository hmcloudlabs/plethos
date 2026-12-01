"""
OIDC/SSO wiring for the portal.

The portal is IdP-agnostic: it speaks standard OpenID Connect and configures
itself entirely from the issuer's discovery document, so any compliant provider
(Keycloak, Auth0, Entra ID, Dex, Google, ...) works by pointing `OIDC_ISSUER`
at it. We rely only on standard OIDC claims (`sub`, `email`, `name`); `sub` is
the stable identifier used to scope a user's VClusterClaims. After login those
claims are kept in the signed session cookie.
"""

import logging
from dataclasses import dataclass

from authlib.integrations.starlette_client import OAuth
from fastapi import Depends
from starlette.requests import Request

from config import config
from kube.authz_service import AuthzService, get_authz_service
from permissions import Action, Permissions

logger = logging.getLogger(__name__)


SSO_PROVIDER = "sso"

oauth = OAuth()
oauth.register(
    name=SSO_PROVIDER,
    client_id=config.oidc_client_id,
    client_secret=config.oidc_client_secret or None,
    server_metadata_url=f"{config.oidc_issuer}/.well-known/openid-configuration",
    client_kwargs={
        "scope": config.oidc_scopes,
        "code_challenge_method": "S256",  # PKCE
    },
)


def sso_client():
    return oauth.create_client(SSO_PROVIDER)


_SESSION_KEY = "user"


@dataclass(frozen=True)
class User:
    sub: str
    email: str
    name: str

    @classmethod
    def from_oidc_claims(cls, oidc_claims: dict) -> "User":
        return cls(
            sub=oidc_claims["sub"],
            email=oidc_claims.get("email", ""),
            name=oidc_claims.get("name")
            or oidc_claims.get("preferred_username")
            or oidc_claims.get("email", ""),
        )

    def to_session(self) -> dict:
        return {"sub": self.sub, "email": self.email, "name": self.name}


class NotAuthenticatedError(Exception):
    """
    Raised by `require_user` when there is no logged-in user.
    """


class NotAuthorizedError(Exception):
    """
    Raised by `require(action)` when the logged-in user's role doesn't allow the action.
    """


def set_session_user(request: Request, user: User) -> None:
    request.session[_SESSION_KEY] = user.to_session()


def clear_session_user(request: Request) -> None:
    request.session.pop(_SESSION_KEY, None)


def get_session_user(request: Request) -> User | None:
    data = request.session.get(_SESSION_KEY)
    if not data:
        return None

    return User(
        sub=data["sub"],
        email=data.get("email", ""),
        name=data.get("name", ""),
    )


def require_user(request: Request) -> User:
    """FastAPI dependency which returns the logged-in user or triggers a login redirect."""

    user = get_session_user(request)
    if user is None:
        raise NotAuthenticatedError()

    return user


def permissions_for(user: User, authz_service: AuthzService) -> Permissions:
    """The `Permissions` of `user`, with their role and the rules read once."""

    return Permissions(
        sub=user.sub,
        email=user.email,
        role=authz_service.get_role(user.email),
        rules=authz_service.permission_rules(),
        owner_role=authz_service.get_role,
    )


_PERMISSIONS_STATE_KEY = "permissions"


def get_permissions(
    request: Request,
    user: User = Depends(require_user),
    authz_service: AuthzService = Depends(get_authz_service),
) -> Permissions:
    """
    FastAPI dependency: the logged-in user's `Permissions`, built once per request and kept on
    the request, so its templates use the same object (see `add_permissions`).
    """

    perms = permissions_for(user, authz_service)
    setattr(request.state, _PERMISSIONS_STATE_KEY, perms)
    return perms


def add_permissions(request: Request) -> dict:
    """
    Template context processor which adds `perms` to every template. Pages that don't depend on
    `get_permissions` get it built from the session here. If that fails (e.g. the Kubernetes API
    is down while rendering an error page), `perms` is None and the page renders without it.
    """

    perms = getattr(request.state, _PERMISSIONS_STATE_KEY, None)
    if perms is None and (user := get_session_user(request)) is not None:
        try:
            perms = permissions_for(user, AuthzService())
        except Exception:
            logger.warning("Could not resolve permissions for the template", exc_info=True)
        setattr(request.state, _PERMISSIONS_STATE_KEY, perms)

    return {"perms": perms}


def require(action: Action):
    """
    FastAPI dependency: the logged-in user's `Permissions`, but only if their role allows `action`,
    i.e. it's at least the rule's `min_role` and a suspended user never gets an action that changes
    anything. Whether the user is owner or member of a cluster and whether it's frozen is checked
    per cluster by the service.
    """

    def _dependency(perms: Permissions = Depends(get_permissions)) -> Permissions:
        if not perms.role_allows(action):
            raise NotAuthorizedError()

        return perms

    return _dependency


def add_csrf_token(request: Request):
    return {"csrf_token": request.cookies.get("csrftoken", None)}
