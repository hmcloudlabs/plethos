import os
from dataclasses import dataclass


def _require_secret(name: str) -> str:
    """Checks required secret env var and fails on startup if it's unset or too short."""

    min_secret_length = 32

    value = os.getenv(name)
    if not value:
        raise RuntimeError(f"Environment variable {name} must be set.")
    if len(value) < min_secret_length:
        raise RuntimeError(
            f"Environment variable {name} must be at least {min_secret_length} characters long, "
            "e.g. generated with `openssl rand -hex 32`."
        )
    return value


@dataclass(frozen=True)
class Config:
    host: str = os.getenv("PORTAL_HOST", "0.0.0.0")
    port: int = int(os.getenv("PORTAL_PORT", "8000"))

    session_secret: str = _require_secret("PORTAL_SESSION_SECRET")
    csrf_token_secret: str = _require_secret("CSRF_TOKEN_SECRET")

    log_level: str = os.getenv("LOG_LEVEL", "INFO")
    log_dir: str = os.getenv("LOG_DIR", "")

    oidc_issuer: str = os.getenv("OIDC_ISSUER", "http://localhost:9090/realms/plethos-portal")
    oidc_client_id: str = os.getenv("OIDC_CLIENT_ID", "plethos-portal")
    oidc_client_secret: str = os.getenv("OIDC_CLIENT_SECRET", "")
    oidc_scopes: str = os.getenv("OIDC_SCOPES", "openid email profile")

    # Namespace the VClusterClaim CRDs live in. Must match the controller's
    # VCLUSTERCLAIMS_NAMESPACE (see components/controller/src/config.py).
    claims_namespace: str = os.getenv("VCLUSTERCLAIMS_NAMESPACE", "plethos-system")

    # Must match the controller's EXPOSED_APPS_BASE_DOMAIN
    exposed_apps_base_domain: str = os.getenv("EXPOSED_APPS_BASE_DOMAIN", "")

    cache_ttl_seconds: float = float(os.getenv("CACHE_TTL_SECONDS", "3.0"))

    support_email: str = os.getenv("SUPPORT_EMAIL", "")
    portal_url: str = os.getenv("PORTAL_URL", "http://localhost:8000")

    expiry_period_days: float = float(os.getenv("EXPIRY_PERIOD_DAYS", "90"))
    lecturer_expiry_period_days: float = float(os.getenv("LECTURER_EXPIRY_PERIOD_DAYS", "180"))
    grace_period_days: float = float(os.getenv("GRACE_PERIOD_DAYS", "60"))
    warning_lead_days: float = float(os.getenv("WARNING_LEAD_DAYS", "7"))

    # Only used when the portal creates its mutable data ConfigMap
    initial_admin_emails: tuple[str, ...] = tuple(
        e.strip().lower() for e in os.getenv("INITIAL_ADMIN_EMAILS", "").split(",") if e.strip()
    )
    initial_max_vclusters_per_user: int = int(os.getenv("INITIAL_MAX_VCLUSTERS_PER_USER", "5"))
    # Empty gives lecturers the per-user limit
    initial_max_vclusters_lecturer: str = os.getenv("INITIAL_MAX_VCLUSTERS_LECTURER", "10")
    initial_max_team_size: int = int(os.getenv("INITIAL_MAX_TEAM_SIZE", "5"))

    token_max_age_seconds: int = int(os.getenv("TOKEN_MAX_AGE_SECONDS", str(7 * 24 * 60 * 60)))

    smtp_host: str = os.getenv("SMTP_HOST", "localhost")
    smtp_port: int = int(os.getenv("SMTP_PORT", "1025"))
    smtp_username: str = os.getenv("SMTP_USERNAME", "")
    smtp_password: str = os.getenv("SMTP_PASSWORD", "")
    smtp_from_address: str = os.getenv("SMTP_FROM_ADDRESS", "plethos@example.com")

    # vCluster versions the controller accepts (the portal always provisions the newest of these)
    supported_vcluster_versions: tuple[str, ...] = tuple(
        v.strip()
        for v in os.getenv("SUPPORTED_VCLUSTER_VERSIONS", "0.35.0").split(",")
        if v.strip()
    )

    @property
    def latest_vcluster_version(self) -> str:
        """Newest supported version (semver-ordered), used for every new cluster."""
        return max(
            self.supported_vcluster_versions,
            key=lambda v: tuple(int(part) for part in v.split(".")),
        )


config = Config()
