---
status: planned
summary: "As a lecturer, create a template so that all clusters of your course start with the same setup."
missing: "Course templates are coming soon."
---

# Prepare an environment for your course (lecturers)

With a template you decide what your students' clusters start with. That way everyone begins with
the same setup instead of an empty cluster.

## Prerequisites

- You have the role **lecturer** in Plethos
- You know what the students need in the course, e.g. certain namespaces or preinstalled software

## Steps

1. In Plethos, open **Templates** and click **New template**.
2. Enter a name (e.g. `verteilte-systeme-ws26`) and a description that students see in the list.
3. Choose a base template (`web-dev`, `data-science` or `systems-programming`), or start empty.
4. Add what the course needs:
   - **Namespaces** to be created
   - **Helm charts** to be preinstalled
   - **Resource limits** per cluster
5. Click **Save**.
6. Create a cluster from the template yourself and check that everything is there.
7. Tell the students the name of the template.

## Result

The template appears for all users in the list when they create a cluster. A cluster created from
it contains the namespaces and resources from step 4.

> **Good to know:** If you change the template later, this only affects new clusters. Your students'
> existing clusters stay as they are.

## See also

- [Supervise your students' projects](gp-e3)
- **Reference:** [Helm documentation](https://helm.sh/docs/)
- **Reference:** [Namespaces](https://kubernetes.io/docs/concepts/overview/working-with-objects/namespaces/)
