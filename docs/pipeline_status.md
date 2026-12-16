# Pipeline Status dashboard

The Pipeline Status dashboard shows, for every partition of every monitored Dagster pipeline, whether the partition
reached the terminal asset and, if not, which asset broke first and why. It is an overview: for the details of a run,
and to re-run a partition, it links to the Dagster UI.

- **URL:** `/<lang>/viz/pipeline-status/`, also under Pipeline Status in the menu. The earlier
  `pipeline-status/<pipeline>/` and `pipeline-status/<pipeline>/<partition>/` urls redirect to it.
- **Access:** the `common.access_dagster_ui` permission, which also guards the Dagster UI.
- **Ticket:** HEA-698.

## How it works

```text
dagster_daemon ── pipeline_status_sensor, every 60 s ──┐
                    builds a snapshot when:            │   reads the Dagster instance (Postgres event log)
                    - there is no snapshot             ├─> writes JSON to Redis (Django default cache):
                    - a run touching the pipeline      │     pipeline_status:index    overview of every pipeline,
                      started or finished since the    │                              and when it was last checked
                      snapshot was built               │     pipeline_status:<slug>   one snapshot per pipeline
                    - partitions were added or deleted │
                    - the pipeline definition changed  │
                    - the snapshot is over 6 hours old ┘
Browser ── Django view ── reads the JSON from Redis ──> overview, KPIs, charts, failures, heatmap, partition
                       └─ links ───────────────────────> Dagster UI, through the /pipelines/ proxy
```

- **Dependencies only flow from Dagster to Django.** Everything that reads Dagster is in `pipelines/status.py` and
  runs in the sensor. The Django app (`apps/viz`) never imports Dagster for the dashboard: it reads the snapshots, and
  links to the Dagster UI for anything else. `viz.snapshots` holds the shared contract: the cache keys, the status
  names and the JSON format, which `pipelines/status.py` imports to write the snapshots.
- **Snapshots are plain JSON**, so they don't depend on Python classes or library versions on either side, and can be
  read with `redis-cli`. The format is described in the `viz.snapshots` docstring. Documents carry a `version`;
  increment `FORMAT_VERSION` when the format changes, and the sensor rebuilds the documents.
- **Monitored pipelines** are opted in with `pipeline_status` metadata on the terminal asset, see
  [Monitoring a pipeline](#monitoring-a-pipeline). HEA's jobs are slices of this chain
  (`import_baseline_from_fixture` selects only `imported_baseline`), so pipelines are not discovered from jobs.
- **One sensor covers every monitored pipeline.** It never requests runs. Its tick history in the Dagster UI shows
  what it refreshed and why, e.g. `Refreshed imported_baseline (2 run(s) updated) in 4.2s`. It is `RUNNING` by
  default. The daemon never evaluates a sensor concurrently with itself, so refreshes don't overlap. It reacts to runs
  starting and finishing rather than to materializations, because failures and runs in progress are not
  materializations. It also compares each snapshot's partitions with Dagster's, to pick up partitions that
  `bss_instance_sensor` adds or deletes without a run. When nothing changes, an evaluation costs a few small queries
  and only records the time of the check, so data that doesn't change for days isn't rebuilt every few minutes. A
  rebuild every 6 hours is a safety net for changes without a run, such as wiped materializations.
- **Evaluations stay inside Dagster's 60 s sensor timeout.** Snapshots are rebuilt oldest first, and no rebuild
  starts after 30 s (`REFRESH_TIME_BUDGET`). The tick then says `deferred <pipeline>`, and the next evaluation
  rebuilds it. This only works while a single rebuild takes less than about 30 s.
- **Statuses** come from `DagsterInstance.get_status_by_partition`, one call per asset, which reads Dagster's own
  per-asset status cache.
- **Errors** come from the failing run's `STEP_FAILURE` event, using the innermost cause without its module path,
  because Dagster's own message is a generic "Error occurred while executing op" wrapper. Runs that fail without a step
  failure, such as runs marked failed by run monitoring, show the run-level error. The snapshot holds the error for
  the first root failure of each failed partition, for up to 500 failed partitions per pipeline.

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
failures table. Dynamic, static and time window partitions are supported. The sensor picks up the new pipeline on its
next evaluation; nothing else needs changing.

## What the page shows

The query string holds all the state (`pipeline`, `group`, `status`, `asset`, `partition`, `failures_page`,
`heatmap_page`), so views can be shared and Back/Forward work. With only one monitored pipeline it is selected
automatically.

| Area | Content |
| --- | --- |
| Banner | When the sensor last checked the snapshots, a warning if that was over 10 minutes ago, refresh errors. The page doesn't update while it is open: reload it for newer data. While there is no snapshot yet it says so, and reloads every minute until the first one arrives, keeping the query string. |
| Pipelines table | Partitions, a stacked status bar, failed count, % complete, latest run, last materialization of the terminal asset. |
| Pipeline | Latest run and last materialization, links to the terminal asset's partitions and lineage in Dagster, KPI cards that filter by status, group and status filters. |
| Root failures by asset | Failed partitions only. Clicking a bar lists the failed partitions that failed at that asset. |
| Failing partitions | Partition, group, root failures (linked to Dagster), error, and a link to the failing run, where Dagster can re-execute it. 50 per page. |
| Partition | Opened from the failures table or the heatmap. Status, the root failures with the error and a link to the failing run, the Graphviz asset graph, each asset's status linked to its partition in Dagster, and a link to the partition's runs in Dagster. For BSS import partitions, a link to the [BSS Viewer](../README.md#bss-viewer) to inspect the original and corrected BSS. |
| Heatmap | Partitions × assets, 200 partitions per page. |

## Code map

| File | Role |
| --- | --- |
| `pipelines/status.py` | Reads Dagster: pipeline discovery, status rules, errors, runs, building the JSON snapshots, deciding when to refresh. |
| `pipelines/sensors.py` | `pipeline_status_sensor`. |
| `apps/viz/snapshots.py` | No Dagster: the JSON format, cache keys and timings, status names, reading and writing the documents. |
| `apps/viz/views.py`, `urls.py` | The page and the Dagster UI links. |
| `apps/viz/templates/viz/pipeline_status.html`, `includes/`, `static/viz/css/pipeline_status.css`, `static/viz/js/pipeline_status.js` | Template, styles and charts. |

## Operations

| Symptom | Check |
| --- | --- |
| "There is no snapshot yet" for more than a minute | `dagster_daemon` must be running, and `pipeline_status_sensor` must be on in Dagster › Automation. Its ticks show any error. |
| "The snapshot is out of date" warning | The sensor hasn't checked the snapshots for 10 minutes: as above. The last snapshot stays in Redis for 24 hours. |
| Sensor ticks say `deferred` | Rebuilding the snapshots that changed took over 30 s, so the rest wait for the next evaluation. If a single rebuild takes over 30 s, evaluations risk Dagster's 60 s sensor timeout: set `DAGSTER_SENSOR_GRPC_TIMEOUT_SECONDS` for the daemon and code server, or make the rebuild cheaper. |
| A refresh error under the banner | That pipeline failed to refresh and shows its previous snapshot. The sensor tick and the daemon log have the traceback. |
| No asset graph in the partition section | The web server needs the Graphviz `dot` executable, which is installed in the application Docker image. |
| Code change not visible | Restart `dagster_daemon` and `dagster_webserver`, which load the sensor code at startup. Increment `FORMAT_VERSION` in `viz/snapshots.py` if the JSON format changed. |

A full refresh of `imported_baseline` (27 assets, 208 partitions, 90 failed) takes about 4–5 s locally and produces
a JSON snapshot of about 165 KB.
