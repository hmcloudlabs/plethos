---
status: planned
summary: "Protect your public address with a username and password."
missing: "Password protection for public addresses is coming soon."
---

# Protect your application with a password

This guide makes visitors of your public address enter a username and a password first. This is
useful if you only want to show the application to a small group, e.g. your team or your supervisor.

## Prerequisites

- Your application is reachable publicly
  ([Make your web application reachable at a public address](gp-b2))
- You are the owner of the cluster

## Steps

1. In Plethos, open the **clusters** page. In your cluster's row, click the **globe icon**.
2. Under **Access**, choose the option **Password**.
3. Enter a username and a password and click **Save**.
4. Give the username and password to the people who should have access.

## Result

If you open the Public URL in a private browser window, the browser asks for a username and
password. After you enter them, your application appears.

> **Good to know:** The protection sits in front of your application. You don't have to change your
> application for it. Everyone who knows the password sees the same thing. If you need to know *who*
> is signed in, your application needs its own login.

To remove the protection, choose **Public** again in step 2.

## See also

- [Make your application available to HM members only](gp-c2): without a password you have to pass
  on
