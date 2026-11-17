---
status: available
summary: "Give your team members access to your cluster so that you work on it together."
---

# Work on a shared cluster with your team

This guide gives your team members access to your cluster so that you can work on it together.

## Prerequisites

- You are the owner of a cluster (you created it)
- You know your team members' HM email addresses

## Steps

1. In Plethos, open the **clusters** page. In your cluster's row, click the **people icon**
   (*Manage members*).
2. Under **Invite by email**, enter a team member's address and click **Add**.
3. Repeat step 2 for all team members.
4. Tell your team that they will get an email. Every member clicks **Accept invite** in it and then
   signs in to Plethos.

## Result

Your team members see the cluster on their **clusters** page under **Clusters shared with you**. They
can download the Kubeconfig and put the cluster to sleep and wake it up. They are listed in the
**Manage members** dialog.

> **What only you can do:** Delete the cluster and decide who has access. Members can't do that.

**Remove access:** In **Manage members**, click the trash icon next to the person and confirm with
**Remove**.

> **If the email doesn't arrive:** Check the address and the spam folder. If your team member signs
> in with a different account than the invited address, they won't see the cluster after signing in.
> Invite the right address then.

## See also

- [Share your cluster with your supervisor](gp-e2)
