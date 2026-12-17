---
status: available
summary: "Make a person a lecturer or an admin, suspend them, or reset them to the default role."
---

# Give a person a role or suspend them

Change a person's role in Plethos: make them a lecturer or an admin, suspend them (`suspended`) or
reset them to the default role (student (default) = no entry).

## Prerequisites

- You have the role admin
- You know the email address the person signs in to Plethos with (their HM email address)

## Steps

1. In Plethos, open **admin** and then the **Settings** tab.
2. Under **User roles**, enter the email address and choose the role:

   | Role | Effect |
   |---|---|
   | **Lecturer** | more clusters, longer runtime, can be invited to clusters by students |
   | **Admin** | full access to the admin panel and all clusters |
   | **Suspended** | read-only; all of the person's clusters are put to sleep and locked |

3. Click **Set role**.
   - For **Lecturer** and **Admin** you are done.
   - For **Suspended** a dialog opens. Continue with step 4.
4. **If you suspect misuse:** Save the evidence *before* you confirm. Copy the commands from
   section 1 of the dialog ("Save logs and manifests") and run them with access to the host
   cluster.
5. Click **Suspend and sleep clusters**.

**Reset a role:** In the list, click the **reset icon** next to the person and confirm with
**Reset**. The person is then student (default) again.

## Result

The person is listed under **User roles** with the new role. The change applies immediately, on the
person's next page load, without signing in again.

For **Suspended** also: all of the person's clusters are `Sleeping` and marked as locked. Members of
these clusters can't wake them up either.

> **Warning:** Putting clusters to sleep deletes the running pods and with them their logs. Whatever
> you didn't save in step 4 is gone afterwards.

> **Unsuspend:** Resetting to student (default) lifts the suspension. The clusters stay asleep,
> though, until the person wakes them up themselves.

> **Your own role:** you can only lower it, and only while another admin is left. Plethos then
> reloads on your clusters view, since your new role can't open the admin panel.

## Without Plethos

The roles are in the ConfigMap `plethos-portal-mutable-data` under `userRoles` (email -> role),
together with the cluster limits:
```bash
kubectl get configmap plethos-portal-mutable-data -n <plethos-namespace> -o yaml
```

What each role may do is kept separately in the ConfigMap `plethos-portal-authz-rules`. Only Helm
writes it; changes belong in the Helm values (`portal.authz.permissionRules`); the default
rules are in `charts/plethos/files/permission-rules.json`.

## See also

- [Back up and restore the settings and roles](op-5)
- **Reference:** [Velero documentation](https://velero.io/docs/)
