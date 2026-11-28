import datetime
import os
import time

import django
from dagster import (
    DefaultSensorStatus,
    SensorEvaluationContext,
    SensorResult,
    SkipReason,
    sensor,
)

from .partitions import bss_instances_partitions_def

# set the default Django settings module
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "hea.settings.production")

# Configure Django with our custom settings before importing any Django classes
django.setup()

from baseline.models import LivelihoodZoneBaseline  # NOQA: E402

from .status import (  # NOQA: E402
    get_monitored_pipelines,
    get_pipelines_to_refresh,
    refresh_snapshots,
)


@sensor(minimum_interval_seconds=600)
def bss_instance_sensor(context):
    """
    Detects when a BSS instance has been added to the database and triggers the import pipeline.
    """
    dagster_instance = context.instance
    livelihoood_zone_baselines = [
        "~".join(livelihoood_zone_baseline[:2] + (livelihoood_zone_baseline[2].isoformat(),))
        for livelihoood_zone_baseline in LivelihoodZoneBaseline.objects.all()
        .order_by("livelihood_zone__country__iso_en_ro_name", "livelihood_zone__code", "reference_year_end_date")
        .values_list("livelihood_zone__country__iso_en_ro_proper", "livelihood_zone__code", "reference_year_end_date")
    ]

    partitions = bss_instances_partitions_def.get_partition_keys(dynamic_partitions_store=dagster_instance)

    for partition in partitions:
        if partition not in livelihoood_zone_baselines:
            dagster_instance.delete_dynamic_partition(bss_instances_partitions_def.name, partition)

    new_partitions = [
        livelihoood_zone_baseline
        for livelihoood_zone_baseline in livelihoood_zone_baselines
        if livelihoood_zone_baseline not in partitions
    ]

    return SensorResult(
        dynamic_partitions_requests=[bss_instances_partitions_def.build_add_request(new_partitions)],
    )


@sensor(minimum_interval_seconds=60, default_status=DefaultSensorStatus.RUNNING)
def pipeline_status_sensor(context: SensorEvaluationContext) -> SkipReason:
    """
    Keeps the cached snapshots for the pipeline status dashboard up to date. It never requests runs.

    A snapshot is rebuilt when it doesn't exist yet, when it is older than `MAX_SNAPSHOT_AGE`, or when a run that
    could have materialized one of its assets has started or finished since the previous evaluation. The cursor is
    the time of the previous evaluation. The daemon never evaluates a sensor concurrently with itself, so refreshes
    don't overlap.
    """
    started = datetime.datetime.now(datetime.timezone.utc)
    runs_updated_after = datetime.datetime.fromisoformat(context.cursor) if context.cursor else None
    pipelines = get_monitored_pipelines(context.repository_def.asset_graph)
    reasons = get_pipelines_to_refresh(context.instance, pipelines, runs_updated_after, started)
    context.update_cursor(started.isoformat())
    if not reasons:
        return SkipReason("Pipeline status snapshots are up to date")
    timer = time.perf_counter()
    index = refresh_snapshots(context.instance, pipelines, reasons)
    refreshed = ", ".join(f"{slug} ({reason})" for slug, reason in reasons.items())
    errors = "".join(f"; failed {slug}: {error}" for slug, error in index["errors"].items() if slug in reasons)
    return SkipReason(f"Refreshed {refreshed} in {time.perf_counter() - timer:.1f}s{errors}")
