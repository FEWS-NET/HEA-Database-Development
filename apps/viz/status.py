"""
Status reporting for partitioned Dagster pipelines.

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

This module depends on the Dagster library and pandas, but not on Django or on the `pipelines` code location, so
the web application can import it without loading the Dagster definitions. The `pipeline_status_sensor` in the code
location builds a `PipelineSnapshot` for each pipeline, and the views read the snapshots from the cache.
"""

import datetime
import os
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from enum import StrEnum
from urllib.parse import quote, urlencode

import pandas as pd
from dagster import (
    AssetKey,
    AssetRecordsFilter,
    DagsterEventType,
    DagsterInstance,
    DagsterRun,
    PartitionsDefinition,
    RunRecord,
    RunsFilter,
)
from dagster._core.definitions.assets.graph.base_asset_graph import BaseAssetGraph
from dagster._utils.error import SerializableErrorInfo

METADATA_KEY = "pipeline_status"

# Tag that Dagster sets on runs for a single partition
PARTITION_TAG = "dagster/partition"

# Tag that the pipeline_status_sensor sets on runs launched from the dashboard, with the user who asked for the run
REQUESTED_BY_TAG = "hea/requested_by"

# Maximum number of failed partitions per pipeline for which the snapshot includes the error, to bound refresh cost
MAX_FAILURE_DETAILS = 500


class AssetStatus(StrEnum):
    """
    Status of a single asset partition, matching the statuses shown in the Dagster UI.
    """

    MATERIALIZED = "Materialized"
    FAILED = "Failed"
    IN_PROGRESS = "In Progress"
    MISSING = "Missing"


class PartitionStatus(StrEnum):
    """
    Overall status of a partition across all the assets in the pipeline.
    """

    COMPLETE = "Complete"
    FAILED = "Failed"
    IN_PROGRESS = "In Progress"
    INCOMPLETE = "Incomplete"
    NOT_STARTED = "Not Started"


# Colors from the Dagster UI light theme (accent-green, accent-red, accent-blue and core-gray200)
STATUS_COLORS = {
    AssetStatus.MATERIALIZED: "#2ECC81",
    AssetStatus.FAILED: "#C72A1C",
    AssetStatus.IN_PROGRESS: "#4F43DD",
    AssetStatus.MISSING: "#C2C7D0",
}

PARTITION_STATUS_COLORS = {
    PartitionStatus.COMPLETE: STATUS_COLORS[AssetStatus.MATERIALIZED],
    PartitionStatus.FAILED: STATUS_COLORS[AssetStatus.FAILED],
    PartitionStatus.IN_PROGRESS: STATUS_COLORS[AssetStatus.IN_PROGRESS],
    PartitionStatus.INCOMPLETE: "#F2A93B",
    PartitionStatus.NOT_STARTED: STATUS_COLORS[AssetStatus.MISSING],
}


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
        Return an identifier for the pipeline that is safe to use as a single url path segment.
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


@dataclass(frozen=True)
class RunInfo:
    """
    The details of a Dagster run that are shown on the dashboard.
    """

    run_id: str
    status: str
    job_name: str
    partition_key: str | None
    start_time: datetime.datetime | None
    end_time: datetime.datetime | None

    @property
    def url(self) -> str:
        """
        Return the url for the run in the Dagster UI.
        """
        return get_dagster_run_url(self.run_id)

    @property
    def is_finished(self) -> bool:
        """
        Return True if the run has finished, successfully or not.
        """
        return self.status in ("SUCCESS", "FAILURE", "CANCELED")


@dataclass(frozen=True)
class MaterializationInfo:
    """
    The details of an asset materialization that are shown on the dashboard.
    """

    timestamp: datetime.datetime
    run_id: str
    partition_key: str | None

    @property
    def run_url(self) -> str:
        """
        Return the url for the run that created the materialization in the Dagster UI.
        """
        return get_dagster_run_url(self.run_id)


@dataclass(frozen=True)
class FailureInfo:
    """
    The innermost error from a failed step or run, which is usually the exception raised by the asset code.
    """

    message: str
    stack: str = ""


@dataclass(frozen=True)
class PipelineOverview:
    """
    A summary of a pipeline snapshot, for the list of pipelines.
    """

    slug: str
    label: str
    terminal_asset: str
    asset_count: int
    partition_count: int
    status_counts: dict[str, int]
    latest_run: RunInfo | None
    last_materialization: MaterializationInfo | None
    updated: datetime.datetime

    @property
    def failed_count(self) -> int:
        """
        Return the number of failed partitions.
        """
        return self.status_counts.get(PartitionStatus.FAILED, 0)

    @property
    def percent_complete(self) -> float:
        """
        Return the percentage of partitions that are complete.
        """
        if not self.partition_count:
            return 0.0
        return 100 * self.status_counts.get(PartitionStatus.COMPLETE, 0) / self.partition_count

    @property
    def status_bar(self) -> list[dict]:
        """
        Return the segments of a stacked bar showing the share of partitions in each status.
        """
        return [
            {
                "status": str(status),
                "count": self.status_counts.get(status, 0),
                "percent": 100 * self.status_counts.get(status, 0) / self.partition_count,
                "color": PARTITION_STATUS_COLORS[status],
            }
            for status in PartitionStatus
            if self.partition_count and self.status_counts.get(status, 0)
        ]


@dataclass(frozen=True, eq=False)
class PipelineSnapshot:
    """
    The status of every asset in a pipeline for every partition, at a point in time.

    Snapshots contain plain data only, without the `PartitionsDefinition`, so that they can be cached and read by
    the web application without importing the pipeline code.
    """

    slug: str
    label: str
    terminal_asset: str
    asset_keys: list[str]
    dependencies: dict[str, list[str]]
    group_label: str | None
    status_df: pd.DataFrame = field(repr=False)
    summary_df: pd.DataFrame = field(repr=False)
    latest_run: RunInfo | None
    last_materialization: MaterializationInfo | None
    updated: datetime.datetime

    @property
    def status_counts(self) -> dict[str, int]:
        """
        Return the number of partitions in each status.
        """
        counts = self.summary_df["status"].value_counts()
        return {str(status): int(counts.get(status, 0)) for status in PartitionStatus}

    @property
    def overview(self) -> PipelineOverview:
        """
        Return the summary of the snapshot for the list of pipelines.
        """
        return PipelineOverview(
            slug=self.slug,
            label=self.label,
            terminal_asset=self.terminal_asset,
            asset_count=len(self.asset_keys),
            partition_count=len(self.summary_df),
            status_counts=self.status_counts,
            latest_run=self.latest_run,
            last_materialization=self.last_materialization,
            updated=self.updated,
        )

    def get_partition_statuses(self, partition_key: str) -> dict[str, AssetStatus]:
        """
        Return the status of each asset for a partition, in dependency order, or an empty dict if it doesn't exist.
        """
        partition_df = self.status_df[self.status_df["partition_key"] == partition_key]
        statuses = dict(zip(partition_df["asset_key"], partition_df["status"]))
        return {asset_key: statuses[asset_key] for asset_key in self.asset_keys if asset_key in statuses}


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

    Keys and values are user strings, e.g. `corrected_files`, to match the status DataFrame. The keys are in the same
    order as `asset_keys`, so they are in dependency order when `asset_keys` is.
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


def get_asset_status_dataframe(
    instance: DagsterInstance, pipeline: MonitoredPipeline, partition_keys: list[str] | None = None
) -> pd.DataFrame:
    """
    Return a DataFrame with one row per partition and asset, containing the latest status of that asset partition.

    Includes all the partitions for the pipeline unless a list of `partition_keys` is supplied.
    Columns are `partition_key`, `group`, `asset_key` and `status`.
    """
    if partition_keys is None:
        partition_keys = pipeline.get_partition_keys(instance)
    rows = []
    for asset_key in pipeline.asset_keys:
        statuses = instance.get_status_by_partition(asset_key, partition_keys, pipeline.partitions_def) or {}
        for partition_key in partition_keys:
            status = statuses.get(partition_key)
            rows.append(
                {
                    "partition_key": partition_key,
                    "group": pipeline.get_group(partition_key),
                    "asset_key": asset_key.to_user_string(),
                    "status": AssetStatus[status.value] if status else AssetStatus.MISSING,
                }
            )
    return pd.DataFrame(rows, columns=["partition_key", "group", "asset_key", "status"])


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


def get_partition_summary_dataframe(status_df: pd.DataFrame, pipeline: MonitoredPipeline) -> pd.DataFrame:
    """
    Return a DataFrame with one row per partition summarizing the status of the pipeline for that partition.

    Columns are `partition_key`, `group`, `status`, `root_failures` and `materialized_count`.
    """
    rows = []
    for (partition_key, group), partition_df in status_df.groupby(["partition_key", "group"], sort=True):
        statuses = dict(zip(partition_df["asset_key"], partition_df["status"]))
        rows.append(
            {
                "partition_key": partition_key,
                "group": group,
                "status": get_partition_status(statuses, pipeline.terminal_asset),
                "root_failures": get_root_failures(statuses, pipeline.dependencies),
                "materialized_count": sum(status == AssetStatus.MATERIALIZED for status in statuses.values()),
            }
        )
    return pd.DataFrame(rows, columns=["partition_key", "group", "status", "root_failures", "materialized_count"])


def get_assets_to_launch(statuses: dict[str, AssetStatus], dependencies: dict[str, list[str]]) -> list[str]:
    """
    Return the assets to materialize to complete a partition, in dependency order.

    These are the assets that are not materialized, plus every asset downstream of them, so that no asset is left
    built from out-of-date inputs. `dependencies` must be in dependency order.
    """
    selected = set()
    for asset_key, parents in dependencies.items():
        if statuses.get(asset_key) != AssetStatus.MATERIALIZED or any(parent in selected for parent in parents):
            selected.add(asset_key)
    return [asset_key for asset_key in dependencies if asset_key in selected]


def to_datetime(timestamp: float | None) -> datetime.datetime | None:
    """
    Return a timezone-aware datetime for a Unix timestamp from Dagster, or None.
    """
    return datetime.datetime.fromtimestamp(timestamp, tz=datetime.timezone.utc) if timestamp else None


def get_run_info(record: RunRecord) -> RunInfo:
    """
    Return the dashboard details for a run record.
    """
    run = record.dagster_run
    return RunInfo(
        run_id=run.run_id,
        status=run.status.value,
        job_name=run.job_name,
        partition_key=run.tags.get(PARTITION_TAG),
        start_time=to_datetime(record.start_time),
        end_time=to_datetime(record.end_time),
    )


def get_run_infos(instance: DagsterInstance, run_ids: Iterable[str | None]) -> dict[str, RunInfo]:
    """
    Return the dashboard details for each run, by run id, ignoring empty run ids and runs that no longer exist.
    """
    run_ids = sorted({run_id for run_id in run_ids if run_id})
    if not run_ids:
        return {}
    return {
        record.dagster_run.run_id: get_run_info(record)
        for record in instance.get_run_records(RunsFilter(run_ids=run_ids))
    }


def get_partition_runs(instance: DagsterInstance, partition_key: str, limit: int = 10) -> list[RunInfo]:
    """
    Return the most recent runs for a partition, newest first.
    """
    records = instance.get_run_records(RunsFilter(tags={PARTITION_TAG: partition_key}), limit=limit)
    return [get_run_info(record) for record in records]


def get_runs_updated_since(instance: DagsterInstance, updated_after: datetime.datetime) -> list[DagsterRun]:
    """
    Return the runs that were created, or changed status, after a UTC datetime.
    """
    records = instance.get_run_records(RunsFilter(updated_after=updated_after.astimezone(datetime.timezone.utc)))
    return [record.dagster_run for record in records]


def get_latest_run(instance: DagsterInstance, asset_keys: Iterable[AssetKey]) -> RunInfo | None:
    """
    Return the run that most recently started to materialize any of the assets, for any partition.
    """
    planned = [instance.get_latest_planned_materialization_info(asset_key) for asset_key in asset_keys]
    planned = [info for info in planned if info]
    if not planned:
        return None
    latest = max(planned, key=lambda info: info.storage_id)
    return get_run_infos(instance, [latest.run_id]).get(latest.run_id)


def get_last_materialization(instance: DagsterInstance, asset_key: AssetKey) -> MaterializationInfo | None:
    """
    Return the most recent materialization of an asset, for any partition.
    """
    records = instance.fetch_materializations(AssetRecordsFilter(asset_key=asset_key), limit=1).records
    if not records:
        return None
    return MaterializationInfo(
        timestamp=to_datetime(records[0].timestamp),
        run_id=records[0].run_id,
        partition_key=records[0].partition_key,
    )


def get_step_key(asset_key: str) -> str:
    """
    Return the step key that materializes an asset, e.g. `daily__loaded` for `daily/loaded`.
    """
    return AssetKey.from_user_string(asset_key).to_python_identifier()


def get_failure_info(error: SerializableErrorInfo) -> FailureInfo:
    """
    Return the innermost cause of an error, without the module path of the exception class.

    Dagster wraps exceptions raised by asset code in a generic "Error occurred while executing op" error, so the
    innermost cause is the useful one.
    """
    while error.cause:
        error = error.cause
    message = re.sub(r"^(?:\w+\.)+(?=\w+:)", "", error.message.strip())
    return FailureInfo(message=message, stack="".join(error.stack))


def get_run_failures(instance: DagsterInstance, run_id: str) -> dict[str | None, FailureInfo]:
    """
    Return the errors from a run, by step key, with the error for the run itself, if any, under None.

    Runs that fail without a step failure, e.g. because they timed out or the run worker was lost, only have a
    run-level error.
    """
    failures = {}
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
                failures[event.step_key] = get_failure_info(error)
        else:
            error = getattr(event.event_specific_data, "error", None)
            failures[None] = (
                get_failure_info(error)
                if error
                else FailureInfo(message=event.message or record.event_log_entry.message)
            )
    return failures


def get_asset_failure(failures: dict[str | None, FailureInfo], asset_key: str) -> FailureInfo | None:
    """
    Return the error for an asset from the errors for a run, falling back to the run-level error.
    """
    return failures.get(get_step_key(asset_key)) or failures.get(None)


def add_failure_details(
    instance: DagsterInstance, summary_df: pd.DataFrame, limit: int = MAX_FAILURE_DETAILS
) -> pd.DataFrame:
    """
    Return a copy of the partition summary with the `run_id` and `error` of the first root failure of each partition.

    The run is the latest run that attempted to materialize the root failure, so it contains the failure.
    Only the first `limit` failed partitions are included, to bound the cost of building the snapshot.
    """
    summary_df = summary_df.copy()
    summary_df["run_id"] = None
    summary_df["error"] = None
    run_failures = {}
    failed_df = summary_df[summary_df["status"] == PartitionStatus.FAILED].head(limit)
    for index, row in failed_df.iterrows():
        for asset_key in row["root_failures"]:
            planned = instance.get_latest_planned_materialization_info(
                AssetKey.from_user_string(asset_key), row["partition_key"]
            )
            if not planned:
                continue
            if planned.run_id not in run_failures:
                run_failures[planned.run_id] = get_run_failures(instance, planned.run_id)
            failure = get_asset_failure(run_failures[planned.run_id], asset_key)
            summary_df.at[index, "run_id"] = planned.run_id
            summary_df.at[index, "error"] = failure.message if failure else None
            break
    return summary_df


def build_snapshot(instance: DagsterInstance, pipeline: MonitoredPipeline) -> PipelineSnapshot:
    """
    Return a snapshot of the current status of every asset in the pipeline for every partition.
    """
    updated = datetime.datetime.now(datetime.timezone.utc)
    status_df = get_asset_status_dataframe(instance, pipeline)
    summary_df = add_failure_details(instance, get_partition_summary_dataframe(status_df, pipeline))
    return PipelineSnapshot(
        slug=pipeline.slug,
        label=pipeline.label,
        terminal_asset=pipeline.terminal_asset,
        asset_keys=list(pipeline.dependencies),
        dependencies=pipeline.dependencies,
        group_label=pipeline.group_label,
        status_df=status_df,
        summary_df=summary_df,
        latest_run=get_latest_run(instance, pipeline.asset_keys),
        last_materialization=get_last_materialization(instance, pipeline.terminal_asset_key),
        updated=updated,
    )


def get_asset_partition_details(
    instance: DagsterInstance, asset_keys: Iterable[str], partition_key: str
) -> dict[str, dict]:
    """
    Return the latest materialization, latest run and any error for each asset for a single partition.

    The latest planned run is the run that most recently attempted the asset, so for a failed asset it is the run
    that contains the failure. Each run is returned as a `RunInfo`, so that its current status is available.
    """
    details = {}
    for asset_key in asset_keys:
        key = AssetKey.from_user_string(asset_key)
        records = instance.fetch_materializations(
            AssetRecordsFilter(asset_key=key, asset_partitions=[partition_key]), limit=1
        ).records
        planned = instance.get_latest_planned_materialization_info(key, partition_key)
        details[asset_key] = {
            "last_materialized": to_datetime(records[0].timestamp) if records else None,
            "last_materialized_run_id": records[0].run_id if records else None,
            "latest_run_id": planned.run_id if planned else None,
        }
    runs = get_run_infos(
        instance, [run_id for asset in details.values() for run_id in asset.values() if isinstance(run_id, str)]
    )
    run_failures = {}
    for asset_key, asset in details.items():
        asset["latest_run"] = runs.get(asset["latest_run_id"])
        asset["failure"] = None
        latest_run = asset["latest_run"]
        if (
            latest_run
            and latest_run.status == "FAILURE"
            and asset["latest_run_id"] != asset["last_materialized_run_id"]
        ):
            if latest_run.run_id not in run_failures:
                run_failures[latest_run.run_id] = get_run_failures(instance, latest_run.run_id)
            asset["failure"] = get_asset_failure(run_failures[latest_run.run_id], asset_key)
    return details


def get_dagster_url(path: str) -> str:
    """
    Return the url for a page in the Dagster UI, served through the Django proxy.
    """
    return f"/{os.environ.get('DAGSTER_WEBSERVER_PREFIX', 'pipelines')}/{path}"


def get_dagster_asset_url(asset_key: str, **params: str) -> str:
    """
    Return the url for an asset in the Dagster UI, with optional query parameters such as `view=lineage`.

    `asset_key` is a user string, so prefixed asset keys like `drc_price/normalized` keep their `/` separators.
    """
    url = get_dagster_url(f"assets/{quote(asset_key, safe='/')}")
    return f"{url}?{urlencode(params, quote_via=quote, safe='')}" if params else url


def get_dagster_asset_partition_url(asset_key: str, partition_key: str) -> str:
    """
    Return the url for the partitions view of an asset in the Dagster UI, with the partition selected.
    """
    return get_dagster_asset_url(asset_key, view="partitions", partition=partition_key)


def get_dagster_run_url(run_id: str) -> str:
    """
    Return the url for a run in the Dagster UI.
    """
    return get_dagster_url(f"runs/{run_id}")


def get_dagster_partition_runs_url(partition_key: str) -> str:
    """
    Return the url for the Dagster UI runs list, filtered to the runs for a partition.
    """
    return get_dagster_url(f"runs?{urlencode({'q[]': f'tag:{PARTITION_TAG}={partition_key}'}, quote_via=quote)}")
