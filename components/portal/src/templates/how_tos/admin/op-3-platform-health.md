---
status: partly
summary: "Get an overview of the state of Plethos and the host cluster: are the clusters running, are there alerts?"
missing: "The Monitoring entry in the admin panel is coming soon."
---

# Check whether the platform is healthy

This guide gives you an overview of the state of Plethos and the host cluster: are the users'
clusters running, and are there alerts?

## Prerequisites

- You have the role **admin**

## Steps

1. In Plethos, open **admin**. Read the three tiles at the top: **Owners**, **Clusters** and
   **Running**.
2. Open the **All clusters** tab. Look for clusters with status **`Error`**. Hover over the status
   to see the error message.
3. In the admin panel, click **Monitoring**. *(to be clarified with the monitoring thesis)*
4. Check the host cluster overview: nodes, CPU, memory, storage.
5. Check under **Alerting** whether alerts are active.

## Result

You know whether all nodes are running, whether resources are running low, whether alerts are active
and which users' clusters have an error.

## Without Plethos

```bash
kubectl get nodes
kubectl get vclusterclaims -n <plethos-namespace>
kubectl top nodes
```

## See also

- **Reference:** [Grafana documentation](https://grafana.com/docs/grafana/latest/)
