{% import "texts/roles.html" as role_texts %}
{% import "texts/clusters.html" as texts %}
# Explanations

This page explains how Plethos works: what your cluster is, what its status and buttons mean, and what happens
when it sleeps, is shared or expires. The docs are split into explanations for understanding how something works
and how-tos for getting something done (following [Diátaxis](https://diataxis.fr/)). If you want to get something done step by step, see the
[how-tos](/how-tos); to create your first cluster and connect to it, start with
[Create your first cluster and connect to it](/how-tos/gp-a2).

## What your cluster is

Your cluster is a virtual Kubernetes cluster (a *vCluster*) that runs inside a shared host cluster. It still works like
any real Kubernetes cluster: anything you'd normally do with `kubectl`, Helm or any Kubernetes tooling works exactly the
same here. You get access to it through a kubeconfig file, which you download with **Kubeconfig** in the cluster's row.

The cluster's name becomes part of its internal address, so it may only contain lowercase letters, numbers and hyphens
(up to 32 characters, starting and ending with a letter or number).

## Managing your cluster

Everything below happens in your cluster's row in the **Your clusters** table on the **clusters** page. The rarely used
actions, **Download data** and **Delete cluster**, are in the **⋯** (*More actions*) menu at the end of the row.

{{ texts.actions_list() }}

{{ texts.actions_hint() }}

### Cluster status

The **Status** column shows where your cluster is in its life; the **ⓘ** next to the column header
explains the same in short. {{ texts.status_hover_hint() }}

{{ texts.status_list() }}

### Sleeping and waking

A sleeping cluster is scaled down to zero: it uses no resources, and the data in its volumes is kept, but nothing in it
is reachable until it is woken up again. **Sleep** and **Wake** switch between the two; waking takes about as long as
the first provisioning. A sleeping cluster still expires if it isn't renewed (see *Cluster expiration*).

_Note: When it wakes up, only pods managed by a controller (Deployment, StatefulSet, DaemonSet, Job, ...) are recreated. Standalone Pods created directly (e.g. with `kubectl run`) **can not** be recovered._

How-to: [Pause your cluster and continue later](/how-tos/gp-d3).

### Exporting your data

**Download data** (in the **⋯** menu) gives you a tarball of everything stored in the cluster's persistent volumes. It
only works while the cluster is running, so wake a sleeping cluster first. It does not contain your Kubernetes resources
(Deployments, Services, YAML files, Helm values): keep those in your own repository.

### Sharing a cluster

A cluster has one **owner**, the person who created it, and any number of **members**. The owner invites members by
email under **Manage members** (the *team* icon); an invitation only takes effect once the invited person accepts it
from the email. Members can see the cluster, download its kubeconfig and data, sleep it, wake it and keep it alive.
Only the owner can delete it or manage who else has access. Lecturers only see students' clusters they were invited to.

How-tos: [Work on a shared cluster with your team](/how-tos/gp-e1),
[Share your cluster with your supervisor](/how-tos/gp-e2).

### Deleting a cluster

**Delete cluster** (in the **⋯** menu) removes the cluster with all its data for good, for its members as well; there is
no undo. That is why the confirmation dialog offers **Export data first** while the cluster is running.

How-to: [Finish your project: save your data and delete the cluster](/how-tos/gp-f3).

### Exposing an application publicly

Every cluster has exactly one public URL (it looks like
`https://<your-cluster-id>.{% if config.exposed_apps_base_domain %}{{ config.exposed_apps_base_domain }}{% else %}<your-organizations-apps-domain>{% endif %}`;
the *globe* icon in the cluster's row shows yours). Plethos forwards requests to that URL to one place in your cluster:
a plain `Service` named `http` in the `default` namespace, listening on port 80. Whatever that Service points to, a
Deployment, a bare `Pod` or a `StatefulSet`, is what visitors see.

{{ texts.public_url_scope() }}

Clusters taken over from the old portal have no public URL; their globe icon is greyed out.

_Note: If you want to expose more than a single application you can point the `http` Service at a reverse proxy of your choice and route to your apps by path. HTTPS is terminated before traffic reaches your cluster, so your proxy receives plain HTTP on port 80._

How-tos: [Make your web application reachable at a public address](/how-tos/gp-b2),
[Host a web application with frontend, backend and database](/how-tos/gp-b3).

## Cluster expiration

### Lifecycle

Clusters expire after **{{ '%g'|format(config.expiry_period_days) }} days** (**{{ '%g'|format(config.lecturer_expiry_period_days) }} days**
for lecturers). **{{ '%g'|format(config.warning_lead_days) }} days**
before that deadline, the owner gets a warning email with a renewal link.

If the cluster isn't renewed by then, it's automatically put to sleep once it expires, then
deleted after another **{{ '%g'|format(config.grace_period_days) }} days**. **{{ '%g'|format(config.warning_lead_days) }} days**
before that deletion, a second warning email with another renewal link is sent.

### Renewing

A cluster is renewed with the link in the warning email or with **Keep alive** in its row; the clusters table shows a
warning under the status of expired or soon-to-expire clusters. Owners and members can renew. Renewing starts the
cluster's full runtime again from that day. It doesn't wake an expired cluster: that still needs **Wake**.

How-to: [Keep your cluster from expiring](/how-tos/gp-f1).

_Note: An expiration lifecycle is optional and might not be configured at all by your organization and the people who operate the Plethos instance._

## Roles and permissions

What you can do in Plethos depends on your role. Your role is shown as a badge next to your name in the top right;
without a badge you have the default role. Roles are assigned by the Plethos admins, not by your account provider, so ask
them if yours looks wrong.

{{ role_texts.role_table() }}

On a cluster, the **owner** (who created it) can do everything their role allows; **members** (people the owner invited)
can use it, but not delete it or change who has access (see *Sharing a cluster*).

_Note: These are the defaults. The people who operate your Plethos instance can change what each role may do._
