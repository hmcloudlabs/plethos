---
status: partly
summary: "Find the cause when your application doesn't start, crashes or doesn't respond."
missing: "The Insights view is coming soon; the kubectl steps already work."
---

# Find out why your application isn't running

This guide helps you find the cause when your application doesn't start, crashes or doesn't
respond.

## Prerequisites

- A cluster with status **`Running`**
- You know your application's name (the name of the deployment)

## Steps

1. In Plethos, open the **clusters** page and click **Insights** in your cluster's row.
   *(to be clarified)*
2. Open the **Events** tab. Look for entries of type **Warning** for your application.
   *(to be clarified)* The most common ones:

   | Message | Meaning |
   |---|---|
   | `ImagePullBackOff`, `ErrImagePull` | The image can't be loaded: wrong name, or the image is private |
   | `CrashLoopBackOff` | The application starts and exits again immediately; continue with step 3 |
   | `OOMKilled` | The application needs more memory than it may use; see [Check resources](gp-d2) |
   | `FailedScheduling` | The cluster doesn't have enough free resources; see [Check resources](gp-d2) |

3. Open the **Logs** tab. Select your application's pod and read the last lines before the crash.
4. Fix the cause (image name, configuration, code) and roll out the application again. Then check
   in **Events** whether new warnings appear.

## Result

You know the cause: either an event message from step 2 or an error message of your application
from step 3. After the fix, **Events** shows no new warnings, and the pod is `Running`.

## Without Plethos

You get the same information in the terminal:
```bash
kubectl get pods                    # status of all pods
kubectl describe pod <pod-name>     # events for one pod
kubectl logs <pod-name> --previous  # logs before the last crash
```

## See also

- **Reference:** [Debug Running Pods](https://kubernetes.io/docs/tasks/debug/debug-application/debug-running-pod/)
- **Reference:** [Debug Pods (common failures)](https://kubernetes.io/docs/tasks/debug/debug-application/debug-pods/)
