import json
import logging
from enum import StrEnum
from typing import cast
import yaml
from kubernetes import client
from kubernetes.client.exceptions import ApiException

from config import config
from kube.client import core_v1_api
from roles import Role
from ttl_cache import TTLCache

logger = logging.getLogger(__name__)


_MUTABLE_DATA_CONFIGMAP_NAME = "plethos-portal-mutable-data"

_DATA_CACHE_KEY = "data"
_data_cache: TTLCache[dict[str, str]] = TTLCache(config.cache_ttl_seconds)


class MutableDataKey(StrEnum):
    MAX_VCLUSTERS_PER_USER = "maxVclustersPerUser"
    MAX_VCLUSTERS_PER_USER_OVERRIDES = "maxVclustersPerUserOverrides"
    MAX_VCLUSTERS_LECTURER = "maxVclustersLecturer"
    MAX_TEAM_SIZE = "maxTeamSize"
    MAX_TEAM_SIZE_OVERRIDES = "maxTeamSizeOverrides"
    USER_ROLES = "userRoles"


def _initial_data() -> dict[str, str]:
    return {
        MutableDataKey.MAX_VCLUSTERS_PER_USER: str(config.initial_max_vclusters_per_user),
        MutableDataKey.MAX_VCLUSTERS_LECTURER: config.initial_max_vclusters_lecturer,
        MutableDataKey.MAX_TEAM_SIZE: str(config.initial_max_team_size),
        MutableDataKey.USER_ROLES: json.dumps(
            {email: Role.ADMIN.value for email in config.initial_admin_emails}
        ),
    }


class MutableDataService:
    """
    Reads/writes the data that admins change in the portal, backed by a ConfigMap that the portal
    creates itself and Helm doesn't manage.
    """

    def __init__(
        self,
        core_api: client.CoreV1Api | None = None,
        namespace: str | None = None,
    ) -> None:
        self._core = core_api or core_v1_api()
        self._namespace = namespace or config.claims_namespace

    def _read_data(self, configmap_name: str) -> dict[str, str]:
        cm = cast(
            client.V1ConfigMap,
            self._core.read_namespaced_config_map(name=configmap_name, namespace=self._namespace),
        )
        return cm.data or {}

    def _create(self) -> dict[str, str]:
        data = _initial_data()
        body = client.V1ConfigMap(
            metadata=client.V1ObjectMeta(name=_MUTABLE_DATA_CONFIGMAP_NAME),
            data=data,
        )
        try:
            self._core.create_namespaced_config_map(namespace=self._namespace, body=body)
        except ApiException as e:
            if e.status != 409:
                raise
            # Another replica created it first
            return self._read_data(_MUTABLE_DATA_CONFIGMAP_NAME)

        logger.info(f"Created ConfigMap {_MUTABLE_DATA_CONFIGMAP_NAME}")
        return data

    def _add_missing(self, data: dict[str, str]) -> dict[str, str]:
        """Writes the initial value of every key missing from `data` and returns all of it."""

        missing = {key: value for key, value in _initial_data().items() if key not in data}
        if not missing:
            return data

        self._core.patch_namespaced_config_map(
            name=_MUTABLE_DATA_CONFIGMAP_NAME,
            namespace=self._namespace,
            body={"data": missing},
        )
        logger.info(
            f"Added missing keys {', '.join(sorted(missing))} to ConfigMap {_MUTABLE_DATA_CONFIGMAP_NAME}"
        )
        return data | missing

    def read(self) -> dict[str, str]:
        """The stored data; creates the ConfigMap or its missing keys from the initial values."""

        def fetch() -> dict[str, str]:
            try:
                data = self._read_data(_MUTABLE_DATA_CONFIGMAP_NAME)
            except ApiException as e:
                if e.status != 404:
                    raise
                return self._create()

            return self._add_missing(data)

        return _data_cache.get_or_set(_DATA_CACHE_KEY, fetch)

    def patch(self, data: dict[str, str]) -> None:
        """Updates the given keys and keeps the others."""

        self.read()
        self._core.patch_namespaced_config_map(
            name=_MUTABLE_DATA_CONFIGMAP_NAME,
            namespace=self._namespace,
            body={"data": data},
        )
        _data_cache.invalidate(_DATA_CACHE_KEY)

    def export(self) -> str:
        """The stored data as a ConfigMap manifest for `kubectl apply -f`."""

        manifest = {
            "apiVersion": "v1",
            "kind": "ConfigMap",
            "metadata": {"name": _MUTABLE_DATA_CONFIGMAP_NAME},
            "data": {str(key): value for key, value in sorted(self.read().items())},
        }
        return yaml.safe_dump(manifest, sort_keys=False)


def get_mutable_data_service() -> MutableDataService:
    return MutableDataService()
