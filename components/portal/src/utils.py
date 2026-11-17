import re
from typing import Literal
from starlette.requests import Request

from config import config


def is_valid_email(email: str) -> bool:
    email_re = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

    return email_re.match(email) is not None


FlashLevel = Literal["error", "warning", "success"]

# The download buttons are disabled while a cluster isn't ready, so these only show up when the page
# was out of date
KUBECONFIG_NOT_READY_MESSAGE = (
    "The kubeconfig isn't available yet: the cluster is still being set up. "
    "Try again later."
)
NO_VOLUME_DATA_MESSAGE = (
    "There's no data to download: none of the cluster's running workloads has a "
    "PersistentVolumeClaim mounted. Only data on persistent volumes is exported."
)


def set_flash(request: Request, message: str, level: FlashLevel = "error") -> None:
    """Queues a one-time flash message, shown as a toast (see `base.html`) on the next page
    that reads it via `pop_flash`. Any router can call this ahead of a redirect."""

    request.session["flash_message"] = message
    request.session["flash_level"] = level


def pop_flash(request: Request) -> tuple[str, FlashLevel] | None:
    """Pops the queued flash message (if any), so it's shown at most once."""

    message = request.session.pop("flash_message", None)
    if message is None:
        return None

    level: FlashLevel = request.session.pop("flash_level", "error")
    return message, level


def app_host(vcluster_name: str) -> str | None:
    """A cluster's public app host, or `None` if app exposure isn't configured."""

    if not config.exposed_apps_base_domain:
        return None

    return f"{vcluster_name}.{config.exposed_apps_base_domain}"


# vClusters taken over from the old kube07 portal run vCluster 0.11.1, Plethos starts at 0.35.0.
# Their namespaces lack the `managed` label, so they have no app Ingress and no public URL. The
# portal can't read namespaces, so it tells them apart by version.
FIRST_PLETHOS_VCLUSTER_MINOR = 20


def is_taken_over_cluster(vcluster_version: str) -> bool:
    """Whether a cluster with this vCluster version was taken over from the old portal."""

    match = re.match(r"^v?0\.(\d+)\.", vcluster_version)
    return match is not None and int(match.group(1)) < FIRST_PLETHOS_VCLUSTER_MINOR
