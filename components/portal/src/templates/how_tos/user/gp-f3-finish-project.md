---
status: available
summary: "At the end of a project, save your data and delete the cluster."
---

# Finish your project: save your data and delete the cluster

When your project or the course is over, you save your data and free up the resources.

## Prerequisites

- You are the owner of the cluster
- The cluster's status is **`Running`**. Otherwise, wake it up first.
- You have saved your code and configuration (YAML files, Helm values) yourself. The data export
  only saves data from volumes, not your Kubernetes resources.

## Steps

1. In Plethos, open the **clusters** page. In your cluster's row, click **⋯** (*More actions*) and
   then **Download data**. The file `<your-cluster>-data.tar` with the data of all volumes is
   downloaded. This only works while the cluster is running; if it is sleeping, wake it up with
   **Wake** first.
2. Open the archive and check that your data is in it.
3. In your cluster's row, click **⋯** and then **Delete cluster**. The dialog offers the data export
   once more with **Export data first**.
4. Confirm with **Delete** in the dialog.

## Result

The cluster shows **`Deleting`** briefly and then disappears from the list. Your data is on your
computer as an archive.

> **Warning:** Deleting can't be undone. Your team members lose access as well.

> **If Data can't be clicked:** The button only works while the cluster is `Running`.

## Without Plethos

You can export resources you haven't saved yet before deleting:
```bash
kubectl get all,configmap,secret,pvc --all-namespaces -o yaml > cluster-export.yaml
```
