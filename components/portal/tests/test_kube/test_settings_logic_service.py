import json
from unittest.mock import create_autospec

import pytest
from kubernetes import client

from config import config
from kube.authz_service import _roles_cache
from kube.mutable_data_service import _MUTABLE_DATA_CONFIGMAP_NAME, MutableDataKey, _data_cache
from kube.settings_logic_service import SettingsLogicService

_NAMESPACE = "plethos-system"


@pytest.fixture(autouse=True)
def clear_caches():
    """
    The caches are globally shared by every service instance,
    so we clear them that they wont leak into the next test.
    """

    _data_cache.invalidate_all()
    _roles_cache.invalidate_all()


@pytest.fixture(autouse=True)
def no_initial_values(monkeypatch):
    """Keeps the stored data exactly as each test sets it."""

    monkeypatch.setattr("kube.mutable_data_service._initial_data", dict)


@pytest.fixture
def core_api():
    return create_autospec(client.CoreV1Api, instance=True)


@pytest.fixture
def settings(core_api):
    return SettingsLogicService(core_api=core_api, namespace=_NAMESPACE)


class TestMaxClusters:
    def test_returns_the_default_when_no_override(self, settings, core_api):
        core_api.read_namespaced_config_map.return_value.data = {
            MutableDataKey.MAX_VCLUSTERS_PER_USER: "3"
        }

        assert settings.max_clusters_per_user("bob@example.com") == 3

    def test_returns_the_override_for_that_email(self, settings, core_api):
        core_api.read_namespaced_config_map.return_value.data = {
            MutableDataKey.MAX_VCLUSTERS_PER_USER: "3",
            MutableDataKey.MAX_VCLUSTERS_PER_USER_OVERRIDES: json.dumps({"bob@example.com": 10}),
        }

        assert settings.max_clusters_per_user("Bob@Example.com") == 10

    def test_raises_if_the_configmap_is_missing_key(self, settings, core_api):
        core_api.read_namespaced_config_map.return_value.data = {}

        with pytest.raises(RuntimeError):
            settings.max_clusters_per_user()

    def test_set_override(self, settings, core_api):
        core_api.read_namespaced_config_map.return_value.data = {
            MutableDataKey.MAX_VCLUSTERS_PER_USER_OVERRIDES: "{}"
        }

        settings.set_max_clusters_override("bob@example.com", 7)

        core_api.patch_namespaced_config_map.assert_called_once_with(
            name=_MUTABLE_DATA_CONFIGMAP_NAME,
            namespace=_NAMESPACE,
            body={
                "data": {
                    MutableDataKey.MAX_VCLUSTERS_PER_USER_OVERRIDES: json.dumps(
                        {"bob@example.com": 7}
                    )
                }
            },
        )

    def test_set_override_none_clears_existing_override(self, settings, core_api):
        core_api.read_namespaced_config_map.return_value.data = {
            MutableDataKey.MAX_VCLUSTERS_PER_USER_OVERRIDES: json.dumps({"bob@example.com": 7})
        }

        settings.set_max_clusters_override("bob@example.com", None)

        core_api.patch_namespaced_config_map.assert_called_once_with(
            name=_MUTABLE_DATA_CONFIGMAP_NAME,
            namespace=_NAMESPACE,
            body={"data": {MutableDataKey.MAX_VCLUSTERS_PER_USER_OVERRIDES: json.dumps({})}},
        )


class TestLecturerLimits:
    @staticmethod
    def _configmap(**extra: str) -> dict[str, str]:
        return {
            MutableDataKey.MAX_VCLUSTERS_PER_USER: "3",
            MutableDataKey.USER_ROLES: json.dumps(
                {
                    "ted@example.com": "lecturer",
                    "ada@example.com": "admin",
                    "olga@example.com": "suspended",
                }
            ),
            **extra,
        }

    @pytest.mark.parametrize("email", ["ted@example.com", "ada@example.com"])
    def test_lecturers_and_admins_get_the_lecturer_limit(self, settings, core_api, email):
        core_api.read_namespaced_config_map.return_value.data = self._configmap(
            **{MutableDataKey.MAX_VCLUSTERS_LECTURER: "10"}
        )

        assert settings.max_clusters_per_user(email) == 10

    @pytest.mark.parametrize("email", ["bob@example.com", "olga@example.com"])
    def test_default_and_suspended_users_keep_the_global_limit(self, settings, core_api, email):
        core_api.read_namespaced_config_map.return_value.data = self._configmap(
            **{MutableDataKey.MAX_VCLUSTERS_LECTURER: "10"}
        )

        assert settings.max_clusters_per_user(email) == 3

    def test_a_per_user_override_beats_the_lecturer_limit(self, settings, core_api):
        core_api.read_namespaced_config_map.return_value.data = self._configmap(
            **{
                MutableDataKey.MAX_VCLUSTERS_LECTURER: "10",
                MutableDataKey.MAX_VCLUSTERS_PER_USER_OVERRIDES: json.dumps({"ted@example.com": 2}),
            }
        )

        assert settings.max_clusters_per_user("Ted@Example.com") == 2

    def test_lecturers_fall_back_to_the_global_limit_when_never_configured(
        self, settings, core_api
    ):
        core_api.read_namespaced_config_map.return_value.data = self._configmap()

        assert settings.max_clusters_per_user("ted@example.com") == 3
        assert settings.max_clusters_lecturer() == 3

    def test_an_empty_value_counts_as_not_configured(self, settings, core_api):
        core_api.read_namespaced_config_map.return_value.data = self._configmap(
            **{MutableDataKey.MAX_VCLUSTERS_LECTURER: ""}
        )

        assert settings.max_clusters_lecturer() == 3

    def test_set_max_clusters_lecturer(self, settings, core_api):
        core_api.read_namespaced_config_map.return_value.data = self._configmap()

        settings.set_max_clusters_lecturer(8)

        core_api.patch_namespaced_config_map.assert_called_once_with(
            name=_MUTABLE_DATA_CONFIGMAP_NAME,
            namespace=_NAMESPACE,
            body={"data": {MutableDataKey.MAX_VCLUSTERS_LECTURER: "8"}},
        )


class TestExpiryPeriodDays:
    @pytest.mark.parametrize("email", ["Ted@Example.com", "ada@example.com"])
    def test_lecturers_and_admins_get_the_longer_period(self, settings, core_api, email):
        core_api.read_namespaced_config_map.return_value.data = {
            MutableDataKey.USER_ROLES: json.dumps(
                {"ted@example.com": "lecturer", "ada@example.com": "admin"}
            )
        }

        assert settings.expiry_period_days(email) == config.lecturer_expiry_period_days

    @pytest.mark.parametrize("email", ["bob@example.com", "olga@example.com"])
    def test_default_and_suspended_users_get_the_regular_period(self, settings, core_api, email):
        core_api.read_namespaced_config_map.return_value.data = {
            MutableDataKey.USER_ROLES: json.dumps({"olga@example.com": "suspended"})
        }

        assert settings.expiry_period_days(email) == config.expiry_period_days


class TestMaxTeamSize:
    def test_returns_the_default_when_no_override(self, settings, core_api):
        core_api.read_namespaced_config_map.return_value.data = {MutableDataKey.MAX_TEAM_SIZE: "5"}

        assert settings.max_team_size() == 5

    def test_returns_the_override_for_that_email(self, settings, core_api):
        core_api.read_namespaced_config_map.return_value.data = {
            MutableDataKey.MAX_TEAM_SIZE: "5",
            MutableDataKey.MAX_TEAM_SIZE_OVERRIDES: json.dumps({"bob@example.com": 12}),
        }

        assert settings.max_team_size("Bob@Example.com") == 12

    def test_raises_if_the_configmap_is_missing_key(self, settings, core_api):
        core_api.read_namespaced_config_map.return_value.data = {}

        with pytest.raises(RuntimeError):
            settings.max_team_size()

    def test_set_override(self, settings, core_api):
        core_api.read_namespaced_config_map.return_value.data = {
            MutableDataKey.MAX_TEAM_SIZE_OVERRIDES: "{}"
        }

        settings.set_max_team_size_override("bob@example.com", 7)

        core_api.patch_namespaced_config_map.assert_called_once_with(
            name=_MUTABLE_DATA_CONFIGMAP_NAME,
            namespace=_NAMESPACE,
            body={
                "data": {MutableDataKey.MAX_TEAM_SIZE_OVERRIDES: json.dumps({"bob@example.com": 7})}
            },
        )

    def test_set_override_none_clears_existing_override(self, settings, core_api):
        core_api.read_namespaced_config_map.return_value.data = {
            MutableDataKey.MAX_TEAM_SIZE_OVERRIDES: json.dumps(
                {"bob@example.com": 7, "ted@example.com": 7}
            )
        }

        settings.set_max_team_size_override("bob@example.com", None)

        core_api.patch_namespaced_config_map.assert_called_once_with(
            name=_MUTABLE_DATA_CONFIGMAP_NAME,
            namespace=_NAMESPACE,
            body={
                "data": {MutableDataKey.MAX_TEAM_SIZE_OVERRIDES: json.dumps({"ted@example.com": 7})}
            },
        )


class TestSettingsCaching:
    def test_reads_are_cached_within_ttl(self, settings, core_api):
        core_api.read_namespaced_config_map.return_value.data = {MutableDataKey.MAX_TEAM_SIZE: "5"}

        settings.max_team_size()
        settings.max_team_size()

        assert core_api.read_namespaced_config_map.call_count == 1

    def test_writes_invalidate_the_cache(self, settings, core_api):
        core_api.read_namespaced_config_map.return_value.data = {MutableDataKey.MAX_TEAM_SIZE: "5"}
        settings.max_team_size()

        settings.set_max_team_size(7)
        core_api.read_namespaced_config_map.return_value.data = {MutableDataKey.MAX_TEAM_SIZE: "7"}

        assert settings.max_team_size() == 7
        assert core_api.read_namespaced_config_map.call_count == 2
