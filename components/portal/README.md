# Plethos Portal

A FastAPI + HTMX web app that lets users provision, sleep/wake, share and delete their own
[_vCluster_](https://www.vcluster.com/) instances by creating `VClusterClaim` custom
resources. The actual provisioning is done by the [controller](../controller/README.md).

## Prerequisites

- A Kubernetes cluster with the `VClusterClaim` CRD installed and the
  [controller](../controller/README.md) running (see its README)
- An OIDC-compliant identity provider (a local Keycloak is provided for development, see [Logging in](#logging-in))
- `kubectl`
- [`uv`](https://docs.astral.sh/uv/)

## Setup

Create the namespace (skip if the controller already created it):

```bash
kubectl create namespace plethos-system
```

Seed the `ConfigMap`s the portal requires to start: the permission rules from the chart's default
file, and the user roles from `dev-setup/user-roles.json`, which gives one user of the dev realm each
non-default role (`testuser@example.com` needs no entry, since unlisted users have the student
(`default`) role). The portal fills in the quotas when it starts. Run it from `components/portal`:

```bash
kubectl create configmap plethos-portal-authz-rules -n plethos-system \
  --from-file=permissionRules=../../charts/plethos/files/permission-rules.json
kubectl create configmap plethos-portal-mutable-data -n plethos-system \
  --from-file=userRoles=dev-setup/user-roles.json
```

(For a full cluster deployment rather than local development, see [charts/plethos/README.md](../../charts/plethos/README.md).)

## Running the portal

**Note:** Run everything from the root directory of this project.

```bash
uv run uvicorn main:app --reload --app-dir components/portal/src
```

Runs at `http://localhost:8000` by default.

## Logging in

Auth is a standard OIDC authorization-code flow (via `authlib`), IdP-agnostic, so anything that
serves a `.well-known/openid-configuration` document works (Keycloak, Auth0, Entra ID, Dex, ...).

For local development, a pre-configured Keycloak realm is included:

```bash
docker compose -f components/portal/dev-setup/docker-compose.yml up
```

Keycloak runs at `http://localhost:9090`, matching the default `OIDC_ISSUER`. Seeded users
(password matches the username, e.g. `admin`/`admin`):

| User | Email | Role |
|---|---|---|
| `admin` | `admin@example.com` | Admin |
| `testuser` | `testuser@example.com` | Student (default) |
| `testuser2` | `testuser2@example.com` | Lecturer |
| `testuser3` | `testuser3@example.com` | Suspended |

A user's OIDC `sub` claim becomes `spec.ownerSubject` on every `VClusterClaim` they create - it's
the stable identifier a claim is scoped to, not the email (which can change).

Roles aren't OIDC roles - they're stored in the `userRoles` entry of the `plethos-portal-mutable-data`
ConfigMap (see [Roles](#roles)).

## Features

- Create, sleep/wake and delete your own vClusters (always provisioned at the newest version the
  controller supports, see `SUPPORTED_VCLUSTER_VERSIONS`)
- Download a cluster's kubeconfig, view control-plane logs, export PVC/workload data as a tar
- Share a cluster with other users by email, subject to the team-size quota; shared members can
  sleep/wake, only the owner can delete (needs `SMTP_HOST` reachable for invite emails to send,
  see [Configuration](#configuration) - defaults to the local dev mailpit)
- Admins additionally get: every cluster across all users, with sleep/wake/delete/log access
  regardless of owner; an owners overview with bulk-delete; and the settings below

## Roles

What each role may do is defined by the permission rules in the `plethos-portal-authz-rules`
ConfigMap, managed through the Helm values (`portal.authz.permissionRules`). The default rules,
one per action, are in `charts/plethos/files/permission-rules.json`.

Every user has exactly one role, resolved live on each request from the `userRoles` entry of the
`plethos-portal-mutable-data` ConfigMap (lowercased email -> role) - not baked into the session, so a
role change takes effect on the user's very next request, no re-login needed. A user with no entry
defaults to student (`default`). `admin` manages every other user's role from the admin dashboard
(`/admin/settings`); the first admins come from `INITIAL_ADMIN_EMAILS` when the portal creates the
ConfigMap.

| Role | Scope |
|---|---|
| `suspended` | Read-only: can see clusters and shared clusters but can't create, act on (sleep/wake/delete/renew), download kubeconfig/data for, or manage members of any of them. Assigned explicitly by an admin - never the default. On sign-in the user lands on a home page that explains the read-only access and tells them to email the platform admins (`SUPPORT_EMAIL`). The clusters page carries the same notice, and the actions the role can't use are hidden. Their clusters are frozen (`Sleep`) for everyone: shared members can't act on them either and see them as "Locked". Setting the role in the admin panel puts all of the user's clusters to sleep. |
| student (`default`) | Owns/manages their own vClusters. Default for anyone with no assigned role. |
| `lecturer` | Same as student (`default`), plus a higher cluster limit (`maxVclustersLecturer`) and a longer expiry period (`LECTURER_EXPIRY_PERIOD_DAYS`). Deliberately has no access to the admin dashboard (`/admin`), so it can't see other users, their e-mail addresses, clusters, logs or roles. A lecturer sees a student's cluster only when the student shares it via the cluster's members (consent-based, revocable by the owner). To make that easy, the invite dialog offers every user with the `lecturer` role in a picker, so anyone who can invite sees the lecturers' e-mail addresses. The "shared with you" table is grouped by owner for lecturers, with an "All / Needs attention" filter (Error phase or flagged by the expiry job) and a matching hint on the home page. |
| `admin` | Full admin: every cluster across every user (sleep/wake/delete/logs), the owners overview, and the settings below, including managing other users' roles. The only role with global visibility. |

Everything under `/admin` requires `admin`; other roles get a 403 and don't see the admin link.

## Admin settings

Quotas and roles live in the `plethos-portal-mutable-data` ConfigMap and are edited through the admin
dashboard (`/admin`). Helm doesn't manage it: the portal creates it on first use from the `INITIAL_*`
variables and fills in keys missing from it, but never overwrites existing values. Admins can
download it from the Settings tab and restore it with `kubectl apply -f`. What each role may do is in
`plethos-portal-authz-rules` (`permissionRules`), which only Helm writes (see
`charts/plethos/values.yaml`, `portal.authz`):

| Setting | Global key | Per-user override key |
|---|---|---|
| Max vClusters per user | `maxVclustersPerUser` | `maxVclustersPerUserOverrides` (email -> int) |
| Max vClusters per lecturer (also applies to `admin`) | `maxVclustersLecturer` (optional, falls back to the global limit when unset or empty) | - (a per-user override above still wins) |
| Max team size (shared members) | `maxTeamSize` | `maxTeamSizeOverrides` (email -> int) |
| User roles | `userRoles` (email -> role) | - |

## Cluster expiry

`src/cluster_expiry_job.py` is a standalone script, run on a schedule by the CronJob in
[`charts/plethos/templates/notifier/cronjob.yaml`](../../charts/plethos/templates/notifier/cronjob.yaml).
It reuses the portal's own image and `ServiceAccount`, so there's nothing extra to deploy.

Every VClusterClaim carries a `renewed-at` annotation, updated each time its owner clicks a
keep-alive link. If it's never been set, the claim's creation time is used instead. Measured
from there:

1. `WARNING_LEAD_DAYS` before the claim reaches its `EXPIRY_PERIOD_DAYS` expiry date, the job emails the owner a warning that it will be put to sleep, along with a keep-alive link.
2. On the expiry date itself, it puts the cluster to sleep and emails the owner that it did, in case the first warning was missed.
3. `WARNING_LEAD_DAYS` before the end of the `GRACE_PERIOD_DAYS` that follows, it emails a further warning that the cluster will be deleted.
4. At the end of the grace period, it deletes the VClusterClaim and therefore the cluster.

`EXPIRY_PERIOD_DAYS` is the period for `suspended` and student (`default`) owners. For `lecturer` and `admin`
owners it's `LECTURER_EXPIRY_PERIOD_DAYS` instead. The job resolves
the owner's role on every run, so a demoted lecturer's clusters fall back to the regular period,
but they still go through both warning stages first and are never deleted unwarned.

Clicking the keep-alive link in any of these emails is the *only* thing that renews a claim -
other portal actions (waking, editing members, etc.) don't. A VClusterClaim is never deleted
without a warning naming that exact deadline having been sent first.

## Logging

Console logging (level via `LOG_LEVEL`, default `INFO`) is always on. Set `LOG_DIR` to also write
rotating log files there. Note: in-cluster, `LOG_DIR` needs a `PersistentVolumeClaim` mounted at
that path to survive pod restarts.

## Configuration

| Environment Variable | Default | Description |
|---|---|---|
| `PORTAL_HOST` | `0.0.0.0` | uvicorn bind host |
| `PORTAL_PORT` | `8000` | uvicorn bind port |
| `PORTAL_SESSION_SECRET` | _(required)_ | Signs the session cookie and emailed links. Must be at least 32 characters, e.g. `openssl rand -hex 32` |
| `CSRF_TOKEN_SECRET` | _(required)_ | Signs CSRF tokens. Must be at least 32 characters, e.g. `openssl rand -hex 32` |
| `TOKEN_MAX_AGE_SECONDS` | `604800` (7 days) | How long signed links (member invites, keep-alive) stay valid |
| `LOG_LEVEL` | `INFO` | Root log level (see [Logging](#logging)) |
| `LOG_DIR` | _(unset)_ | Directory to also write rotating log files to. Left unset, logging is console-only |
| `OIDC_ISSUER` | `http://localhost:9090/realms/plethos-portal` | OIDC issuer base URL |
| `OIDC_CLIENT_ID` | `plethos-portal` | OAuth2 client id |
| `OIDC_CLIENT_SECRET` | _(unset)_ | OAuth2 client secret |
| `OIDC_SCOPES` | `openid email profile` | Requested OIDC scopes |
| `VCLUSTERCLAIMS_NAMESPACE` | `plethos-system` | Namespace holding `VClusterClaim` resources, must match the controller's `VCLUSTERCLAIMS_NAMESPACE` |
| `EXPOSED_APPS_BASE_DOMAIN` | _(unset)_ | Only used to display each cluster's public app host, `<vcluster>.<EXPOSED_APPS_BASE_DOMAIN>` (must match the controller's value) |
| `CACHE_TTL_SECONDS` | `3.0` | TTL for the in-process caches (claim lists, settings) |
| `SUPPORT_EMAIL` | _(unset)_ | Contact address shown in the footer and on the read-only home page (the `mailto:` link telling a `suspended` user whom to email). Left blank, no contact link is shown |
| `SUPPORTED_VCLUSTER_VERSIONS` | `0.35.0` | Must match the controller's value, the portal always provisions the highest version |
| `SMTP_HOST` | `localhost` | SMTP server for sending member-invite and keep-alive emails (mailpit default) |
| `SMTP_PORT` | `1025` | SMTP server port (mailpit default) |
| `SMTP_USERNAME` | _(unset)_ | SMTP auth username, if unset no authentication is done |
| `SMTP_PASSWORD` | _(unset)_ | SMTP auth password |
| `SMTP_FROM_ADDRESS` | `plethos@example.com` | `From` address on invite/keep-alive emails |
| `PORTAL_URL` | `http://localhost:8000` | Absolute base URL for links in emails sent outside a request (the cluster expiry job's keep-alive links) |
| `EXPIRY_PERIOD_DAYS` | `90` | Days a claim stays valid since it was last renewed before it expires and is put to sleep (see [Cluster expiry](#cluster-expiry)) |
| `LECTURER_EXPIRY_PERIOD_DAYS` | `180` | Same as `EXPIRY_PERIOD_DAYS`, but for claims owned by a `lecturer` or `admin` |
| `GRACE_PERIOD_DAYS` | `60` | Days a claim may stay asleep, unrenewed, before it's deleted |
| `WARNING_LEAD_DAYS` | `7` | Warning emails go out this many days before a cluster is put to sleep and again before it's deleted |
| `INITIAL_ADMIN_EMAILS` | _(unset)_ | Comma-separated emails that get the `admin` role when the portal creates `plethos-portal-mutable-data` |
| `INITIAL_MAX_VCLUSTERS_PER_USER` | `5` | Initial `maxVclustersPerUser`, used only while the key is missing from `plethos-portal-mutable-data` |
| `INITIAL_MAX_VCLUSTERS_LECTURER` | `10` | Initial `maxVclustersLecturer`, same rule; empty gives lecturers the per-user limit |
| `INITIAL_MAX_TEAM_SIZE` | `5` | Initial `maxTeamSize`, same rule |

The four expiry variables above must be identical for the portal and the expiry job. The Helm chart
sets both from the `expiry.*` values (`periodDays`, `lecturerPeriodDays`, `gracePeriodDays`,
`warningLeadDays`) in [`values.yaml`](../../charts/plethos/values.yaml).

## Testing

```bash
cd components/portal
uv run pytest
```

Unlike the controller's suite, this one is fully mocked and needs no cluster.