# Contributing to Plethos

Thanks for your interest in contributing. Contributions of any
size are welcome (bug reports, docs fixes, small patches or larger features).

## Code of Conduct

This project follows the [Contributor Covenant](CODE_OF_CONDUCT.md). By participating, you're
expected to uphold it.

## Project layout

This is a `uv` workspace with two apps and a shared library:

```
.
├── adr/                # architecture decision records
├── charts/plethos/       # Helm chart to deploy Plethos
├── components/
│   ├── controller/     # KOPF k8s controller
│   ├── portal/         # FastAPI + HTMX app
│   └── shared/         # shared package
└── k8s/                # standalone k8s reference material (e.g. Velero backup setup)
```

## Versioning and releases

Each release publishes the portal image, the controller image and the `plethos` Helm chart under one shared version, following [Semantic Versioning](https://semver.org/). Releases are tagged `plethos-vX.Y.Z` and documented in the root `CHANGELOG.md`.

The version lives only in `charts/plethos/Chart.yaml`, as both `version` and `appVersion`. The portal's and controller's `pyproject.toml` deliberately don't carry one. To create a release:

1. Bump `version` and `appVersion` in `charts/plethos/Chart.yaml`.
2. Move the `[Unreleased]` entries of `CHANGELOG.md` into a section for the new version.
3. Trigger a manual run of the CI pipeline. It fails before building anything if `version` and `appVersion` don't match or `CHANGELOG.md` has no section for the version.

## Set up for local development

Prerequisites: `uv`, `kubectl`, Docker and a Kubernetes distribution, for example `k3s`, `kind` or `minikube` (the tests use `k3s` and `k3d` so you can use one of them here as well)

Install dependencies:

```bash
uv sync --all-packages
```

To run the portal and controller together locally:

1. Create a local cluster and the namespace both components use:
   ```bash
   kind create cluster
   kubectl create namespace plethos-system  # you can choose a different name
   ```
2. Apply the `VClusterClaim` CRD:
   ```bash
   kubectl apply -f charts/plethos/crds/vclusterclaim.yaml
   ```
3. Apply the `plethos-vcluster-installer` ClusterRole:
   ```bash
   kubectl apply -f charts/plethos/templates/controller/vcluster-installer-rbac.yaml
   ```
   The controller creates one `helm-installer` ServiceAccount per vCluster namespace and
   binds it to this ClusterRole. This ServiceAccount is used to install the `vCluster` chart 
   into the corresponding namespace.
4. Seed the portal's `ConfigMap`s: user roles, permission rules (from the chart's default file) and
   quotas:
   ```bash
   kubectl create configmap plethos-portal-authz-roles -n plethos-system \
     --from-literal=userRoles='{"admin@example.com":"admin","testuser2@example.com":"lecturer","testuser3@example.com":"suspended"}'
   kubectl create configmap plethos-portal-authz-rules -n plethos-system \
     --from-file=permissionRules=charts/plethos/files/permission-rules.json
   kubectl create configmap plethos-portal-settings -n plethos-system \
     --from-literal=maxVclustersPerUser="5" \
     --from-literal=maxVclustersLecturer="10" \
     --from-literal=maxTeamSize="5"
   ```
5. Start Keycloak as a local IdP that the portal authenticates against (includes Mailpit):
   ```bash
   docker compose -f components/portal/dev-setup/docker-compose.yml up
   ```
   Keycloak runs at `http://localhost:9090` and Mailpit at `http://localhost:8025`. It comes preloaded with four dummy users
   covering one per role (password matches the username):

   | Email | Role | Password |
   |---|---|---|
   | `admin@example.com` | Admin | admin |
   | `testuser@example.com` | Student (default) | test |
   | `testuser2@example.com` | Lecturer | test |
   | `testuser3@example.com` | Suspended | test |

   Keycloak only imports `dev-setup/realm.json` while bootstrapping a realm that doesn't exist yet
   - its Postgres data persists in a Docker volume across restarts, so editing `realm.json` has no
   effect on an already-running stack. After such an edit, reset the volume to force a fresh
   import:
   ```bash
   docker compose -f components/portal/dev-setup/docker-compose.yml down -v
   docker compose -f components/portal/dev-setup/docker-compose.yml up
   ```
6. In separate terminals, run the controller and the portal (both from the project root):
   ```bash
   rm -rf .venv && uv sync
   
   uv run kopf run components/controller/src/main.py --namespace plethos-system --verbose
   ```
   ```bash
   uv run --env-file components/portal/dev-setup/dev.env uvicorn main:app --reload --app-dir components/portal/src
   ```
7. Open `http://localhost:8000` and log in with one of the seeded users above.

For component-specific details (configuration options, admin settings, the `VClusterClaim` spec,
etc.), see [components/portal/README.md](components/portal/README.md) and
[components/controller/README.md](components/controller/README.md).

## Type prefixes

Branch names, commit messages and PR titles all use the same set of type prefixes, following
[Conventional Commits](https://www.conventionalcommits.org/):

| Prefix | Use for |
|---|---|
| `feat:` | A new feature |
| `fix:` | A bug fix |
| `refactor:` | A code change that neither fixes a bug nor adds a feature |
| `test:` | Adding or updating tests |
| `doc:` | Documentation only |
| `chore:` | Everything else (tooling, deps, CI, config) |

## Making changes

This project follows trunk-based development: `main` is the trunk and all work happens on short-lived branches created off it and merged back via PR.

1. Create a branch off `main`, named `<prefix>/<short-description>` using a prefix from the
   [table above](#type-prefixes) (e.g. `feat/vcluster-export`, `fix/name-hash-collision`).
2. Keep changes focused, prefer several small, reviewable PRs over one large one where possible.
3. Add or update tests for behavior you change.
4. Update relevant docs (component `README.md`, Helm chart `README.md`) if your change affects them.

## Lint and format

This project uses `ruff` for linting and formatting and `pyright` as a type checker:

```bash
uv run ruff check .          # lint
uv run ruff check --fix .    # lint + autofix
uv run ruff format .         # format
uv run pyright               # type check
```
Please run these before opening a PR.

## Tests

Each component has its tests in `components/<component>/tests/`. Run them from inside the component:

```bash
cd components/portal     && uv run pytest
cd components/shared     && uv run pytest
cd components/controller && uv run pytest
cd components/controller && uv run pytest e2e
```

The controller has two test suites for which you need to install [k3s](https://k3s.io/) and [k3d](https://k3d.io):

- **Integration tests** (`tests/`): runs against only the Kubernetes API of `k3s`, so no Pods run
  and the vCluster install is faked. These run by default with `uv run pytest` and are used in CI.
- **End-to-end tests** (`e2e/`): runs against a full `k3s` cluster inside Docker via `k3d` and installs real vClusters. These don't run in CI, instead run them locally with `cd components/controller && uv run pytest e2e` when submitting a PR.

## Commit messages

Prefix commits with a type from the [table above](#type-prefixes). Use short, imperative commit
messages that describe *why* a change was made, not just what changed (e.g.
`fix: prevent vcluster name collisions on shortened hash` rather than `update code`).

## Opening a Pull Request

- Prefix the PR title with a type from the [table above](#type-prefixes), matching the branch
  name (e.g. `feat: add vCluster PVC export`).
- Describe what the change does and why.
- Link to a relevant issue if there is any.
- Describe how to test the changes.
- Make sure the CI pipeline passes.
- Wait for a maintainer to review your changes.

## Reporting bugs and proposing features

Please open an issue describing:

- For bugs: What you expected to happen vs. what actually happened, including steps to reproduce.
- For feature proposals: The motivation and rough shape and scope of the change.

## Security issues

See [SECURITY.md](SECURITY.md) for how to report a vulnerability.

## License

By contributing, you agree that your contributions will be licensed under the project's
[AGPL-3.0](LICENSE) license.