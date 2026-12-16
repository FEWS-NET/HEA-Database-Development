import dataclasses
import datetime
from unittest import mock

import dagster as dg
from dagster._utils.error import SerializableErrorInfo
from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from pipelines import defs
from pipelines.sensors import pipeline_status_sensor
from pipelines.status import (
    build_snapshot,
    get_error_message,
    get_monitored_pipeline,
    get_monitored_pipelines,
    get_partition_status,
    get_pipelines_to_refresh,
    get_root_failures,
    get_upstream_asset_keys,
    refresh_snapshots,
)
from viz.snapshots import (
    INDEX_KEY,
    MAX_SNAPSHOT_AGE,
    AssetStatus,
    PartitionStatus,
    get_index,
    get_snapshot,
    write_snapshot,
)

LOCMEM_CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}

partitions_def = dg.DynamicPartitionsDefinition(name="test_bss_instances")
daily_partitions_def = dg.DailyPartitionsDefinition(start_date="2024-01-01", end_date="2024-01-04")


@dg.asset
def unpartitioned(context: dg.AssetExecutionContext) -> int:
    """
    Unpartitioned asset upstream of the test pipeline.
    """
    return 1


@dg.asset(partitions_def=partitions_def, deps=[unpartitioned])
def start(context: dg.AssetExecutionContext) -> int:
    """
    First asset in the test pipeline.
    """
    return 1


@dg.asset(partitions_def=partitions_def)
def left(context: dg.AssetExecutionContext, start: int) -> int:
    """
    Asset on the left branch of the test pipeline, which fails for partitions ending in `left`.
    """
    if context.partition_key.endswith("left"):
        raise ValueError("Left failed")
    return start


@dg.asset(partitions_def=partitions_def)
def right(context: dg.AssetExecutionContext, start: int) -> int:
    """
    Asset on the right branch of the test pipeline.
    """
    return start


@dg.asset(partitions_def=partitions_def)
def joined(context: dg.AssetExecutionContext, left: int, right: int) -> int:
    """
    Asset that joins the left and right branches of the test pipeline.
    """
    return left + right


@dg.asset(
    partitions_def=partitions_def,
    metadata={"pipeline_status": {"label": "Test pipeline", "group_label": "Country", "group_separator": "~"}},
)
def end(context: dg.AssetExecutionContext, joined: int) -> int:
    """
    Terminal asset of the test pipeline.
    """
    return joined


@dg.asset(partitions_def=partitions_def)
def after(context: dg.AssetExecutionContext, end: int) -> int:
    """
    Asset downstream of the terminal asset of the test pipeline.
    """
    return end


@dg.asset(partitions_def=daily_partitions_def, key_prefix="daily")
def extracted(context: dg.AssetExecutionContext) -> int:
    """
    First asset in the daily test pipeline, with a prefixed asset key.
    """
    return 1


@dg.asset(partitions_def=daily_partitions_def, key_prefix="daily", metadata={"pipeline_status": {}})
def loaded(context: dg.AssetExecutionContext, extracted: int) -> int:
    """
    Terminal asset of the daily test pipeline, without a label or grouping.
    """
    return extracted


test_assets = [unpartitioned, start, left, right, joined, end, after]
test_defs = dg.Definitions(assets=[*test_assets, extracted, loaded], sensors=[pipeline_status_sensor])
test_asset_graph = test_defs.resolve_asset_graph()
# Prevent unwanted text from the Dagster console logger appearing in the test output
QUIET_RUN_CONFIG = {"loggers": {"console": {"config": {"log_level": "CRITICAL"}}}}


def set_snapshot_updated(slug: str, updated: datetime.datetime) -> None:
    """
    Change when the cached snapshot of a pipeline was built, to test the refresh rules without waiting.

    Run update times may be stored to the second, so tests can't rely on the order of runs and snapshots that are
    created within a second of each other.
    """
    write_snapshot({**get_snapshot(slug), "updated": updated.isoformat()})


class MonitoredPipelineTestCase(SimpleTestCase):
    """
    Tests for identifying the monitored pipelines and their assets.
    """

    def test_get_monitored_pipelines(self):
        """
        Pipelines are found from the assets with pipeline_status metadata, and ordered by label, ignoring case.
        """
        pipelines = get_monitored_pipelines(test_asset_graph)
        self.assertEqual([pipeline.label for pipeline in pipelines], ["daily/loaded", "Test pipeline"])

    def test_get_upstream_asset_keys(self):
        """
        The pipeline contains the upstream assets with the same partitions definition, in dependency order.
        """
        asset_keys = get_upstream_asset_keys(test_asset_graph, dg.AssetKey("end"))
        self.assertEqual(asset_keys[0], dg.AssetKey("start"))
        self.assertEqual(asset_keys[-1], dg.AssetKey("end"))
        self.assertCountEqual(asset_keys, [dg.AssetKey(key) for key in ["start", "left", "right", "joined", "end"]])

    def test_get_monitored_pipeline(self):
        """
        The pipeline uses the label and grouping from the metadata, and dependencies within the pipeline.
        """
        pipeline = get_monitored_pipeline(test_asset_graph, dg.AssetKey("end"))
        self.assertEqual(pipeline.label, "Test pipeline")
        self.assertEqual(pipeline.slug, "end")
        self.assertEqual(pipeline.group_label, "Country")
        self.assertEqual(pipeline.get_group("Mali~ML01~2020-01-01"), "Mali")
        self.assertEqual(pipeline.dependencies["start"], [])
        self.assertCountEqual(pipeline.dependencies["joined"], ["left", "right"])

    def test_get_monitored_pipeline_without_config(self):
        """
        A pipeline with empty metadata is labelled with the terminal asset, and doesn't group partitions.
        """
        pipeline = get_monitored_pipeline(test_asset_graph, dg.AssetKey(["daily", "loaded"]))
        self.assertEqual(pipeline.label, "daily/loaded")
        self.assertEqual(pipeline.slug, "daily__loaded")
        self.assertEqual(pipeline.asset_keys, [dg.AssetKey(["daily", "extracted"]), dg.AssetKey(["daily", "loaded"])])
        self.assertEqual(pipeline.get_group("2024-01-01"), "")

    def test_unpartitioned_asset_cannot_be_monitored(self):
        """
        Unpartitioned assets cannot be monitored.
        """
        with self.assertRaises(ValueError):
            get_monitored_pipeline(test_asset_graph, dg.AssetKey("unpartitioned"))

    def test_bss_pipeline(self):
        """
        The BSS import pipeline runs from corrected_files to imported_baseline via consolidated_fixture.
        """
        pipeline = get_monitored_pipeline(defs.resolve_asset_graph(), dg.AssetKey("imported_baseline"))
        self.assertEqual(pipeline.asset_keys[0], dg.AssetKey("corrected_files"))
        self.assertEqual(pipeline.asset_keys[-1], dg.AssetKey("imported_baseline"))
        self.assertIn(dg.AssetKey("consolidated_fixture"), pipeline.asset_keys)
        self.assertNotIn(dg.AssetKey("bss_metadata"), pipeline.asset_keys)
        self.assertEqual(pipeline.get_group("Mali~ML02~2020-06-30"), "Mali")


class RootFailuresTestCase(SimpleTestCase):
    """
    Tests for finding the assets where a partition actually failed.
    """

    dependencies = {"start": [], "left": ["start"], "right": ["start"], "joined": ["left", "right"], "end": ["joined"]}

    def test_downstream_failures_are_not_root_failures(self):
        """
        Assets that failed because a parent failed are not root failures.
        """
        statuses = {
            "start": AssetStatus.MATERIALIZED,
            "left": AssetStatus.FAILED,
            "right": AssetStatus.MATERIALIZED,
            "joined": AssetStatus.FAILED,
            "end": AssetStatus.FAILED,
        }
        self.assertEqual(get_root_failures(statuses, self.dependencies), ["left"])
        self.assertEqual(get_partition_status(statuses, "end"), PartitionStatus.FAILED)

    def test_multiple_root_failures(self):
        """
        Failures on parallel branches are both root failures.
        """
        statuses = {
            "start": AssetStatus.MATERIALIZED,
            "left": AssetStatus.FAILED,
            "right": AssetStatus.FAILED,
            "joined": AssetStatus.FAILED,
            "end": AssetStatus.FAILED,
        }
        self.assertEqual(get_root_failures(statuses, self.dependencies), ["left", "right"])

    def test_failure_with_missing_parent_is_a_root_failure(self):
        """
        A failed asset whose parent is missing, rather than failed, is a root failure.
        """
        statuses = {
            "start": AssetStatus.MISSING,
            "left": AssetStatus.FAILED,
            "right": AssetStatus.MISSING,
            "joined": AssetStatus.MISSING,
            "end": AssetStatus.MISSING,
        }
        self.assertEqual(get_root_failures(statuses, self.dependencies), ["left"])

    def test_get_partition_status(self):
        """
        The partition status summarizes the asset statuses, with in progress taking precedence.
        """
        materialized = {asset_key: AssetStatus.MATERIALIZED for asset_key in self.dependencies}
        missing = {asset_key: AssetStatus.MISSING for asset_key in self.dependencies}
        self.assertEqual(get_partition_status(materialized, "end"), PartitionStatus.COMPLETE)
        self.assertEqual(get_partition_status(missing, "end"), PartitionStatus.NOT_STARTED)
        self.assertEqual(
            get_partition_status({**missing, "start": AssetStatus.MATERIALIZED}, "end"), PartitionStatus.INCOMPLETE
        )
        self.assertEqual(
            get_partition_status({**missing, "start": AssetStatus.IN_PROGRESS, "left": AssetStatus.FAILED}, "end"),
            PartitionStatus.IN_PROGRESS,
        )

    def test_get_error_message(self):
        """
        The error is the innermost cause, without the module path of the exception class.
        """
        error = SerializableErrorInfo(
            message='dagster._core.errors.DagsterExecutionStepExecutionError: Error occurred while executing op "a"\n',
            stack=[],
            cls_name="DagsterExecutionStepExecutionError",
            cause=SerializableErrorInfo(
                message="pandas.errors.ParserError: Bad header\n", stack=[], cls_name="ParserError"
            ),
        )
        self.assertEqual(get_error_message(error), "ParserError: Bad header")


@override_settings(CACHES=LOCMEM_CACHES)
class PipelineSnapshotTestCase(SimpleTestCase):
    """
    Tests for building, caching and refreshing the pipeline snapshots, using an ephemeral Dagster instance.
    """

    partition_keys = ["Mali~ML01~2020-01-01~ok", "Mali~ML02~2020-01-01~left", "Niger~NE01~2020-01-01~none"]

    @classmethod
    def setUpClass(cls):
        """
        Materialize the test assets into an ephemeral Dagster instance, so that one partition is complete, one has
        failed, and one has not started.
        """
        super().setUpClass()
        cls.instance = dg.DagsterInstance.ephemeral()
        cls.instance.add_dynamic_partitions(partitions_def.name, cls.partition_keys)
        for partition_key in cls.partition_keys[:2]:
            dg.materialize(
                test_assets,
                partition_key=partition_key,
                instance=cls.instance,
                run_config=QUIET_RUN_CONFIG,
                raise_on_error=False,
            )
        dg.materialize(
            [extracted, loaded], partition_key="2024-01-02", instance=cls.instance, run_config=QUIET_RUN_CONFIG
        )
        cls.pipelines = get_monitored_pipelines(test_asset_graph)
        cls.pipeline = get_monitored_pipeline(test_asset_graph, dg.AssetKey("end"))

    @classmethod
    def tearDownClass(cls):
        """
        Dispose of the ephemeral Dagster instance.
        """
        cls.instance.dispose()
        super().tearDownClass()

    def setUp(self):
        """
        Start each test with an empty cache.
        """
        cache.clear()

    def test_build_snapshot(self):
        """
        The snapshot is plain JSON data with the status of every asset for every partition, and the error and run
        for failed partitions.
        """
        snapshot = build_snapshot(self.instance, self.pipeline)
        self.assertEqual(snapshot["slug"], "end")
        self.assertEqual(snapshot["assets"], ["start", "left", "right", "joined", "end"])
        partitions = {partition["key"]: partition for partition in snapshot["partitions"]}
        self.assertEqual(list(partitions), self.partition_keys)
        self.assertEqual(partitions["Mali~ML01~2020-01-01~ok"]["status"], "Complete")
        self.assertEqual(partitions["Mali~ML01~2020-01-01~ok"]["asset_statuses"], ["Materialized"] * 5)
        failed = partitions["Mali~ML02~2020-01-01~left"]
        self.assertEqual(failed["status"], "Failed")
        self.assertEqual(failed["group"], "Mali")
        self.assertEqual(failed["asset_statuses"][:3], ["Materialized", "Failed", "Materialized"])
        self.assertEqual(failed["root_failures"], ["left"])
        self.assertEqual(failed["error"], "ValueError: Left failed")
        self.assertIsNotNone(failed["run_id"])
        self.assertEqual(partitions["Niger~NE01~2020-01-01~none"]["status"], "Not Started")
        self.assertEqual(snapshot["latest_run"]["partition_key"], "Mali~ML02~2020-01-01~left")
        self.assertEqual(snapshot["latest_run"]["status"], "FAILURE")
        self.assertEqual(snapshot["last_materialization"]["partition_key"], "Mali~ML01~2020-01-01~ok")

    def test_build_snapshot_for_time_window_partitions(self):
        """
        Pipelines with time window partitions include every partition in the window.
        """
        snapshot = build_snapshot(
            self.instance, get_monitored_pipeline(test_asset_graph, dg.AssetKey(["daily", "loaded"]))
        )
        statuses = {partition["key"]: partition["status"] for partition in snapshot["partitions"]}
        self.assertEqual(
            statuses, {"2024-01-01": "Not Started", "2024-01-02": "Complete", "2024-01-03": "Not Started"}
        )

    def test_refresh_snapshots(self):
        """
        Refreshing caches a JSON snapshot for each pipeline, and an index with an overview of each one.
        """
        index, refreshed = refresh_snapshots(self.instance, self.pipelines)
        self.assertEqual(refreshed, ["daily__loaded", "end"])
        self.assertEqual([overview["slug"] for overview in index["pipelines"]], ["daily__loaded", "end"])
        self.assertIsInstance(cache.get(INDEX_KEY), str)
        self.assertEqual(get_index()["pipelines"], index["pipelines"])
        overview = index["pipelines"][1]
        self.assertEqual(overview["status_counts"]["Failed"], 1)
        self.assertEqual(overview["partition_count"], 3)
        self.assertEqual(get_snapshot("end")["slug"], "end")
        self.assertEqual(index["errors"], {})

    def test_documents_in_another_format_are_ignored(self):
        """
        Cached values that aren't snapshots in the current format, e.g. from an earlier version, are treated as missing.
        """
        cache.set(INDEX_KEY, {"pipelines": []})
        self.assertIsNone(get_index())
        cache.set(INDEX_KEY, '{"version": 0, "pipelines": []}')
        self.assertIsNone(get_index())

    def test_failed_refresh_keeps_previous_snapshot(self):
        """
        A pipeline that fails to refresh keeps its previous snapshot, and the error is recorded in the index.
        """
        refresh_snapshots(self.instance, self.pipelines)
        previous = get_snapshot("end")
        with (
            mock.patch("pipelines.status.build_snapshot", side_effect=RuntimeError("Dagster is down")),
            self.assertLogs("pipelines.status", level="ERROR"),
        ):
            index, _ = refresh_snapshots(self.instance, self.pipelines, ["end"])
        self.assertEqual(index["errors"], {"end": "RuntimeError: Dagster is down"})
        self.assertEqual(get_snapshot("end")["updated"], previous["updated"])
        self.assertEqual([overview["slug"] for overview in index["pipelines"]], ["daily__loaded", "end"])
        # A successful refresh clears the error
        index, _ = refresh_snapshots(self.instance, self.pipelines, ["end"])
        self.assertEqual(index["errors"], {})

    def test_get_pipelines_to_refresh(self):
        """
        Snapshots are refreshed when missing, expired, when the pipeline or its partitions change, or when a run that
        affects them changed after they were built, missing and oldest first.
        """
        # A separate instance, so that adding a partition doesn't affect the other tests
        with dg.DagsterInstance.ephemeral() as instance:
            instance.add_dynamic_partitions(partitions_def.name, self.partition_keys)
            now = datetime.datetime.now(datetime.timezone.utc)
            self.assertEqual(
                get_pipelines_to_refresh(instance, self.pipelines, now),
                {"daily__loaded": "no snapshot", "end": "no snapshot"},
            )
            refresh_snapshots(instance, self.pipelines)
            self.assertEqual(get_pipelines_to_refresh(instance, self.pipelines, now), {})

            set_snapshot_updated("end", now - datetime.timedelta(minutes=1))
            self.assertEqual(
                list(get_pipelines_to_refresh(instance, self.pipelines, now + MAX_SNAPSHOT_AGE * 2).items()),
                [("end", "snapshot expired"), ("daily__loaded", "snapshot expired")],
            )

            # A run with an asset selection only affects the pipelines that contain one of the selected assets,
            # and only if their snapshot was built before the run changed.
            instance.create_run_for_job(
                dg.Definitions(assets=[extracted, loaded]).resolve_implicit_global_asset_job_def(),
                asset_selection=frozenset({dg.AssetKey(["daily", "loaded"])}),
            )
            self.assertEqual(
                get_pipelines_to_refresh(instance, self.pipelines, now), {"daily__loaded": "1 run(s) updated"}
            )
            set_snapshot_updated("daily__loaded", now + datetime.timedelta(minutes=1))
            self.assertEqual(get_pipelines_to_refresh(instance, self.pipelines, now), {})

            # Changes without a run: a new label, or a partition added by bss_instance_sensor
            renamed = dataclasses.replace(self.pipelines[0], label="Daily")
            self.assertEqual(get_pipelines_to_refresh(instance, [renamed], now), {"daily__loaded": "pipeline changed"})
            instance.add_dynamic_partitions(partitions_def.name, ["Niger~NE02~2021-01-01~new"])
            self.assertEqual(get_pipelines_to_refresh(instance, self.pipelines, now), {"end": "partitions changed"})

    def test_pipeline_status_sensor(self):
        """
        The sensor builds the missing snapshots, then only records that it checked them until something changes. It
        never requests runs.
        """
        repository_def = test_defs.get_repository_def()
        result = pipeline_status_sensor(dg.build_sensor_context(instance=self.instance, repository_def=repository_def))
        self.assertIsInstance(result, dg.SkipReason)
        self.assertIn("Refreshed daily__loaded (no snapshot), end (no snapshot)", result.skip_message)
        self.assertIsNotNone(get_snapshot("end"))
        checked = datetime.datetime.fromisoformat(get_index()["updated"])

        # Evaluate as if the snapshots were built after every run
        for slug in ("daily__loaded", "end"):
            set_snapshot_updated(slug, datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(minutes=1))
        result = pipeline_status_sensor(dg.build_sensor_context(instance=self.instance, repository_def=repository_def))
        self.assertEqual(result.skip_message, "Pipeline status snapshots are up to date")
        self.assertGreater(datetime.datetime.fromisoformat(get_index()["updated"]), checked)

    def test_pipeline_status_sensor_time_budget(self):
        """
        Once the time budget is used, the sensor leaves the remaining snapshots to the next evaluation.
        """
        repository_def = test_defs.get_repository_def()
        with mock.patch("pipelines.sensors.REFRESH_TIME_BUDGET", datetime.timedelta(0)):
            context = dg.build_sensor_context(instance=self.instance, repository_def=repository_def)
            result = pipeline_status_sensor(context)
            self.assertIn("Refreshed daily__loaded (no snapshot) in", result.skip_message)
            self.assertIn("; deferred end (no snapshot) to the next evaluation", result.skip_message)
            self.assertIsNone(get_snapshot("end"))
            result = pipeline_status_sensor(context)
            self.assertIn("Refreshed end (no snapshot)", result.skip_message)
