---
status: available
summary: "Make your web application reachable from the internet at your cluster's public address."
---

# Make your web application reachable at a public address

Every cluster has its own public address. This guide makes your web application reachable from the
internet at this address.

## Prerequisites

- A web application runs in your cluster as a deployment
  ([Start an application in your cluster](gp-b1))
- You know the port your application listens on (e.g. `8080`)
- The cluster's status is **`Running`**

## Steps

1. In Plethos, open the **clusters** page. In your cluster's row, click the **globe icon**
   (*Expose application*).
2. Copy the **Public URL** from the dialog. It looks like this:
   `https://<cluster-id>.lab.kube.cs.hm.edu`.
3. In the namespace `default`, create a service named **`http`** on port **80** that points to your
   application:
   ```bash
   kubectl expose deployment <name> --name=http --namespace=default --port=80 --target-port=<app-port>
   ```
4. Open the Public URL in your browser, or click **Visit** in the dialog.

## Result

Your application appears at the Public URL, encrypted over HTTPS. After step 3 this usually takes
only a few seconds.

> **If you don't see a globe icon:** Your cluster was taken over from the old kube07 portal. These
> clusters have no public address. Create a new cluster if you need one.

> **If the page doesn't load:** Check whether the cluster is sleeping (status `Sleeping`). The
> application is only reachable while the cluster is running. Then check whether `--target-port`
> matches your application's port.

## More than one application

There is exactly one public address per cluster. If you want to make several applications
reachable, see [Host a web application with frontend, backend and database](gp-b3).

## Next

- [Protect your application with a password](gp-c1)
- [Make your application available to HM members only](gp-c2)

## See also

- **Reference:** [Services](https://kubernetes.io/docs/concepts/services-networking/service/)
- **Reference:** [kubectl expose](https://kubernetes.io/docs/reference/kubectl/generated/kubectl_expose/)
