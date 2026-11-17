---
status: available
summary: "Start an application that exists as a container image in your cluster."
---

# Start an application in your cluster

This guide starts an application that exists as a container image in your cluster.

## Prerequisites

- A running cluster that you are connected to
  ([Create your first cluster and connect to it](gp-a2))
- A container image of your application, e.g. from the container registry of your GitLab project or
  from Docker Hub. If you don't have one yet: **Tutorial** *(to be chosen)*
- You know which port your application listens on inside the container (e.g. `8080`)

## Steps

1. Create a deployment for your application. Replace `<name>` with a name for the application and
   `<image>` with your image:
   ```bash
   kubectl create deployment <name> --image=<image> --port=<app-port>
   ```
2. Wait until the application is running:
   ```bash
   kubectl rollout status deployment/<name>
   ```
3. Check that the pod is running:
   ```bash
   kubectl get pods
   ```

## Result

`kubectl get pods` shows a pod with your application's name in status **`Running`** and the value
`1/1` under `READY`.

> **If the pod doesn't become `Running`:** If it says `ImagePullBackOff`, the cluster can't load your
> image. Check the image name. If the image is private, the cluster needs credentials
> ([reference: pull an image from a private registry](https://kubernetes.io/docs/tasks/configure-pod-container/pull-image-private-registry/)).
> For anything else: [Find out why your application isn't running](gp-d1).

## Without this guide

`kubectl create deployment` creates a normal Kubernetes deployment. `kubectl get deployment <name>
-o yaml` shows its YAML. From then on you can also manage the application as a YAML file and apply it
with `kubectl apply -f`.

## Next

- [Make your web application reachable at a public address](gp-b2)

## See also

- **Reference:** [Deployments](https://kubernetes.io/docs/concepts/workloads/controllers/deployment/)
- **Reference:** [kubectl Quick Reference](https://kubernetes.io/docs/reference/kubectl/quick-reference/)
