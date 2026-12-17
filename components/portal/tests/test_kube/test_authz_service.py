import json
from unittest.mock import create_autospec

import pytest
from kubernetes import client
from kubernetes.client.exceptions import ApiException

from conftest import default_rules_json
from kube.authz_service import (
    _PERMISSION_RULES_KEY,
    _RULES_CONFIGMAP_NAME,
    AuthzService,
    _roles_cache,
    _rules_cache,
)
from kube.mutable_data_service import _MUTABLE_DATA_CONFIGMAP_NAME, MutableDataKey, _data_cache
from permissions import Action
from roles import Role

_NAMESPACE = "plethos-system"


@pytest.fixture(autouse=True)
def clear_caches():
    """The caches are shared by every AuthzService instance."""

    _data_cache.invalidate_all()
    _roles_cache.invalidate_all()
    _rules_cache.invalidate_all()


@pytest.fixture(autouse=True)
def no_initial_values(monkeypatch):
    """Keeps the stored data exactly as each test sets it."""

    monkeypatch.setattr("kube.mutable_data_service._initial_data", dict)


@pytest.fixture
def core_api():
    return create_autospec(client.CoreV1Api, instance=True)


@pytest.fixture
def authz(core_api):
    return AuthzService(core_api=core_api, namespace=_NAMESPACE)


class TestRoles:
    def test_list_roles_parses_the_stored_json(self, authz, core_api):
        core_api.read_namespaced_config_map.return_value.data = {
            MutableDataKey.USER_ROLES: json.dumps(
                {"bob@example.com": "admin", "ted@example.com": "lecturer"}
            )
        }

        assert authz.list_roles() == {
            "bob@example.com": Role.ADMIN,
            "ted@example.com": Role.LECTURER,
        }

    def test_list_roles_ignores_unknown_role_values(self, authz, core_api):
        core_api.read_namespaced_config_map.return_value.data = {
            MutableDataKey.USER_ROLES: json.dumps(
                {"bob@example.com": "admin", "ted@example.com": "wizard"}
            )
        }

        assert authz.list_roles() == {"bob@example.com": Role.ADMIN}

    def test_list_roles_skips_explicit_default_entries(self, authz, core_api):
        core_api.read_namespaced_config_map.return_value.data = {
            MutableDataKey.USER_ROLES: json.dumps(
                {"bob@example.com": "admin", "ted@example.com": "default"}
            )
        }

        assert authz.list_roles() == {"bob@example.com": Role.ADMIN}

    def test_list_roles_empty_when_key_missing(self, authz, core_api):
        core_api.read_namespaced_config_map.return_value.data = {}

        assert authz.list_roles() == {}

    def test_get_role_defaults_to_the_default_role_for_an_unlisted_email(self, authz, core_api):
        core_api.read_namespaced_config_map.return_value.data = {
            MutableDataKey.USER_ROLES: json.dumps({"bob@example.com": "admin"})
        }

        assert authz.get_role("ted@example.com") == Role.DEFAULT

    def test_get_role_is_case_insensitive(self, authz, core_api):
        core_api.read_namespaced_config_map.return_value.data = {
            MutableDataKey.USER_ROLES: json.dumps({"ted@example.com": "lecturer"})
        }

        assert authz.get_role("Ted@Example.com") == Role.LECTURER

    def test_set_role_adds_a_new_entry(self, authz, core_api):
        core_api.read_namespaced_config_map.return_value.data = {
            MutableDataKey.USER_ROLES: json.dumps({"ted@example.com": "admin"})
        }

        authz.set_role("bob@example.com", Role.LECTURER)

        core_api.patch_namespaced_config_map.assert_called_once_with(
            name=_MUTABLE_DATA_CONFIGMAP_NAME,
            namespace=_NAMESPACE,
            body={
                "data": {
                    MutableDataKey.USER_ROLES: json.dumps(
                        {"ted@example.com": "admin", "bob@example.com": "lecturer"}
                    )
                }
            },
        )

    def test_set_role_overwrites_an_existing_entry(self, authz, core_api):
        core_api.read_namespaced_config_map.return_value.data = {
            MutableDataKey.USER_ROLES: json.dumps({"ted@example.com": "lecturer"})
        }

        authz.set_role("ted@example.com", Role.ADMIN)

        core_api.patch_namespaced_config_map.assert_called_once_with(
            name=_MUTABLE_DATA_CONFIGMAP_NAME,
            namespace=_NAMESPACE,
            body={"data": {MutableDataKey.USER_ROLES: json.dumps({"ted@example.com": "admin"})}},
        )

    def test_set_role_to_default_clears_the_entry(self, authz, core_api):
        core_api.read_namespaced_config_map.return_value.data = {
            MutableDataKey.USER_ROLES: json.dumps(
                {"ted@example.com": "admin", "bob@example.com": "lecturer"}
            )
        }

        authz.set_role("ted@example.com", Role.DEFAULT)

        core_api.patch_namespaced_config_map.assert_called_once_with(
            name=_MUTABLE_DATA_CONFIGMAP_NAME,
            namespace=_NAMESPACE,
            body={"data": {MutableDataKey.USER_ROLES: json.dumps({"bob@example.com": "lecturer"})}},
        )

    def test_remove_role_clears_the_entry(self, authz, core_api):
        core_api.read_namespaced_config_map.return_value.data = {
            MutableDataKey.USER_ROLES: json.dumps(
                {"ted@example.com": "admin", "bob@example.com": "lecturer"}
            )
        }

        authz.remove_role("ted@example.com")

        core_api.patch_namespaced_config_map.assert_called_once_with(
            name=_MUTABLE_DATA_CONFIGMAP_NAME,
            namespace=_NAMESPACE,
            body={"data": {MutableDataKey.USER_ROLES: json.dumps({"bob@example.com": "lecturer"})}},
        )

    def test_reads_the_roles_configmap(self, authz, core_api):
        core_api.read_namespaced_config_map.return_value.data = {}

        authz.list_roles()

        core_api.read_namespaced_config_map.assert_called_once_with(
            name=_MUTABLE_DATA_CONFIGMAP_NAME, namespace=_NAMESPACE
        )


class TestRolesCaching:
    def test_reads_are_cached_within_ttl(self, authz, core_api):
        core_api.read_namespaced_config_map.return_value.data = {
            MutableDataKey.USER_ROLES: json.dumps({"ted@example.com": "admin"})
        }

        authz.list_roles()
        authz.list_roles()

        assert core_api.read_namespaced_config_map.call_count == 1

    def test_writes_invalidate_the_cache(self, authz, core_api):
        core_api.read_namespaced_config_map.return_value.data = {
            MutableDataKey.USER_ROLES: json.dumps({"ted@example.com": "admin"})
        }
        authz.list_roles()

        authz.set_role("bob@example.com", Role.LECTURER)
        core_api.read_namespaced_config_map.return_value.data = {
            MutableDataKey.USER_ROLES: json.dumps(
                {"ted@example.com": "admin", "bob@example.com": "lecturer"}
            )
        }

        assert authz.list_roles() == {
            "ted@example.com": Role.ADMIN,
            "bob@example.com": Role.LECTURER,
        }
        assert core_api.read_namespaced_config_map.call_count == 2


class TestPermissionRules:
    def test_reads_and_parses_the_rules_configmap(self, authz, core_api):
        core_api.read_namespaced_config_map.return_value.data = {
            _PERMISSION_RULES_KEY: default_rules_json()
        }

        rules = authz.permission_rules()

        assert rules is not None
        assert set(rules) == set(Action)
        core_api.read_namespaced_config_map.assert_called_once_with(
            name=_RULES_CONFIGMAP_NAME, namespace=_NAMESPACE
        )

    def test_invalid_rules_give_none_and_are_parsed_once_per_ttl(self, authz, core_api, caplog):
        core_api.read_namespaced_config_map.return_value.data = {_PERMISSION_RULES_KEY: "{"}

        assert authz.permission_rules() is None
        assert authz.permission_rules() is None

        assert core_api.read_namespaced_config_map.call_count == 1
        assert caplog.text.count("Invalid permission rules") == 1

    def test_missing_key_gives_none(self, authz, core_api):
        core_api.read_namespaced_config_map.return_value.data = {}

        assert authz.permission_rules() is None

    def test_missing_configmap_gives_none(self, authz, core_api, caplog):
        core_api.read_namespaced_config_map.side_effect = ApiException(status=404)

        assert authz.permission_rules() is None
        assert f"ConfigMap {_RULES_CONFIGMAP_NAME} not found" in caplog.text

    def test_other_api_errors_are_raised(self, authz, core_api):
        core_api.read_namespaced_config_map.side_effect = ApiException(status=500)

        with pytest.raises(ApiException):
            authz.permission_rules()
