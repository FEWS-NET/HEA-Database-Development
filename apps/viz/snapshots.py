"""
Cached snapshots of the status of the monitored Dagster pipelines.

The `pipeline_status_sensor` in the Dagster code location builds the snapshots and writes them to the Django cache,
and the pipeline status views read them, so that no web request has to load the Dagster definitions or read the
status of every asset partition. The cache holds:

- `pipeline_status:v<CACHE_VERSION>:index`: a `PipelineIndex` with an overview of every pipeline.
- `pipeline_status:v<CACHE_VERSION>:<slug>`: a `PipelineSnapshot` for each pipeline.
- `pipeline_status:v<CACHE_VERSION>:refresh_requested`: the time a user asked for a refresh, until the sensor does it.
- `pipeline_status:v<CACHE_VERSION>:launch_requests`: the runs users asked for, until the sensor launches them.

Increment `CACHE_VERSION` whenever the snapshot classes change, so that old pickles are ignored.
"""

import datetime
import logging
from collections.abc import Iterable
from dataclasses import dataclass, field

from dagster import AssetKey, DagsterInstance, RunRequest
from django.core.cache import cache

from .status import (
    REQUESTED_BY_TAG,
    MonitoredPipeline,
    PartitionStatus,
    PipelineOverview,
    PipelineSnapshot,
    build_snapshot,
    get_asset_status_dataframe,
    get_assets_to_launch,
    get_partition_status,
    get_runs_updated_since,
)

logger = logging.getLogger(__name__)

CACHE_VERSION = 2
CACHE_PREFIX = f"pipeline_status:v{CACHE_VERSION}"
INDEX_KEY = f"{CACHE_PREFIX}:index"
REFRESH_REQUESTED_KEY = f"{CACHE_PREFIX}:refresh_requested"
LAUNCH_REQUESTS_KEY = f"{CACHE_PREFIX}:launch_requests"

# Snapshots outlive many missed refreshes, so the dashboard still shows the last known status if the sensor stops.
CACHE_TIMEOUT = 24 * 60 * 60

# Snapshots are rebuilt at least this often even without new runs, to pick up new or deleted partitions and runless
# asset events.
MAX_SNAPSHOT_AGE = datetime.timedelta(minutes=15)

# Run update times may be stored truncated to whole seconds, so the search for updated runs overlaps the previous
# evaluation by this much, to avoid missing a run. A run in the overlap causes at most one extra refresh.
RUN_UPDATE_OVERLAP = datetime.timedelta(seconds=2)

# Launch requests that the sensor hasn't picked up within this time are dropped, so a click can't launch a run long
# after it was made, e.g. once the daemon is restarted.
LAUNCH_REQUEST_TIMEOUT = datetime.timedelta(hours=1)

# The dashboard warns that the sensor may not be running when the snapshot is older than this.
STALE_SNAPSHOT_AGE = datetime.timedelta(minutes=45)


@dataclass(frozen=True)
class PipelineIndex:
    """
    The overview of every monitored pipeline that has a snapshot, and any errors from the last refresh.
    """

    pipelines: list[PipelineOverview]
    errors: dict[str, str] = field(default_factory=dict)
    updated: datetime.datetime | None = None

    def get(self, slug: str) -> PipelineOverview | None:
        """
        Return the overview for a pipeline, or None if it doesn't have a snapshot.
        """
        return next((pipeline for pipeline in self.pipelines if pipeline.slug == slug), None)

    @property
    def oldest_update(self) -> datetime.datetime | None:
        """
        Return the time of the oldest pipeline snapshot, which is how stale the dashboard may be.
        """
        return min((pipeline.updated for pipeline in self.pipelines), default=None)


@dataclass(frozen=True)
class LaunchRequest:
    """
    A user's request, from the dashboard, for a run to complete a partition of a pipeline.

    The assets to materialize are decided by the sensor when it launches the run, from the status at that time.
    """

    slug: str
    partition_key: str
    requested_by: str
    requested_at: datetime.datetime

    @property
    def key(self) -> tuple[str, str]:
        """
        Return the key that identifies the request, so that there is at most one request per partition.
        """
        return (self.slug, self.partition_key)

    @property
    def run_key(self) -> str:
        """
        Return the Dagster run key for the request, which stops Dagster from launching the same request twice.
        """
        return f"pipeline_status:{self.slug}:{self.partition_key}:{self.requested_at.isoformat()}"


def get_snapshot_key(slug: str) -> str:
    """
    Return the cache key for the snapshot of a pipeline.
    """
    return f"{CACHE_PREFIX}:{slug}"


def get_index() -> PipelineIndex | None:
    """
    Return the cached overview of the monitored pipelines, or None if no snapshot has been built yet.
    """
    return cache.get(INDEX_KEY)


def get_snapshot(slug: str) -> PipelineSnapshot | None:
    """
    Return the cached snapshot for a pipeline, or None if there isn't one.
    """
    return cache.get(get_snapshot_key(slug))


def request_refresh() -> None:
    """
    Ask the `pipeline_status_sensor` to rebuild every snapshot on its next evaluation.
    """
    cache.set(REFRESH_REQUESTED_KEY, datetime.datetime.now(datetime.timezone.utc), CACHE_TIMEOUT)


def get_refresh_requested() -> datetime.datetime | None:
    """
    Return when a refresh was requested, or None if there is no outstanding request.
    """
    return cache.get(REFRESH_REQUESTED_KEY)


def clear_refresh_request(started: datetime.datetime) -> None:
    """
    Clear the outstanding refresh request, unless it was made after the refresh that satisfied it started.
    """
    requested = get_refresh_requested()
    if requested and requested <= started:
        cache.delete(REFRESH_REQUESTED_KEY)


def get_launch_requests(now: datetime.datetime | None = None) -> dict[tuple[str, str], LaunchRequest]:
    """
    Return the outstanding launch requests that haven't expired, by pipeline slug and partition key.
    """
    now = now or datetime.datetime.now(datetime.timezone.utc)
    requests = cache.get(LAUNCH_REQUESTS_KEY) or {}
    return {key: request for key, request in requests.items() if now - request.requested_at <= LAUNCH_REQUEST_TIMEOUT}


def request_launch(slug: str, partition_key: str, requested_by: str) -> LaunchRequest:
    """
    Ask the `pipeline_status_sensor` to launch a run for a partition on its next evaluation.

    A new request for the same partition replaces the outstanding one, so repeated clicks launch one run.
    """
    request = LaunchRequest(
        slug=slug,
        partition_key=partition_key,
        requested_by=requested_by,
        requested_at=datetime.datetime.now(datetime.timezone.utc),
    )
    requests = get_launch_requests()
    requests[request.key] = request
    cache.set(LAUNCH_REQUESTS_KEY, requests, CACHE_TIMEOUT)
    return request


def remove_launch_requests(handled: Iterable[LaunchRequest]) -> None:
    """
    Remove the handled launch requests, and any expired ones, keeping requests that were made in the meantime.
    """
    handled = set(handled)
    requests = {key: request for key, request in get_launch_requests().items() if request not in handled}
    if requests:
        cache.set(LAUNCH_REQUESTS_KEY, requests, CACHE_TIMEOUT)
    else:
        cache.delete(LAUNCH_REQUESTS_KEY)


def get_launch_run_requests(
    instance: DagsterInstance,
    pipelines: Iterable[MonitoredPipeline],
    launchable_asset_keys: Iterable[AssetKey],
    now: datetime.datetime | None = None,
) -> tuple[list[RunRequest], list[str]]:
    """
    Return a run request for each outstanding launch request, and a message describing what happened to each one.

    Each run materializes the assets of the partition that are not materialized now, plus everything downstream of
    them. Requests for unknown pipelines or partitions, partitions that are in progress or already complete, and
    assets outside the sensor's target (`launchable_asset_keys`) are skipped. Every request is removed once handled.
    """
    pipelines = {pipeline.slug: pipeline for pipeline in pipelines}
    launchable_asset_keys = set(launchable_asset_keys)
    requests = list(get_launch_requests(now).values())
    run_requests, messages = [], []
    for request in requests:
        pipeline = pipelines.get(request.slug)
        if pipeline is None or request.partition_key not in pipeline.get_partition_keys(instance):
            messages.append(f"Ignored the request from {request.requested_by} for unknown {request.key}")
            continue
        status_df = get_asset_status_dataframe(instance, pipeline, [request.partition_key])
        statuses = dict(zip(status_df["asset_key"], status_df["status"]))
        if get_partition_status(statuses, pipeline.terminal_asset) == PartitionStatus.IN_PROGRESS:
            messages.append(f"Ignored the request from {request.requested_by}: {request.partition_key} is in progress")
            continue
        asset_keys = [AssetKey.from_user_string(key) for key in get_assets_to_launch(statuses, pipeline.dependencies)]
        if not asset_keys:
            messages.append(f"Ignored the request from {request.requested_by}: {request.partition_key} is complete")
            continue
        if not set(asset_keys) <= launchable_asset_keys:
            messages.append(f"Ignored the request for {request.key}: its assets are outside the sensor's target")
            continue
        run_requests.append(
            RunRequest(
                run_key=request.run_key,
                asset_selection=asset_keys,
                partition_key=request.partition_key,
                tags={REQUESTED_BY_TAG: request.requested_by},
            )
        )
        messages.append(
            f"Launched {len(asset_keys)} assets of {request.partition_key} from "
            f"{asset_keys[0].to_user_string()} for {request.requested_by}"
        )
    remove_launch_requests(requests)
    return run_requests, messages


def get_pipelines_to_refresh(
    instance: DagsterInstance,
    pipelines: Iterable[MonitoredPipeline],
    runs_updated_after: datetime.datetime | None,
    now: datetime.datetime,
) -> dict[str, str]:
    """
    Return the reason to refresh each pipeline whose snapshot needs rebuilding, by pipeline slug.

    A snapshot is rebuilt if a user asked for a refresh, if it doesn't exist, if it is older than `MAX_SNAPSHOT_AGE`,
    or if a run that could have materialized one of its assets started or finished after `runs_updated_after`,
    less `RUN_UPDATE_OVERLAP`.
    Runs without an asset selection, e.g. runs of a whole job, are treated as affecting every pipeline.
    """
    index = get_index() or PipelineIndex(pipelines=[])
    refresh_requested = get_refresh_requested()
    runs = get_runs_updated_since(instance, runs_updated_after - RUN_UPDATE_OVERLAP) if runs_updated_after else []
    reasons = {}
    for pipeline in pipelines:
        overview = index.get(pipeline.slug)
        if refresh_requested:
            reasons[pipeline.slug] = "refresh requested"
        elif overview is None or not cache.has_key(get_snapshot_key(pipeline.slug)):
            reasons[pipeline.slug] = "no snapshot"
        elif now - overview.updated > MAX_SNAPSHOT_AGE:
            reasons[pipeline.slug] = "snapshot expired"
        else:
            asset_keys = set(pipeline.asset_keys)
            changed_runs = [run for run in runs if not run.asset_selection or run.asset_selection & asset_keys]
            if changed_runs:
                reasons[pipeline.slug] = f"{len(changed_runs)} run(s) updated"
    return reasons


def refresh_snapshots(
    instance: DagsterInstance, pipelines: list[MonitoredPipeline], slugs: Iterable[str] | None = None
) -> PipelineIndex:
    """
    Rebuild and cache the snapshots for the pipelines in `slugs`, or every pipeline, and update the index.

    A pipeline that fails to refresh keeps its previous snapshot, so one broken pipeline doesn't blank the dashboard,
    and the error is recorded in the index. Pipelines that are no longer monitored, or whose snapshot has expired
    from the cache, are dropped from the index.
    """
    slugs = set(slugs) if slugs is not None else {pipeline.slug for pipeline in pipelines}
    previous = get_index() or PipelineIndex(pipelines=[])
    overviews = {overview.slug: overview for overview in previous.pipelines}
    errors = {slug: error for slug, error in previous.errors.items() if slug not in slugs}
    for pipeline in pipelines:
        if pipeline.slug not in slugs:
            continue
        try:
            snapshot = build_snapshot(instance, pipeline)
        except Exception as e:
            logger.exception("Failed to refresh the status snapshot for pipeline %s", pipeline.slug)
            errors[pipeline.slug] = f"{type(e).__name__}: {e}"
            continue
        cache.set(get_snapshot_key(pipeline.slug), snapshot, CACHE_TIMEOUT)
        overviews[pipeline.slug] = snapshot.overview
    index = PipelineIndex(
        pipelines=[
            overviews[pipeline.slug]
            for pipeline in pipelines
            if pipeline.slug in overviews and cache.has_key(get_snapshot_key(pipeline.slug))
        ],
        errors=errors,
        updated=datetime.datetime.now(datetime.timezone.utc),
    )
    cache.set(INDEX_KEY, index, CACHE_TIMEOUT)
    return index
