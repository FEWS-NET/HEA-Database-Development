"""
Status reporting for partitioned Dagster pipelines, for the pipeline status dashboard.

A pipeline is monitored by adding `pipeline_status` metadata to its terminal asset, for example:

    @asset(
        partitions_def=bss_instances_partitions_def,
        metadata={"pipeline_status": {"label": "BSS import", "group_label": "Country", "group_separator": "~"}},
    )
    def imported_baseline(...):

The pipeline consists of the terminal asset and all the upstream assets that share its partitions definition.
`group_label` and `group_separator` are optional: if they are present then partitions are grouped by the part of
the partition key before the first `group_separator`, e.g. the country for `Mali~ML02~2020-06-30`.

Dagster marks every asset downstream of a failed step as failed too, so the useful information for each
partition is the root failure: the failed assets that do not have a failed parent.

The `pipeline_status_sensor` uses this module to build a plain JSON snapshot of each pipeline and write it to the
Django cache, in the format described in `viz.snapshots`. The dashboard views only read the snapshots, so the
Django app doesn't import Dagster.
"""

import datetime
import logging
import re
import time
from collections.abc import Iterable
from dataclasses import dataclass, field

from dagster import (
    AssetKey,
    AssetRecordsFilter,
    DagsterEventType,
    DagsterInstance,
    PartitionsDefinition,
    RunRecord,
    RunsFilter,
)
from dagster._core.definitions.assets.graph.base_asset_graph import BaseAssetGraph
from dagster._utils.error import SerializableErrorInfo

from viz.snapshots import (
    MAX_SNAPSHOT_AGE,
    AssetStatus,
    PartitionStatus,
    get_index,
    get_snapshot,
    write_index,
    write_snapshot,
)

logger = logging.getLogger(__name__)

METADATA_KEY = "pipeline_status"

# Tag that Dagster sets on runs for a single partition
PARTITION_TAG = "dagster/partition"

# Maximum number of failed partitions per pipeline for which the snapshot includes the error, to bound refresh cost
MAX_FAILURE_DETAILS = 500

# Run update times may be stored truncated to whole seconds, so runs updated up to this long before a snapshot was
# built still cause a refresh, to avoid missing a run. A run in the overlap causes at most one extra refresh.
RUN_UPDATE_OVERLAP = datetime.timedelta(seconds=2)

# The sensor starts no more rebuilds after this long, so an evaluation stays inside Dagster's default 60 second sensor
# timeout as long as one rebuild takes less than 30 seconds. Snapshots that weren't rebuilt are due at the next one.
REFRESH_TIME_BUDGET = datetime.timedelta(seconds=30)


@dataclass(frozen=True)
class MonitoredPipeline:
    """
    A partitioned pipeline, defined by its terminal asset, whose status can be monitored.
    """

    terminal_asset_key: AssetKey
    label: str
    partitions_def: PartitionsDefinition
    asset_keys: list[AssetKey]
    dependencies: dict[str, list[str]] = field(repr=False)
    group_label: str | None = None
    group_separator: str | None = None

    @property
    def slug(self) -> str:
        """
        Return an identifier for the pipeline that is safe to use in a url.
        """
        return "__".join(self.terminal_asset_key.path)

    @property
    def terminal_asset(self) -> str:
        """
        Return the user string for the terminal asset key, e.g. `imported_baseline`.
        """
        return self.terminal_asset_key.to_user_string()

    def get_group(self, partition_key: str) -> str:
        """
        Return the group for a partition key, or an empty string if the pipeline does not group partitions.
        """
        if not self.group_separator or self.group_separator not in partition_key:
            return ""
        return partition_key.split(self.group_separator)[0]

    def get_partition_keys(self, instance: DagsterInstance) -> list[str]:
        """
        Return all the partition keys for the pipeline, for both dynamic and static or time window partitions.
        """
        return sorted(self.partitions_def.get_partition_keys(dynamic_partitions_store=instance))


def get_upstream_asset_keys(asset_graph: BaseAssetGraph, terminal_asset_key: AssetKey) -> list[AssetKey]:
    """
    Return the terminal asset and all its upstream assets that share its partitions definition, in dependency order.

    The search stops at assets with a different partitions definition, so unpartitioned metadata assets, and assets
    upstream of them, are excluded.
    """
    partitions_def = asset_graph.get(terminal_asset_key).partitions_def
    upstream = {terminal_asset_key}
    pending = [terminal_asset_key]
    while pending:
        for parent_key in asset_graph.get(pending.pop()).parent_keys:
            if parent_key not in upstream and asset_graph.get(parent_key).partitions_def == partitions_def:
                upstream.add(parent_key)
                pending.append(parent_key)
    return [asset_key for asset_key in asset_graph.toposorted_asset_keys if asset_key in upstream]


def get_dependencies(asset_graph: BaseAssetGraph, asset_keys: Iterable[AssetKey]) -> dict[str, list[str]]:
    """
    Return the parents of each asset in `asset_keys`, restricted to parents that are also in `asset_keys`.

    Keys and values are user strings, e.g. `corrected_files`. The keys are in the same order as `asset_keys`, so
    they are in dependency order when `asset_keys` is.
    """
    asset_keys = list(asset_keys)
    return {
        asset_key.to_user_string(): [
            parent_key.to_user_string()
            for parent_key in asset_keys
            if parent_key in asset_graph.get(asset_key).parent_keys
        ]
        for asset_key in asset_keys
    }


def get_monitored_pipeline(asset_graph: BaseAssetGraph, terminal_asset_key: AssetKey) -> MonitoredPipeline:
    """
    Return the monitored pipeline for a terminal asset, using the `pipeline_status` metadata on the asset.
    """
    asset_node = asset_graph.get(terminal_asset_key)
    if asset_node.partitions_def is None:
        raise ValueError(f"Asset {terminal_asset_key.to_user_string()} must be partitioned to monitor its status")
    config = asset_node.metadata.get(METADATA_KEY) or {}
    # Metadata may be normalized to a JsonMetadataValue, depending on how the asset was defined
    config = getattr(config, "value", config)
    asset_keys = get_upstream_asset_keys(asset_graph, terminal_asset_key)
    return MonitoredPipeline(
        terminal_asset_key=terminal_asset_key,
        label=config.get("label", terminal_asset_key.to_user_string()),
        partitions_def=asset_node.partitions_def,
        asset_keys=asset_keys,
        dependencies=get_dependencies(asset_graph, asset_keys),
        group_label=config.get("group_label"),
        group_separator=config.get("group_separator"),
    )


def get_monitored_pipelines(asset_graph: BaseAssetGraph) -> list[MonitoredPipeline]:
    """
    Return the monitored pipelines for all the assets with `pipeline_status` metadata, ordered by label, ignoring case.
    """
    pipelines = [
        get_monitored_pipeline(asset_graph, asset_key)
        for asset_key in asset_graph.toposorted_asset_keys
        if METADATA_KEY in asset_graph.get(asset_key).metadata
    ]
    return sorted(pipelines, key=lambda pipeline: pipeline.label.casefold())


def get_asset_statuses(
    instance: DagsterInstance, pipeline: MonitoredPipeline, partition_keys: list[str]
) -> dict[str, dict[str, AssetStatus]]:
    """
    Return the latest status of every asset in the pipeline for each partition, by asset and then by partition.

    Dagster keeps a status cache for each asset, so this is one query per asset rather than per asset partition.
    """
    statuses = {}
    for asset_key in pipeline.asset_keys:
        asset_statuses = instance.get_status_by_partition(asset_key, partition_keys, pipeline.partitions_def) or {}
        statuses[asset_key.to_user_string()] = {
            partition_key: (
                AssetStatus[asset_statuses[partition_key].value]
                if asset_statuses.get(partition_key)
                else AssetStatus.MISSING
            )
            for partition_key in partition_keys
        }
    return statuses


def get_root_failures(statuses: dict[str, AssetStatus], dependencies: dict[str, list[str]]) -> list[str]:
    """
    Return the failed assets for a single partition that don't have a failed parent, in dependency order.

    These are the assets where the pipeline actually failed, rather than ones that failed because an upstream
    asset failed.
    """
    return [
        asset_key
        for asset_key, parents in dependencies.items()
        if statuses.get(asset_key) == AssetStatus.FAILED
        and not any(statuses.get(parent) == AssetStatus.FAILED for parent in parents)
    ]


def get_partition_status(statuses: dict[str, AssetStatus], terminal_asset: str) -> PartitionStatus:
    """
    Return the overall status of a single partition from the statuses of the assets in the pipeline.
    """
    values = set(statuses.values())
    if AssetStatus.IN_PROGRESS in values:
        return PartitionStatus.IN_PROGRESS
    if AssetStatus.FAILED in values:
        return PartitionStatus.FAILED
    if statuses.get(terminal_asset) == AssetStatus.MATERIALIZED:
        return PartitionStatus.COMPLETE
    if values <= {AssetStatus.MISSING}:
        return PartitionStatus.NOT_STARTED
    return PartitionStatus.INCOMPLETE


def to_iso(timestamp: float | None) -> str | None:
    """
    Return a Unix timestamp from Dagster as an ISO 8601 string in UTC, or None.
    """
    return datetime.datetime.fromtimestamp(timestamp, tz=datetime.timezone.utc).isoformat() if timestamp else None


def get_run_details(record: RunRecord) -> dict:
    """
    Return the dashboard details for a run record.
    """
    run = record.dagster_run
    return {
        "run_id": run.run_id,
        "status": run.status.value,
        "job_name": run.job_name,
        "partition_key": run.tags.get(PARTITION_TAG),
        "start_time": to_iso(record.start_time),
        "end_time": to_iso(record.end_time),
    }


def get_latest_run(instance: DagsterInstance, asset_keys: Iterable[AssetKey]) -> dict | None:
    """
    Return the run that most recently started to materialize any of the assets, for any partition.
    """
    planned = [instance.get_latest_planned_materialization_info(asset_key) for asset_key in asset_keys]
    planned = [info for info in planned if info]
    if not planned:
        return None
    latest = max(planned, key=lambda info: info.storage_id)
    records = instance.get_run_records(RunsFilter(run_ids=[latest.run_id]))
    return get_run_details(records[0]) if records else None


def get_last_materialization(instance: DagsterInstance, asset_key: AssetKey) -> dict | None:
    """
    Return the most recent materialization of an asset, for any partition.
    """
    records = instance.fetch_materializations(AssetRecordsFilter(asset_key=asset_key), limit=1).records
    if not records:
        return None
    return {
        "timestamp": to_iso(records[0].timestamp),
        "run_id": records[0].run_id,
        "partition_key": records[0].partition_key,
    }


def get_runs_updated_since(instance: DagsterInstance, updated_after: datetime.datetime) -> list[RunRecord]:
    """
    Return the records of the runs that were created, or changed status, after a datetime.
    """
    # Dagster drops the time zone from `updated_after` without converting it, so it must be in UTC
    return instance.get_run_records(RunsFilter(updated_after=updated_after.astimezone(datetime.timezone.utc)))


def get_step_key(asset_key: str) -> str:
    """
    Return the step key that materializes an asset, e.g. `daily__loaded` for `daily/loaded`.
    """
    return AssetKey.from_user_string(asset_key).to_python_identifier()


def get_error_message(error: SerializableErrorInfo) -> str:
    """
    Return the message of the innermost cause of an error, without the module path of the exception class.

    Dagster wraps exceptions raised by asset code in a generic "Error occurred while executing op" error, so the
    innermost cause is the useful one.
    """
    while error.cause:
        error = error.cause
    return re.sub(r"^(?:\w+\.)+(?=\w+:)", "", error.message.strip())


def get_run_errors(instance: DagsterInstance, run_id: str) -> dict[str | None, str]:
    """
    Return the error messages from a run, by step key, with the error for the run itself, if any, under None.

    Runs that fail without a step failure, e.g. because they timed out or the run worker was lost, only have a
    run-level error.
    """
    errors = {}
    records = instance.get_records_for_run(
        run_id, of_type={DagsterEventType.STEP_FAILURE, DagsterEventType.RUN_FAILURE}
    ).records
    for record in records:
        event = record.event_log_entry.dagster_event
        if event is None:
            continue
        if event.event_type == DagsterEventType.STEP_FAILURE:
            error = event.step_failure_data.error if event.step_failure_data else None
            if error:
                errors[event.step_key] = get_error_message(error)
        else:
            error = getattr(event.event_specific_data, "error", None)
            errors[None] = get_error_message(error) if error else (event.message or record.event_log_entry.message)
    return errors


def get_failure_details(
    instance: DagsterInstance, partition_key: str, root_failures: list[str], run_errors: dict[str, dict]
) -> tuple[str | None, str | None]:
    """
    Return the run id and error message for the first root failure of a partition that has a run.

    The run is the latest run that attempted to materialize the root failure, so it contains the failure.
    `run_errors` caches the errors for each run, because one run can contain the failures for several partitions.
    """
    for asset_key in root_failures:
        planned = instance.get_latest_planned_materialization_info(AssetKey.from_user_string(asset_key), partition_key)
        if not planned:
            continue
        if planned.run_id not in run_errors:
            run_errors[planned.run_id] = get_run_errors(instance, planned.run_id)
        errors = run_errors[planned.run_id]
        return planned.run_id, errors.get(get_step_key(asset_key)) or errors.get(None)
    return None, None


def build_snapshot(instance: DagsterInstance, pipeline: MonitoredPipeline) -> dict:
    """
    Return a snapshot of the current status of every asset in the pipeline for every partition.

    The snapshot is a plain JSON-compatible dict, in the format described in `viz.snapshots`. Only the first
    `MAX_FAILURE_DETAILS` failed partitions include their error, to bound the cost of building the snapshot.
    """
    updated = datetime.datetime.now(datetime.timezone.utc)
    partition_keys = pipeline.get_partition_keys(instance)
    asset_statuses = get_asset_statuses(instance, pipeline, partition_keys)
    assets = list(pipeline.dependencies)
    partitions = []
    run_errors = {}
    failure_details_count = 0
    for partition_key in partition_keys:
        statuses = {asset_key: asset_statuses[asset_key][partition_key] for asset_key in assets}
        status = get_partition_status(statuses, pipeline.terminal_asset)
        root_failures = get_root_failures(statuses, pipeline.dependencies)
        run_id, error = None, None
        if status == PartitionStatus.FAILED and failure_details_count < MAX_FAILURE_DETAILS:
            run_id, error = get_failure_details(instance, partition_key, root_failures, run_errors)
            failure_details_count += 1
        partitions.append(
            {
                "key": partition_key,
                "group": pipeline.get_group(partition_key),
                "status": str(status),
                "asset_statuses": [str(statuses[asset_key]) for asset_key in assets],
                "root_failures": root_failures,
                "error": error,
                "run_id": run_id,
            }
        )
    return {
        "slug": pipeline.slug,
        "label": pipeline.label,
        "terminal_asset": pipeline.terminal_asset,
        "group_label": pipeline.group_label,
        "updated": updated.isoformat(),
        "assets": assets,
        "dependencies": pipeline.dependencies,
        "latest_run": get_latest_run(instance, pipeline.asset_keys),
        "last_materialization": get_last_materialization(instance, pipeline.terminal_asset_key),
        "partitions": partitions,
    }


def get_overview(snapshot: dict) -> dict:
    """
    Return the summary of a snapshot for the overview of every pipeline.
    """
    status_counts = {str(status): 0 for status in PartitionStatus}
    for partition in snapshot["partitions"]:
        status_counts[partition["status"]] += 1
    return {
        "slug": snapshot["slug"],
        "label": snapshot["label"],
        "terminal_asset": snapshot["terminal_asset"],
        "asset_count": len(snapshot["assets"]),
        "partition_count": len(snapshot["partitions"]),
        "status_counts": status_counts,
        "latest_run": snapshot["latest_run"],
        "last_materialization": snapshot["last_materialization"],
        "updated": snapshot["updated"],
    }


def get_pipelines_to_refresh(
    instance: DagsterInstance, pipelines: list[MonitoredPipeline], now: datetime.datetime
) -> dict[str, str]:
    """
    Return the reason to refresh each pipeline whose snapshot needs rebuilding, by slug, missing and oldest first.

    A snapshot is rebuilt if it doesn't exist, if it is older than `MAX_SNAPSHOT_AGE`, if the pipeline's assets,
    label or grouping have changed, if partitions have been added or deleted, e.g. by `bss_instance_sensor`, or if a
    run that could have materialized one of its assets started or finished after the snapshot was built, less
    `RUN_UPDATE_OVERLAP`. Runs without an asset selection, e.g. runs of a whole job, are treated as affecting every
    pipeline. Each check is cheap, so the sensor runs them at every evaluation.
    """
    index = get_index() or {}
    overviews = {overview["slug"] for overview in index.get("pipelines", [])}
    snapshots = {pipeline.slug: get_snapshot(pipeline.slug) for pipeline in pipelines}
    updated = {
        slug: datetime.datetime.fromisoformat(snapshot["updated"])
        for slug, snapshot in snapshots.items()
        if snapshot and slug in overviews
    }
    runs = get_runs_updated_since(instance, min(updated.values()) - RUN_UPDATE_OVERLAP) if updated else []
    reasons = {}
    # Missing snapshots first, then the oldest, so the time budget goes to the pipelines that have waited longest
    for pipeline in sorted(
        pipelines, key=lambda pipeline: (pipeline.slug in updated, updated.get(pipeline.slug, now))
    ):
        slug, snapshot = pipeline.slug, snapshots[pipeline.slug]
        if slug not in updated:
            reasons[slug] = "no snapshot"
        elif now - updated[slug] > MAX_SNAPSHOT_AGE:
            reasons[slug] = "snapshot expired"
        elif (snapshot["label"], snapshot["group_label"], snapshot["dependencies"]) != (
            pipeline.label,
            pipeline.group_label,
            pipeline.dependencies,
        ):
            reasons[slug] = "pipeline changed"
        elif [partition["key"] for partition in snapshot["partitions"]] != pipeline.get_partition_keys(instance):
            reasons[slug] = "partitions changed"
        else:
            asset_keys = set(pipeline.asset_keys)
            changed_runs = [
                record
                for record in runs
                if record.update_timestamp > updated[slug] - RUN_UPDATE_OVERLAP
                and (not record.dagster_run.asset_selection or record.dagster_run.asset_selection & asset_keys)
            ]
            if changed_runs:
                reasons[slug] = f"{len(changed_runs)} run(s) updated"
    return reasons


def refresh_snapshots(
    instance: DagsterInstance,
    pipelines: list[MonitoredPipeline],
    slugs: Iterable[str] | None = None,
    time_budget: datetime.timedelta | None = None,
) -> tuple[dict, list[str]]:
    """
    Rebuild and cache the snapshots for the pipelines in `slugs`, in that order, or all pipelines, and update the index.

    Return the index and the slugs of the pipelines that were refreshed. No rebuild starts after `time_budget`, except
    the first. The index records when the snapshots were last checked, so it is written even if nothing is rebuilt.

    A pipeline that fails to refresh keeps its previous snapshot, so one broken pipeline doesn't blank the dashboard,
    and the error is recorded in the index. Pipelines that are no longer monitored, or whose snapshot has expired
    from the cache, are dropped from the index.
    """
    pipelines_by_slug = {pipeline.slug: pipeline for pipeline in pipelines}
    previous = get_index() or {}
    overviews = {overview["slug"]: overview for overview in previous.get("pipelines", [])}
    errors = {slug: error for slug, error in previous.get("errors", {}).items() if slug in pipelines_by_slug}
    refreshed = []
    start = time.monotonic()
    for slug in pipelines_by_slug if slugs is None else slugs:
        if refreshed and time_budget is not None and time.monotonic() - start > time_budget.total_seconds():
            break
        refreshed.append(slug)
        try:
            snapshot = build_snapshot(instance, pipelines_by_slug[slug])
        except Exception as e:
            logger.exception("Failed to refresh the status snapshot for pipeline %s", slug)
            errors[slug] = f"{type(e).__name__}: {e}"
            continue
        errors.pop(slug, None)
        write_snapshot(snapshot)
        overviews[slug] = get_overview(snapshot)
    index = {
        "updated": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "pipelines": [
            overviews[pipeline.slug]
            for pipeline in pipelines
            if pipeline.slug in overviews and get_snapshot(pipeline.slug) is not None
        ],
        "errors": errors,
    }
    write_index(index)
    return index, refreshed
