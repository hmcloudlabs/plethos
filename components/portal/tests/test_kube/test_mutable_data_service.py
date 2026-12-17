import json
from dataclasses import replace
from unittest.mock import create_autospec

import pytest
import yaml
from kubernetes import client
from kubernetes.client.exceptions import ApiException

from config import config
from kube.mutable_data_service import (
    _MUTABLE_DATA_CONFIGMAP_NAME,
    MutableDataKey,
    MutableDataService,
    _data_cache,
)

_NAMESPACE = "plethos-system"

_INITIAL_DATA = {
    MutableDataKey.MAX_VCLUSTERS_PER_USER: "5",
    MutableDataKey.MAX_VCLUSTERS_LECTURER: "10",
    MutableDataKey.MAX_TEAM_SIZE: "4",
    MutableDataKey.USER_ROLES: json.dumps({"ada@example.com": "admin"}),
}


@pytest.fixture(autouse=True)
def clear_data_cache():
    """The cache is shared by every MutableDataService instance."""

    _data_cache.invalidate_all()


@pytest.fixture(autouse=True)
def initial_values(monkeypatch):
    monkeypatch.setattr(
        "kube.mutable_data_service.config",
        replace(
            config,
            initial_admin_emails=("ada@example.com",),
            initial_max_vclusters_per_user=5,
            initial_max_vclusters_lecturer="10",
            initial_max_team_size=4,
        ),
    )


@pytest.fixture
def configmaps() -> dict[str, dict[str, str]]:
    """The data of the ConfigMaps that exist, by name."""

    return {}


@pytest.fixture
def core_api(configmaps):
    core_api = create_autospec(client.CoreV1Api, instance=True)

    def read(name: str, namespace: str) -> client.V1ConfigMap:
        if name not in configmaps:
            raise ApiException(status=404)
        return client.V1ConfigMap(data=configmaps[name])

    core_api.read_namespaced_config_map.side_effect = read
    return core_api


@pytest.fixture
def service(core_api):
    return MutableDataService(core_api=core_api, namespace=_NAMESPACE)


class TestRead:
    def test_returns_the_stored_data(self, service, core_api, configmaps):
        configmaps[_MUTABLE_DATA_CONFIGMAP_NAME] = _INITIAL_DATA | {
            MutableDataKey.MAX_TEAM_SIZE: "3"
        }

        data = service.read()

        assert data == _INITIAL_DATA | {MutableDataKey.MAX_TEAM_SIZE: "3"}
        core_api.create_namespaced_config_map.assert_not_called()
        core_api.patch_namespaced_config_map.assert_not_called()

    def test_adds_missing_keys_from_the_initial_values(self, service, core_api, configmaps):
        configmaps[_MUTABLE_DATA_CONFIGMAP_NAME] = {
            MutableDataKey.MAX_VCLUSTERS_PER_USER: "2",
            MutableDataKey.MAX_TEAM_SIZE: "3",
        }

        data = service.read()

        assert data == _INITIAL_DATA | {
            MutableDataKey.MAX_VCLUSTERS_PER_USER: "2",
            MutableDataKey.MAX_TEAM_SIZE: "3",
        }
        core_api.patch_namespaced_config_map.assert_called_once_with(
            name=_MUTABLE_DATA_CONFIGMAP_NAME,
            namespace=_NAMESPACE,
            body={
                "data": {
                    MutableDataKey.MAX_VCLUSTERS_LECTURER: "10",
                    MutableDataKey.USER_ROLES: json.dumps({"ada@example.com": "admin"}),
                }
            },
        )

    def test_caches_the_data(self, service, core_api, configmaps):
        configmaps[_MUTABLE_DATA_CONFIGMAP_NAME] = {MutableDataKey.MAX_TEAM_SIZE: "3"}

        service.read()
        service.read()

        core_api.read_namespaced_config_map.assert_called_once()

    def test_raises_on_other_api_errors(self, service, core_api):
        core_api.read_namespaced_config_map.side_effect = ApiException(status=500)

        with pytest.raises(ApiException):
            service.read()


class TestCreate:
    def test_creates_the_configmap_from_the_initial_values(self, service, core_api):
        data = service.read()

        assert data == _INITIAL_DATA
        core_api.create_namespaced_config_map.assert_called_once()
        body = core_api.create_namespaced_config_map.call_args.kwargs["body"]
        assert body.metadata.name == _MUTABLE_DATA_CONFIGMAP_NAME
        assert body.data == _INITIAL_DATA

    def test_reads_the_configmap_another_replica_created(self, service, core_api, configmaps):
        def create(namespace: str, body: client.V1ConfigMap) -> None:
            configmaps[_MUTABLE_DATA_CONFIGMAP_NAME] = {MutableDataKey.MAX_TEAM_SIZE: "8"}
            raise ApiException(status=409)

        core_api.create_namespaced_config_map.side_effect = create

        data = service.read()

        assert data == {MutableDataKey.MAX_TEAM_SIZE: "8"}


class TestPatch:
    def test_patches_the_given_keys(self, service, core_api, configmaps):
        configmaps[_MUTABLE_DATA_CONFIGMAP_NAME] = _INITIAL_DATA

        service.patch({MutableDataKey.MAX_TEAM_SIZE: "6"})

        core_api.patch_namespaced_config_map.assert_called_once_with(
            name=_MUTABLE_DATA_CONFIGMAP_NAME,
            namespace=_NAMESPACE,
            body={"data": {MutableDataKey.MAX_TEAM_SIZE: "6"}},
        )

    def test_rereads_after_a_patch(self, service, core_api, configmaps):
        configmaps[_MUTABLE_DATA_CONFIGMAP_NAME] = _INITIAL_DATA
        service.read()

        service.patch({MutableDataKey.MAX_TEAM_SIZE: "6"})
        configmaps[_MUTABLE_DATA_CONFIGMAP_NAME] = _INITIAL_DATA | {
            MutableDataKey.MAX_TEAM_SIZE: "6"
        }

        assert service.read()[MutableDataKey.MAX_TEAM_SIZE] == "6"

    def test_creates_the_configmap_before_patching(self, service, core_api):
        service.patch({MutableDataKey.MAX_TEAM_SIZE: "6"})

        core_api.create_namespaced_config_map.assert_called_once()
        core_api.patch_namespaced_config_map.assert_called_once()


class TestExport:
    def test_exports_a_configmap_manifest(self, service, configmaps):
        configmaps[_MUTABLE_DATA_CONFIGMAP_NAME] = _INITIAL_DATA

        manifest = yaml.safe_load(service.export())

        assert manifest == {
            "apiVersion": "v1",
            "kind": "ConfigMap",
            "metadata": {"name": _MUTABLE_DATA_CONFIGMAP_NAME},
            "data": {str(key): value for key, value in _INITIAL_DATA.items()},
        }
