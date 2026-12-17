import json
import logging
from typing import cast
from kubernetes import client
from kubernetes.client.exceptions import ApiException

from config import config
from kube.client import core_v1_api
from kube.mutable_data_service import MutableDataKey, MutableDataService
from permissions import Rules, load_rules
from roles import DEFAULT_ROLE, Role
from ttl_cache import TTLCache

logger = logging.getLogger(__name__)


# The rules are managed by Helm and only read here, the roles are in the portal's mutable data
_RULES_CONFIGMAP_NAME = "plethos-portal-authz-rules"
_PERMISSION_RULES_KEY = "permissionRules"

_ROLES_CACHE_KEY = "roles"
_roles_cache: TTLCache[dict[str, Role]] = TTLCache(config.cache_ttl_seconds)

# Caches the parsed rules, so a broken rules ConfigMap is logged once per TTL
_RULES_CACHE_KEY = "rules"
_rules_cache: TTLCache[Rules | None] = TTLCache(config.cache_ttl_seconds)


class AuthzService:
    """Reads/writes the user roles and reads the permission rules."""

    def __init__(
        self,
        core_api: client.CoreV1Api | None = None,
        namespace: str | None = None,
    ) -> None:
        self._core = core_api or core_v1_api()
        self._namespace = namespace or config.claims_namespace
        self._data = MutableDataService(self._core, self._namespace)

    def _read_data(self, configmap_name: str) -> dict[str, str]:
        cm = cast(
            client.V1ConfigMap,
            self._core.read_namespaced_config_map(name=configmap_name, namespace=self._namespace),
        )
        return cm.data or {}

    def list_roles(self) -> dict[str, Role]:
        """Every user with a role other than the default one."""

        def fetch() -> dict[str, Role]:
            raw = self._data.read().get(MutableDataKey.USER_ROLES)
            if not raw:
                return {}

            roles: dict[str, Role] = {}
            for email, value in json.loads(raw).items():
                try:
                    role = Role(value)
                except ValueError:
                    logger.warning(f"Ignoring unknown role {value!r} for {email}")
                    continue

                if role != DEFAULT_ROLE:
                    roles[email] = role

            return roles

        return _roles_cache.get_or_set(_ROLES_CACHE_KEY, fetch)

    def get_role(self, email: str) -> Role:
        return self.list_roles().get(email.strip().lower(), DEFAULT_ROLE)

    def set_role(self, email: str, role: Role) -> None:
        """Assigns `role` to `email`, or removes the entry if it's the default role."""

        email = email.strip().lower()
        roles = dict(self.list_roles())
        if role == DEFAULT_ROLE:
            roles.pop(email, None)
        else:
            roles[email] = role

        self._data.patch(
            {MutableDataKey.USER_ROLES: json.dumps({e: r.value for e, r in roles.items()})}
        )
        _roles_cache.invalidate(_ROLES_CACHE_KEY)
        logger.info(f"Role of {email} set to {role}")

    def remove_role(self, email: str) -> None:
        self.set_role(email, DEFAULT_ROLE)

    def permission_rules(self) -> Rules | None:
        """The parsed permission rules, or None (denies everything) if they're missing or invalid."""

        def fetch() -> Rules | None:
            try:
                data = self._read_data(_RULES_CONFIGMAP_NAME)
            except ApiException as e:
                if e.status != 404:
                    raise
                logger.error(f"ConfigMap {_RULES_CONFIGMAP_NAME} not found")
                data = {}

            return load_rules(data.get(_PERMISSION_RULES_KEY))

        return _rules_cache.get_or_set(_RULES_CACHE_KEY, fetch)


def get_authz_service() -> AuthzService:
    return AuthzService()
