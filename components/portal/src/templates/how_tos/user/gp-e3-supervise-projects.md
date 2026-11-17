---
status: available
summary: "As a lecturer, keep an eye on your students' clusters and see where someone needs help."
---

# Supervise your students' projects (lecturers)

This guide shows you how to keep an eye on your students' clusters and see where someone needs
help.

## Prerequisites

- You have the role **lecturer** in Plethos. If not, contact the admins.
- Your students have invited you to their clusters, and you have accepted the invitations with
  **Accept invite**

## Steps

1. Sign in to Plethos. On the start page, the **Shared with you** tile shows how many clusters are
   shared with you and how many of them need attention.
2. Click **… need attention**. You land on **clusters** with the filter **Needs attention**. The
   clusters are grouped by student.
3. Read the status of each cluster:
   - **`Error`**: The cluster has a problem. Talk to the person.
   - **"will expire soon" / "expired"**: The cluster is expiring. Remind the person to renew it.
4. If you want to look inside a cluster, click **Kubeconfig** and connect as with your own cluster.
5. Switch back to the full list with **All**.

## Result

You know which of your students' clusters have a problem or will expire soon, and you can look
inside with `kubectl` when needed.

> **What you can and can't do:** If a cluster is about to expire, you can renew it yourself with
> **Keep alive**. Only the person who owns the cluster can delete it, invite more people or request
> a longer runtime.

## See also

- [Prepare an environment for your course](gp-e4)
- [Find out why your application isn't running](gp-d1)
