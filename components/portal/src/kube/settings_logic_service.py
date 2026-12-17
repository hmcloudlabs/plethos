import json
import logging
from kubernetes import client

from config import config
from kube.authz_service import AuthzService
from kube.mutable_data_service import MutableDataKey, MutableDataService
from roles import is_teaching_role

logger = logging.getLogger(__name__)


class SettingsLogicService:
    """
    Reads/writes the portal's admin-editable quotas and handles the logic layer for different settings. The roles are in `AuthzService`, which is only
    asked whether someone gets the lecturer limits.
    """

    def __init__(
        self,
        core_api: client.CoreV1Api | None = None,
        namespace: str | None = None,
        authz_service: AuthzService | None = None,
    ) -> None:
        self._data = MutableDataService(core_api, namespace)
        self._authz = authz_service or AuthzService(core_api, namespace)

    def _require(self, key: MutableDataKey) -> str:
        value = self._data.read().get(key)
        if value is None:
            raise RuntimeError(f"Mutable data is missing required key {key!r}")
        return value

    def _get_overrides(self, key: MutableDataKey) -> dict[str, int]:
        raw = self._data.read().get(key)
        return json.loads(raw) if raw else {}

    def _set_override(self, key: MutableDataKey, email: str, value: int | None) -> None:
        """Upserts the override for `email` or clears it if `value` is None."""

        overrides = self._get_overrides(key)
        email = email.strip().lower()
        if value is None:
            overrides.pop(email, None)
        else:
            overrides[email] = value

        self._data.patch({key: json.dumps(overrides)})

    def max_clusters_per_user(self, email: str | None = None) -> int:
        """The cluster limit of `email`: an override, else the lecturer limit, else the default."""

        if email is not None:
            email = email.strip().lower()
            override = self._get_overrides(MutableDataKey.MAX_VCLUSTERS_PER_USER_OVERRIDES).get(
                email
            )
            if override is not None:
                return override

            if is_teaching_role(self._authz.get_role(email)):
                return self.max_clusters_lecturer()

        return int(self._require(MutableDataKey.MAX_VCLUSTERS_PER_USER))

    def set_max_clusters_per_user(self, max_clusters: int) -> None:
        self._data.patch({MutableDataKey.MAX_VCLUSTERS_PER_USER: str(max_clusters)})
        logger.info(f"Admin set max clusters per user to {max_clusters}")

    def max_clusters_lecturer(self) -> int:
        """Cluster limit of lecturers and admins."""

        raw = self._data.read().get(MutableDataKey.MAX_VCLUSTERS_LECTURER)
        return int(raw) if raw else self.max_clusters_per_user()

    def set_max_clusters_lecturer(self, max_clusters: int) -> None:
        self._data.patch({MutableDataKey.MAX_VCLUSTERS_LECTURER: str(max_clusters)})
        logger.info(f"Admin set max clusters per lecturer to {max_clusters}")

    def expiry_period_days(self, email: str) -> float:
        """Days a cluster of `email` stays valid after its last renewal."""

        if is_teaching_role(self._authz.get_role(email)):
            return config.lecturer_expiry_period_days

        return config.expiry_period_days

    def max_clusters_overrides(self) -> dict[str, int]:
        return self._get_overrides(MutableDataKey.MAX_VCLUSTERS_PER_USER_OVERRIDES)

    def set_max_clusters_override(self, email: str, max_clusters: int | None) -> None:
        self._set_override(MutableDataKey.MAX_VCLUSTERS_PER_USER_OVERRIDES, email, max_clusters)
        if max_clusters is None:
            logger.info(f"Admin cleared max-clusters override for {email}")
        else:
            logger.info(f"Admin set max-clusters override for {email} to {max_clusters}")

    def max_team_size(self, email: str | None = None) -> int:
        if email is not None:
            override = self._get_overrides(MutableDataKey.MAX_TEAM_SIZE_OVERRIDES).get(
                email.strip().lower()
            )
            if override is not None:
                return override

        return int(self._require(MutableDataKey.MAX_TEAM_SIZE))

    def set_max_team_size(self, max_team_size: int) -> None:
        self._data.patch({MutableDataKey.MAX_TEAM_SIZE: str(max_team_size)})
        logger.info(f"Admin set max team size to {max_team_size}")

    def max_team_size_overrides(self) -> dict[str, int]:
        return self._get_overrides(MutableDataKey.MAX_TEAM_SIZE_OVERRIDES)

    def set_max_team_size_override(self, email: str, max_team_size: int | None) -> None:
        self._set_override(MutableDataKey.MAX_TEAM_SIZE_OVERRIDES, email, max_team_size)
        if max_team_size is None:
            logger.info(f"Admin cleared max-team-size override for {email}")
        else:
            logger.info(f"Admin set max-team-size override for {email} to {max_team_size}")


def get_settings_logic_service() -> SettingsLogicService:
    return SettingsLogicService()
