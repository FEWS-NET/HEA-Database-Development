import datetime
import os
import time

import django
from dagster import (
    AssetSelection,
    DefaultSensorStatus,
    SensorDefinition,
    SensorEvaluationContext,
    SensorResult,
    SkipReason,
    sensor,
)

from viz.status import get_monitored_pipelines

from .partitions import bss_instances_partitions_def

# set the default Django settings module
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "hea.settings.production")

# Configure Django with our custom settings before importing any Django classes
django.setup()

from baseline.models import LivelihoodZoneBaseline  # NOQA: E402
from viz.snapshots import (  # NOQA: E402
    clear_refresh_request,
    get_launch_run_requests,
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


def build_pipeline_status_sensor(target: AssetSelection, name: str = "pipeline_status_sensor") -> SensorDefinition:
    """
    Return a sensor that keeps the pipeline status dashboard up to date and launches the runs requested from it.
    """

    @sensor(name=name, target=target, minimum_interval_seconds=60, default_status=DefaultSensorStatus.RUNNING)
    def pipeline_status_sensor(context: SensorEvaluationContext) -> SensorResult | SkipReason:
        """
        Launches the runs requested from the dashboard, and rebuilds the cached dashboard snapshots when needed.
        """
        started = datetime.datetime.now(datetime.timezone.utc)
        asset_graph = context.repository_def.asset_graph
        pipelines = get_monitored_pipelines(asset_graph)
        run_requests, messages = get_launch_run_requests(
            context.instance, pipelines, target.resolve(asset_graph), started
        )

        runs_updated_after = datetime.datetime.fromisoformat(context.cursor) if context.cursor else None
        reasons = get_pipelines_to_refresh(context.instance, pipelines, runs_updated_after, started)
        context.update_cursor(started.isoformat())
        if reasons:
            timer = time.perf_counter()
            index = refresh_snapshots(context.instance, pipelines, reasons)
            clear_refresh_request(started)
            refreshed = ", ".join(f"{slug} ({reason})" for slug, reason in reasons.items())
            errors = "".join(f"; failed {slug}: {error}" for slug, error in index.errors.items() if slug in reasons)
            messages.append(f"Refreshed {refreshed} in {time.perf_counter() - timer:.1f}s{errors}")
        else:
            messages.append("Pipeline status snapshots are up to date")

        if run_requests:
            for message in messages:
                context.log.info(message)
            return SensorResult(run_requests=run_requests)
        return SkipReason("; ".join(messages))

    return pipeline_status_sensor


# The BSS import pipeline is `imported_baseline` and everything upstream of it, all partitioned by BSS instance
pipeline_status_sensor = build_pipeline_status_sensor(AssetSelection.assets("imported_baseline").upstream())
