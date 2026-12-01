# Plethos Changelog

All notable changes to the `plethos` Helm chart, controller and portal are documented here. Each entry corresponds to a `plethos-vX.Y.Z` release.

## [Unreleased]

### Added
- Roles (`suspended`, `default`, `lecturer`, `admin`) stored in the `plethos-portal-authz-roles`
  ConfigMap and managed in the admin UI; permission rules in `plethos-portal-authz-rules`.
- How-tos at `/how-tos`.

### Changed
- `adminEmails` in `plethos-portal-settings` is replaced by roles. On the upgrade, the emails in
  `adminEmails` become admins in `plethos-portal-authz-roles`.

## [0.1.0] - 10.10.2026

First release of the Plethos Helm Chart! Please refer to the [Chart documentation](https://codeberg.org/hmcloudlabs/plethos/src/branch/main/charts/plethos/README.md) for deployment instructions.

