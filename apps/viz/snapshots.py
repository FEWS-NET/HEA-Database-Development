"""
Cached snapshots of the status of the monitored Dagster pipelines, as plain JSON documents.

The `pipeline_status_sensor` in the `pipelines` code location reads the status of every asset partition from Dagster
and writes the snapshots to the Django cache, using the functions in this module. The pipeline status views only read
them, so the Django app never imports Dagster. The cache holds two kinds of JSON document:

`pipeline_status:index`, the overview of every pipeline that has a snapshot:

    {
        "version": 1,
        "updated": "2026-11-26T09:00:00+00:00",                  # when the sensor last checked the snapshots
        "pipelines": [<overview>, ...],
        "errors": {"<slug>": "<error from the last failed refresh of that pipeline>"},
    }

    where <overview> is {"slug", "label", "terminal_asset", "asset_count", "partition_count",
    "status_counts": {"<PartitionStatus>": <count>}, "latest_run": <run>, "last_materialization": <materialization>,
    "updated"}.

`pipeline_status:<slug>`, the snapshot of one pipeline:

    {
        "version": 1,
        "slug": "imported_baseline",
        "label": "BSS import",
        "terminal_asset": "imported_baseline",
        "group_label": "Country",
        "updated": "2026-11-26T09:00:00+00:00",
        "assets": ["corrected_files", ...],                       # in dependency order
        "dependencies": {"<asset>": ["<parent asset>", ...]},     # parents within the pipeline
        "latest_run": <run>,
        "last_materialization": <materialization>,
        "partitions": [
            {
                "key": "Mali~ML01~2020-01-01",
                "group": "Mali",
                "status": "<PartitionStatus>",
                "asset_statuses": ["<AssetStatus>", ...],          # in the same order as "assets"
                "root_failures": ["<asset>", ...],
                "error": "<innermost error of the first root failure>" or null,
                "run_id": "<run that failed at the first root failure>" or null,
            },
            ...
        ],
    }

    where <run> is {"run_id", "status", "job_name", "partition_key", "start_time", "end_time"} or null, and
    <materialization> is {"timestamp", "run_id", "partition_key"} or null. Times are ISO 8601 strings in UTC.

Increment `FORMAT_VERSION` whenever the format changes. Documents with a different version are treated as missing,
so the sensor rebuilds them.
"""

import datetime
import json
from enum import StrEnum

from django.core.cache import cache

FORMAT_VERSION = 1
CACHE_PREFIX = "pipeline_status"
INDEX_KEY = f"{CACHE_PREFIX}:index"

# Snapshots outlive many missed refreshes, so the dashboard still shows the last known status if the sensor stops.
CACHE_TIMEOUT = 24 * 60 * 60

# Snapshots are rebuilt at least this often, as a safety net for changes that the sensor doesn't detect, such as wiped
# materializations or runless asset events. It must be shorter than CACHE_TIMEOUT, so snapshots never expire.
MAX_SNAPSHOT_AGE = datetime.timedelta(hours=6)

# The dashboard warns that the sensor may not be working when its last tick is older than this. The sensor ticks
# every minute, and records the time as the index's "updated" at the end of each tick. Unlike the tick history in the
# Dagster UI, which shows every attempted tick, this only captures completed ticks: a tick that raises an error before
# it writes the index isn't recorded, so the warning also appears when the sensor is running but its ticks fail.
STALE_SENSOR_TICK_AGE = datetime.timedelta(minutes=10)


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


def get_snapshot_key(slug: str) -> str:
    """
    Return the cache key for the snapshot of a pipeline.
    """
    return f"{CACHE_PREFIX}:{slug}"


def read_document(key: str) -> dict | None:
    """
    Return the JSON document cached under `key`, or None if there isn't one in the current format.

    Values that aren't JSON strings, e.g. left by an earlier version of the dashboard, are also treated as missing.
    """
    value = cache.get(key)
    if not isinstance(value, str):
        return None
    try:
        document = json.loads(value)
    except ValueError:
        return None
    return document if isinstance(document, dict) and document.get("version") == FORMAT_VERSION else None


def write_document(key: str, document: dict) -> None:
    """
    Cache a JSON document under `key`, adding the format version.
    """
    cache.set(key, json.dumps({**document, "version": FORMAT_VERSION}), CACHE_TIMEOUT)


def get_index() -> dict | None:
    """
    Return the overview of the monitored pipelines, or None if no snapshot has been built yet.
    """
    return read_document(INDEX_KEY)


def get_snapshot(slug: str) -> dict | None:
    """
    Return the snapshot for a pipeline, or None if there isn't one.
    """
    return read_document(get_snapshot_key(slug))


def write_index(index: dict) -> None:
    """
    Cache the overview of the monitored pipelines.
    """
    write_document(INDEX_KEY, index)


def write_snapshot(snapshot: dict) -> None:
    """
    Cache the snapshot for a pipeline, under its slug.
    """
    write_document(get_snapshot_key(snapshot["slug"]), snapshot)
