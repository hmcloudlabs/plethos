# Plethos Changelog

All notable changes to the `plethos` Helm chart, controller and portal are documented here. Each entry corresponds to a `plethos-vX.Y.Z` release.

## [0.2.1] - 18.12.2026

### Fixed
- The portal image was missing the explanations and how-tos, so `/explanations` failed and `/how-tos` was
  empty.

## [0.2.0] - 17.12.2026

### Added
- Roles (`suspended`, `default`, `lecturer`, `admin`) managed in the admin UI; permission rules in
  `plethos-portal-authz-rules`.
- How-tos at `/how-tos`.
- Download of the settings and roles in the admin panel's Settings tab, restored with `kubectl apply`.

### Changed
- Everything admins change in the portal (roles, limits, overrides) is stored in the
  `plethos-portal-mutable-data` ConfigMap, which the portal creates and Helm doesn't manage. The chart
  no longer renders `plethos-portal-settings` or `plethos-portal-authz-roles` and no longer uses
  `lookup`.
- `portal.settings.*` and `portal.authz.userRoles` are replaced by `initialAdminEmails`,
  `initialMaxVclustersPerUser`, `initialMaxVclustersLecturer` and `initialMaxTeamSize`, only used
  while a key is missing from `plethos-portal-mutable-data`.
- `adminEmails` is replaced by roles; the first admins come from `initialAdminEmails`.

### Upgrading
- On the first start the data of `plethos-portal-settings` and
  `plethos-portal-authz-roles` should be merged into `plethos-portal-mutable-data`; the emails in `adminEmails` become admins. Helm would delete both ConfigMaps during the upgrade, so
  annotate the ones that exist first:
  `kubectl annotate configmap <name> -n <namespace> helm.sh/resource-policy=keep`. Delete them once
  `plethos-portal-mutable-data` has the data.

## [0.1.0] - 10.10.2026

First release of the Plethos Helm Chart! Please refer to the [Chart documentation](https://codeberg.org/hmcloudlabs/plethos/src/branch/main/charts/plethos/README.md) for deployment instructions.

