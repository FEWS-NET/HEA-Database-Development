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
    REFRESH_TIME_BUDGET,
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

    Each evaluation checks whether each snapshot needs rebuilding, see `get_pipelines_to_refresh`, rebuilds those that
    do, oldest first, until `REFRESH_TIME_BUDGET` is used, and records the time of the check in the index for the
    dashboard. Snapshots that weren't rebuilt are still due at the next evaluation, so the sensor needs no cursor.
    The daemon never evaluates a sensor concurrently with itself, so refreshes don't overlap.
    """
    timer = time.perf_counter()
    pipelines = get_monitored_pipelines(context.repository_def.asset_graph)
    reasons = get_pipelines_to_refresh(context.instance, pipelines, datetime.datetime.now(datetime.timezone.utc))
    index, refreshed = refresh_snapshots(context.instance, pipelines, reasons, REFRESH_TIME_BUDGET)
    if not reasons:
        return SkipReason("Pipeline status snapshots are up to date")
    message = f"Refreshed {', '.join(f'{slug} ({reasons[slug]})' for slug in refreshed)}"
    message += f" in {time.perf_counter() - timer:.1f}s"
    message += "".join(f"; failed {slug}: {index['errors'][slug]}" for slug in refreshed if slug in index["errors"])
    if deferred := [slug for slug in reasons if slug not in refreshed]:
        message += f"; deferred {', '.join(f'{slug} ({reasons[slug]})' for slug in deferred)} to the next evaluation"
    return SkipReason(message)
