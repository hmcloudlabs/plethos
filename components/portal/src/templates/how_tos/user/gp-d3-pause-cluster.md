---
status: available
summary: "Put your cluster to sleep while you don't need it, and continue later with all your data."
---

# Pause your cluster and continue later

If you don't need your cluster for a while, e.g. between semesters, you can put it to sleep. It then
uses no resources, and your data is kept.

## Prerequisites

- A cluster with status **`Running`**
- Your applications run as a Deployment, StatefulSet or similar, not as a single pod (see the
  warning below)

## Steps

**Put it to sleep:**

1. In Plethos, open the **clusters** page and click **Sleep** in your cluster's row.
2. Confirm with **Sleep** in the dialog.
3. Wait until the status is **`Sleeping`**.

**Wake it up:**

4. Click **Wake** in your cluster's row.
5. Wait until the status is **`Running`** again. This takes about as long as creating it the first
   time.

## Result

After waking up, your applications run again and your data is still there. `kubectl get pods`
shows the pods of your deployments with status `Running`.

> **Warning:** Single pods that you created directly (e.g. with `kubectl run`) do **not** come back
> after waking up. Only pods managed by a Deployment, StatefulSet, DaemonSet or Job are restarted.

> **Good to know:** While the cluster is sleeping, your application isn't reachable at the Public URL
> either. A sleeping cluster still expires if you don't renew it
> ([Keep your cluster from expiring](gp-f1)).

## See also

- **Reference:** [Workload resources](https://kubernetes.io/docs/concepts/workloads/controllers/)
