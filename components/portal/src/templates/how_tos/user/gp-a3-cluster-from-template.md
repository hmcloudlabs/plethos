---
status: planned
summary: "Create a cluster that starts already set up from a template, and check what the template brought along."
missing: "Templates are coming soon."
---

# Create a cluster from a template

A template is a blueprint with which a cluster doesn't start empty but already set up, e.g. with
namespaces, preinstalled resources and resource limits. This guide creates a cluster from a template
and checks what the template brought along.

## Prerequisites

- An HM account
- `kubectl` is installed on your computer
  ([installation guide](https://kubernetes.io/docs/tasks/tools/))
- You have created a cluster without a template and connected to it before
  ([Create your first cluster and connect to it](gp-a2))
- You know which template you need. In a course, the lecturer tells you its name. Otherwise you
  choose by the description in step 3.

## Steps

1. Open <https://plethos.kube.cs.hm.edu> and go to **clusters**.
2. Under **New cluster**, enter a name (lowercase letters, digits and hyphens, at most 32
   characters).
3. Under **Template**, choose a template. *(to be clarified)* For every template, Plethos shows a
   description and what it creates:
   - **Namespaces** that already exist
   - **Helm charts** that are preinstalled
   - **Resource limits**: how much CPU, memory and storage the cluster may use

   Besides the built-in templates (`web-dev`, `data-science`, `systems-programming`), the list also
   contains templates made by lecturers, e.g. `verteilte-systeme-ws26`.
4. Click **+ create cluster**.
5. Wait until the status changes to **`Running`**. With preinstalled Helm charts this takes longer
   than for an empty cluster.
6. Download the **Kubeconfig** and connect (as in [your first cluster](gp-a2)):
   ```bash
   export KUBECONFIG=~/Downloads/<your-cluster>-kubeconfig.yaml
   ```
7. Check what the template created:
   ```bash
   kubectl get namespaces             # namespaces from the template
   kubectl get pods --all-namespaces  # software from the Helm charts
   ```

## Result

Besides `default` and `kube-system`, `kubectl get namespaces` shows the namespaces from the
template's description. The preinstalled software is running: its pods are **`Running`**.

> **The template only applies when the cluster is created.** You can't give an existing cluster a
> template later or switch it. Create a new cluster for that. If the lecturer changes the template
> later, your cluster stays as it is.

> **If pods don't start:** If `kubectl get pods` shows a pod as `Pending`, or `kubectl apply` reports
> the error `exceeded quota`, you are hitting the template's resource limits. See
> [Check whether your cluster has enough resources](gp-d2).

## Without the template

The template only creates normal Kubernetes resources. From the moment it is created, the cluster
is yours: you can change, delete or add anything, just like in an empty cluster. This shows in
detail what the template created:
```bash
kubectl get resourcequota,limitrange --all-namespaces  # resource limits
helm list --all-namespaces                             # preinstalled Helm charts
```

## Next

- [Start an application](gp-b1) from your own container image in the cluster
- [Host a web application with frontend, backend and database](gp-b3) (template `web-dev`)
- [Share your cluster with your supervisor](gp-e2)
- For lecturers: [Prepare an environment for your course](gp-e4)

## See also

- **Reference:** [Resource Quotas](https://kubernetes.io/docs/concepts/policy/resource-quotas/)
- **Reference:** [Helm documentation](https://helm.sh/docs/)
