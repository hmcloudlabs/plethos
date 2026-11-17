---
status: planned
summary: "Make your application available only to people with an HM account."
missing: "Access for HM members only is coming soon."
---

# Make your application available to HM members only

This guide makes sure that only people with an HM account can open your application. You don't
have to hand out a password or change your application for it.

## Prerequisites

- Your application is reachable publicly
  ([Make your web application reachable at a public address](gp-b2))
- You are the owner of the cluster

## Steps

1. In Plethos, open the **clusters** page. In your cluster's row, click the **globe icon**.
2. Under **Access**, choose the option **HM members only** and click **Save**.

## Result

If you open the Public URL in a private browser window, a sign-in page of the university appears
first. After signing in with an HM account, your application appears. People without an HM account
see a page explaining that the application is for HM members only.

> **What is stored:** The platform only checks *whether* someone belongs to HM. It passes neither
> name nor email address on to your application and doesn't store who visited your application. So
> your application doesn't know who is signed in. If you need that, your application needs its own
> login.

To remove the restriction, choose **Public** again in step 2.

## See also

- [Protect your application with a password](gp-c1): for a smaller group than all HM members
