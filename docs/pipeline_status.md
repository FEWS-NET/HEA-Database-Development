# Pipeline Status dashboard

The Pipeline Status dashboard shows, for every partition of every monitored Dagster pipeline, whether the partition
reached the terminal asset and, if not, which asset broke first and why.

- **URL:** `/<lang>/viz/pipeline-status/`, also under Pipeline Status in the menu. The earlier
  `pipeline-status/<pipeline>/` and `pipeline-status/<pipeline>/<partition>/` urls redirect to it.
- **Access:** the `common.access_dagster_ui` permission, which also guards the Dagster UI.
- **Ticket:** HEA-698.

## How it works

```text
dagster_daemon ── pipeline_status_sensor, every 60 s ──┐
                    launches the runs requested from    │   reads the Dagster instance (Postgres event log)
                    the dashboard, and builds a         ├─> writes to Redis (Django default cache):
                    snapshot when:                      │     pipeline_status:v2:index            overview of every pipeline
                    - there is no snapshot              │     pipeline_status:v2:<slug>           one snapshot per pipeline
                    - a run touching the pipeline       │
                      started or finished               │   reads from Redis, written by the views:
                    - "Refresh now" was clicked         │     pipeline_status:v2:refresh_requested
                    - the snapshot is over 15 min old   ┘     pipeline_status:v2:launch_requests
Browser ── Django view ── reads Redis only ──> overview, KPIs, charts, failures, heatmap
                       ├─ live instance query ─> the one partition being viewed (runs, errors)
                       └─ writes a request ────> "Refresh now", "Re-run" / "Launch run"
```

- **Monitored pipelines** are opted in with `pipeline_status` metadata on the terminal asset, see
  [Monitoring a pipeline](#monitoring-a-pipeline). HEA's jobs are slices of this chain
  (`import_baseline_from_fixture` selects only `imported_baseline`), so pipelines are not discovered from jobs.
- **The sensor only requests runs that users asked for.** Its tick history in the Dagster UI shows what it refreshed
  and launched, and why, e.g. `Refreshed imported_baseline (2 run(s) updated) in 4.2s`. It is `RUNNING` by default.
  The daemon never evaluates a sensor concurrently with itself, so refreshes don't overlap and no lock is needed.
- **The web workers never load the Dagster definitions.** The status code is in `apps/viz/status.py`, which depends on
  the Dagster library only. (Importing anything from `pipelines` runs `pipelines/__init__.py`, which loads every
  asset.) Snapshots contain plain data, not the `PartitionsDefinition`.
- **Errors** come from the failing run's `STEP_FAILURE` event, using the innermost cause without its module path,
  because Dagster's own message is a generic "Error occurred while executing op" wrapper. Runs that fail without a step
  failure, such as runs marked failed by run monitoring, show the run-level error.
- **Launching** a run from the dashboard records a launch request in Redis; the web workers never contact Dagster to
  launch it. On its next evaluation, within a minute, the sensor reads the partition's current status and returns a
  `RunRequest` for every asset that is not materialized, plus everything downstream of them. Each run is tagged
  `hea/requested_by` with the Django username, and has a run key, so Dagster never launches the same request twice.
  A second click on the same partition replaces the outstanding request, requests expire after an hour, and requests
  for partitions that are in progress or already complete are ignored.
- **The sensor's target** is `imported_baseline` and everything upstream of it, set in `pipelines/sensors.py`. Dagster
  only lets a sensor request runs of assets in its target, and builds one job for the target, so all its assets must
  share a partitions definition. If another pipeline is monitored, add a sensor for it with
  `build_pipeline_status_sensor(<its target>, name=...)`, or extend the target if it has the same partitions.

Partition status takes the first rule that matches: any asset In Progress → **In Progress**; any asset Failed →
**Failed**; terminal asset Materialized → **Complete**; every asset Missing → **Not Started**; otherwise
**Incomplete**. A **root failure** is a Failed asset without a Failed parent. Dagster marks every asset downstream of
a failed step as Failed too, so the root failures show where the partition actually broke.

## Monitoring a pipeline

Add `pipeline_status` metadata to the pipeline's terminal asset, which must be partitioned. Today only
`imported_baseline` is monitored:

```python
@asset(
    partitions_def=bss_instances_partitions_def,
    metadata={"pipeline_status": {"label": "BSS import", "group_label": "Country", "group_separator": "~"}},
)
def imported_baseline(...):
```

The pipeline is the terminal asset plus every upstream asset with the same partitions definition, so for
`imported_baseline` it runs from `corrected_files`. All the keys are optional: `label` defaults to the asset key, and
if `group_separator` is set then the partitions can be filtered by the part of the partition key before the first
separator, e.g. the country `Mali` in `Mali~ML02~2020-06-30`. `group_label` names that filter and its column in the
failures table. Dynamic, static and
time window partitions are supported. A sensor must also target the new pipeline, see **The sensor's target**
above.

## What the page shows

The query string holds all the state (`pipeline`, `group`, `status`, `asset`, `partition`, `failures_page`,
`heatmap_page`), so views can be shared and Back/Forward work. With only one monitored pipeline it is selected
automatically.

| Area | Content |
| --- | --- |
| Banner | Snapshot age, a warning over 45 minutes, **Refresh now**, refresh errors. The page polls every 15 s, offers a reload link when newer data exists, and reloads by itself after a refresh request or while there is no snapshot. |
| Pipelines table | Partitions, a stacked status bar, failed count, % complete, latest run, last materialization of the terminal asset. |
| Pipeline | Latest run and last materialization, links to the terminal asset's partitions and lineage in Dagster, KPI cards that filter by status, group and status filters. |
| Root failures by asset | Failed partitions only. Clicking a bar filters the failures table to partitions that failed at that asset. |
| Failing partitions | Partition, group, root failures (linked to Dagster), error, run link, **Re-run**. 50 per page. |
| Partition | Opened from the failures table or the heatmap. Status, each root failure with its live error and stack trace, the Graphviz asset graph, assets with last materialization and latest run status, the 10 latest runs, and **Launch run**. For BSS import partitions, a link to the [BSS Viewer](../README.md#bss-viewer) to inspect the original and corrected BSS. |
| Heatmap | Partitions × assets, 200 partitions per page. |

## Code map

| File | Role |
| --- | --- |
| `apps/viz/status.py` | No Django: pipeline discovery, status rules, snapshots, errors, runs, Dagster urls, launching. |
| `apps/viz/snapshots.py` | Cache keys and timings, refresh decisions, writing snapshots and the index. |
| `pipelines/sensors.py` | `pipeline_status_sensor`. |
| `apps/viz/views.py`, `urls.py` | The page, the snapshot state endpoint, refresh and launch. |
| `apps/viz/templates/viz/pipeline_status.html`, `includes/`, `static/viz/css/pipeline_status.css`, `static/viz/js/pipeline_status.js` | Template, styles and charts. |

## Operations

| Symptom | Check |
| --- | --- |
| "There is no snapshot yet" for more than a minute | `dagster_daemon` must be running, and `pipeline_status_sensor` must be on in Dagster › Automation. Its ticks show any error. |
| Stale-snapshot warning | As above. The last snapshot stays in Redis for 24 hours. |
| A refresh error under the banner | That pipeline failed to refresh and shows its previous snapshot. The sensor tick and the daemon log have the traceback. |
| "Run requested" but no run starts | The sensor's latest tick says whether it launched or ignored the request, and why. Requests expire after an hour. |
| No asset graph in the partition section | The web server needs the Graphviz `dot` executable, which is installed in the application Docker image. |
| Code change not visible | Restart `dagster_daemon` and `dagster_webserver`, which load the sensor code at startup. Increment `CACHE_VERSION` in `snapshots.py` if the snapshot classes changed. |

A full refresh of `imported_baseline` (27 assets, 208 partitions, 90 failed) takes about 4–5 s locally and produces
a snapshot of about 185 KB.
