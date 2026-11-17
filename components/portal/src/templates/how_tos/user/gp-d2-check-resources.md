---
status: partly
summary: "See how much CPU, memory and storage your cluster uses, and act when it runs low."
missing: "Usage and limits shown in Plethos are coming soon."
---

# Check whether your cluster has enough resources

This guide shows you how much CPU, memory and storage your cluster is using right now and what to do
when it runs low.

## Prerequisites

- A cluster with status **`Running`**

## Steps

1. In Plethos, open the **clusters** page. Read the three bars **CPU**, **Memory** and **Storage**
   for your cluster. *(to be clarified)*
2. If a bar is yellow ("almost full") or red ("full"), find out what is using the space: open
   **Insights** -> **Metrics** and sort by usage. *(to be clarified)*
3. Free up space: delete applications you no longer need, reduce the number of replicas, or delete
   old data in your volumes.

## Result

All three bars are green. New pods start again instead of staying `Pending`.

> **If you need more permanently:** Your cluster's limits are fixed. If your project needs more,
> write to the admins *(contact)*.

## Without Plethos

```bash
kubectl top pods --all-namespaces   # current usage per pod
kubectl get pvc --all-namespaces    # volumes in use
```

## See also

- **Reference:** [Resource Management for Pods and Containers](https://kubernetes.io/docs/concepts/configuration/manage-resources-containers/)
