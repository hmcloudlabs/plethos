---
status: available
summary: "Go from your first login to your own Kubernetes cluster that you work with using `kubectl`."
---

# Create your first cluster and connect to it

This guide takes you from your first login to Plethos to your own Kubernetes cluster that you can
work with using `kubectl`.

## Prerequisites

- An account of Hochschule München (HM account)
- `kubectl` is installed on your computer
  ([installation guide](https://kubernetes.io/docs/tasks/tools/))
- You roughly know what a Kubernetes cluster is. If not: **Tutorial** *(to be chosen)*

## Steps

1. Open <https://plethos.kube.cs.hm.edu> and click **Sign in via SSO**. Sign in with your HM
   account.
2. Read the note on what a cluster is for.
3. Go to **clusters**. Under **New cluster**, enter a name (lowercase letters, digits and hyphens,
   at most 32 characters, e.g. `cloud-computing-ws26`).
4. Click **+ create cluster**.
5. Wait until the status in the table changes from `Pending`/`Provisioning` to **`Running`**. This
   takes about a minute. The page updates by itself.
6. In your cluster's row, click **Kubeconfig**. The file is downloaded.
7. Tell `kubectl` to use this file:

   macOS / Linux:
   ```bash
   export KUBECONFIG=~/Downloads/<your-cluster>-kubeconfig.yaml
   ```
   Windows (PowerShell):
   ```powershell
   $env:KUBECONFIG = "$HOME\Downloads\<your-cluster>-kubeconfig.yaml"
   ```
8. Check the connection:
   ```bash
   kubectl get namespaces
   ```

## Result

`kubectl get namespaces` prints a list that contains `default` and `kube-system`, among others.
You are connected to your own cluster.

> **Good to know:** The cluster doesn't run forever. After a fixed time you get an email and have to
> confirm that you still need it. See [Keep your cluster from expiring](gp-f1).

## Without Plethos

Your cluster is a normal Kubernetes cluster. Everything that works with `kubectl`, Helm or other
Kubernetes tools works here as well.

## Next

- [Start an application in your cluster](gp-b1)
- [Work on a shared cluster with your team](gp-e1)

## See also

- **Reference:** [kubectl Quick Reference](https://kubernetes.io/docs/reference/kubectl/quick-reference/)
- **Reference:** [vCluster documentation](https://www.vcluster.com/docs)
