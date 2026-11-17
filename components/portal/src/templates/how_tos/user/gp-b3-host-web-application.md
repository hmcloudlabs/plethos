---
status: partly
summary: "Run a web application made of a frontend, a backend under `/api` and a database at one public address."
missing: "The web-dev template is coming soon; until then, set it up yourself with kubectl."
---

# Host a web application with frontend, backend and database

This guide gets a web application made of three parts running at one public address: a frontend, a
backend under `/api` and a database whose data is kept.

## Prerequisites

- A container image for the frontend and one for the backend
- The backend reads the database credentials from environment variables
- You know the ports of the frontend and the backend
- You have started a single application and made it public before
  ([Start an application](gp-b1), [Make it reachable at a public address](gp-b2))

## Steps

1. Create a new cluster from the template **`web-dev`** (see
   [Create a cluster from a template](gp-a3)). The template brings along:
   - a PostgreSQL database named `db` whose data is kept,
   - its credentials in the secret `db-credentials`,
   - routing: `/api` goes to a service `backend`, everything else to a service `frontend`.
2. Connect to the cluster (download the Kubeconfig, see [your first cluster](gp-a2)).
3. Start the backend:
   ```bash
   kubectl create deployment backend --image=<backend-image> --port=<backend-port>
   ```
4. Give the backend the database credentials:
   ```bash
   kubectl set env deployment/backend --from=secret/db-credentials
   ```
5. Start the frontend:
   ```bash
   kubectl create deployment frontend --image=<frontend-image> --port=<frontend-port>
   ```
6. Make both reachable inside the cluster under the expected names:
   ```bash
   kubectl expose deployment backend --port=80 --target-port=<backend-port>
   kubectl expose deployment frontend --port=80 --target-port=<frontend-port>
   ```
7. Open your cluster's Public URL (globe icon in Plethos).

## Result

Your frontend appears at the Public URL. Requests to `<Public URL>/api/...` reach your backend, and
the backend can write to the database. If you put the cluster to sleep and wake it up again, the
data is still there.

## Without the template

The template only creates normal Kubernetes resources. `kubectl get all,secret,pvc` shows what it
created, and you can adapt or replace anything, e.g. use a different database.

## See also

- **Reference:** [Secrets](https://kubernetes.io/docs/concepts/configuration/secret/)
- **Reference:** [Persistent Volumes](https://kubernetes.io/docs/concepts/storage/persistent-volumes/)
- **Reference:** [Ingress](https://kubernetes.io/docs/concepts/services-networking/ingress/)
