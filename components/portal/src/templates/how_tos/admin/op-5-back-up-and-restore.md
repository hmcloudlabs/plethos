---
status: available
summary: "Download the roles and cluster limits as a file and load them back into Plethos."
---

# Back up and restore the settings and roles

Plethos keeps everything admins change in the admin panel in the ConfigMap
`plethos-portal-mutable-data`: the cluster limits, the team size, their overrides and every user role.
Helm doesn't manage it, so upgrades and `helm uninstall` leave it alone. Back it up before you
delete the namespace Plethos runs in, reinstall Plethos or move it to another cluster.

## Prerequisites

- You have the role admin
- To restore: `kubectl` access to the namespace Plethos runs in

## Steps

**Back up**

1. In Plethos, open **admin** and then the **Settings** tab.
2. Under **Backup**, click **Download settings and roles**. Your browser saves
   `plethos-portal-mutable-data.yaml`.
3. Keep the file in a safe place. It contains the email address of everyone with a role.

**Restore**

1. Load the file into the namespace Plethos runs in:
   ```bash
   kubectl apply -n <plethos-namespace> -f plethos-portal-mutable-data.yaml
   ```
   The first time, `kubectl` warns that the annotation
   `kubectl.kubernetes.io/last-applied-configuration` is missing and adds it. You can ignore that.
2. Reload the admin panel after a few seconds.

## Result

The **Settings** tab shows the limits and roles from the file. A restored role applies on the
person's next page load.

> **New install:** On its first start Plethos creates the ConfigMap from the `initial*` values in
> the Helm values (`initialAdminEmails`, `initialMaxVclustersPerUser`, ...). Restore your backup
> right after the install to replace them.

> **Changing the initial values later** has no effect on a running Plethos. Only a key that is
> missing from the ConfigMap gets its initial value.

## Without Plethos

Back up with `kubectl`:
```bash
kubectl get configmap plethos-portal-mutable-data -n <plethos-namespace> -o yaml > plethos-portal-mutable-data.yaml
```

## See also

- [Give a person a role or suspend them](op-1)
