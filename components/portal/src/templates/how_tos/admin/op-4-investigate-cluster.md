---
status: available
summary: "Find the cause when a cluster is in status `Error`, doesn't start or a person asks for help."
---

# Investigate a user's cluster when something is wrong

This guide helps you find the cause when a cluster is in status `Error`, doesn't start or a person
asks for help.

## Prerequisites

- You have the role **admin**
- `kubectl` is installed on your computer
- You know which cluster it is about (name or owner)

## Steps

1. In Plethos, open **admin** and the **All clusters** tab. Find the cluster.
2. Hover over the status. The controller's message appears as a tooltip.
3. Click the **terminal icon** (*Logs*). You see the logs of the vCluster's control plane. Look for
   errors during startup.
4. If the problem is with the applications in the cluster rather than the cluster itself: click the
   **download icon** (*Download kubeconfig*) and connect:
   ```bash
   export KUBECONFIG=~/Downloads/<cluster>-kubeconfig.yaml
   kubectl get pods --all-namespaces
   kubectl get events --all-namespaces --sort-by=.lastTimestamp
   ```
5. Fix the cause or pass it on to the person.

## Result

You know whether the problem is with the platform (control plane, step 3) or with what the person
runs in the cluster (step 4), and you can fix it or tell the person what to do.

> **Warning:** With the Kubeconfig you have full access to the person's cluster. Only change
> something if the person has agreed or the cluster endangers the platform.

## Without Plethos

With access to the host cluster, every vCluster lives in the namespace `vcluster-<claim>`:
```bash
kubectl get pods -n vcluster-<claim>
kubectl logs -n vcluster-<claim> <pod> --previous
```

## See also

- **Reference:** [vCluster documentation](https://www.vcluster.com/docs)
- **Reference:** [Debug Pods](https://kubernetes.io/docs/tasks/debug/debug-application/debug-pods/)
