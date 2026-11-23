import datetime
from unittest import mock

import dagster as dg
from dagster._utils.error import SerializableErrorInfo
from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from pipelines import defs
from pipelines.sensors import build_pipeline_status_sensor
from viz.snapshots import (
    MAX_SNAPSHOT_AGE,
    RUN_UPDATE_OVERLAP,
    clear_refresh_request,
    get_index,
    get_launch_requests,
    get_pipelines_to_refresh,
    get_refresh_requested,
    get_snapshot,
    refresh_snapshots,
    request_launch,
    request_refresh,
)
from viz.status import (
    AssetStatus,
    PartitionStatus,
    build_snapshot,
    get_asset_partition_details,
    get_asset_status_dataframe,
    get_assets_to_launch,
    get_dagster_asset_partition_url,
    get_dagster_partition_runs_url,
    get_failure_info,
    get_monitored_pipeline,
    get_monitored_pipelines,
    get_partition_runs,
    get_partition_status,
    get_partition_summary_dataframe,
    get_root_failures,
    get_upstream_asset_keys,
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
pipeline_status_sensor = build_pipeline_status_sensor(dg.AssetSelection.assets("end").upstream())
test_defs = dg.Definitions(assets=[*test_assets, extracted, loaded], sensors=[pipeline_status_sensor])
test_asset_graph = test_defs.resolve_asset_graph()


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

    def test_dagster_asset_partition_url(self):
        """
        Prefixed asset keys keep their separators, and partition keys are fully encoded.
        """
        self.assertEqual(
            get_dagster_asset_partition_url("daily/loaded", "Mali/a b.xlsx"),
            "/pipelines/assets/daily/loaded?view=partitions&partition=Mali%2Fa%20b.xlsx",
        )

    def test_dagster_partition_runs_url(self):
        """
        The runs url filters the Dagster runs list by the partition tag.
        """
        self.assertEqual(
            get_dagster_partition_runs_url("Mali~ML01~2020-01-01"),
            "/pipelines/runs?q%5B%5D=tag%3Adagster%2Fpartition%3DMali~ML01~2020-01-01",
        )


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

    def test_get_assets_to_launch(self):
        """
        A launch materializes the assets that aren't materialized, and everything downstream of them.
        """
        materialized = {asset_key: AssetStatus.MATERIALIZED for asset_key in self.dependencies}
        self.assertEqual(get_assets_to_launch(materialized, self.dependencies), [])
        self.assertEqual(
            get_assets_to_launch(
                {**materialized, "left": AssetStatus.FAILED, "joined": AssetStatus.FAILED, "end": AssetStatus.FAILED},
                self.dependencies,
            ),
            ["left", "joined", "end"],
        )
        self.assertEqual(
            get_assets_to_launch({**materialized, "start": AssetStatus.MISSING}, self.dependencies),
            list(self.dependencies),
        )

    def test_get_failure_info(self):
        """
        The failure is the innermost cause of the error, without the module path of the exception class.
        """
        error = SerializableErrorInfo(
            message='dagster._core.errors.DagsterExecutionStepExecutionError: Error occurred while executing op "a"\n',
            stack=["outer\n"],
            cls_name="DagsterExecutionStepExecutionError",
            cause=SerializableErrorInfo(
                message="pandas.errors.ParserError: Bad header\n", stack=["inner\n"], cls_name="ParserError"
            ),
        )
        failure = get_failure_info(error)
        self.assertEqual(failure.message, "ParserError: Bad header")
        self.assertEqual(failure.stack, "inner\n")


class AssetStatusDataFrameTestCase(SimpleTestCase):
    """
    Tests for reading asset status from a Dagster instance.
    """

    partition_keys = ["Mali~ML01~2020-01-01~ok", "Mali~ML02~2020-01-01~left", "Niger~NE01~2020-01-01~none"]

    @classmethod
    def setUpClass(cls):
        """
        Materialize the test assets into an ephemeral Dagster instance.
        """
        super().setUpClass()
        cls.instance = dg.DagsterInstance.ephemeral()
        cls.instance.add_dynamic_partitions(partitions_def.name, cls.partition_keys)
        # Prevent unwanted text from the Dagster console logger appearing in the test output.
        run_config = {"loggers": {"console": {"config": {"log_level": "CRITICAL"}}}}
        for partition_key in cls.partition_keys[:2]:
            dg.materialize(
                test_assets,
                partition_key=partition_key,
                instance=cls.instance,
                # Suppress logging to avoid unwanted text from the failed runs appearing in the test output.
                run_config=run_config,
                raise_on_error=False,
            )
        dg.materialize([extracted, loaded], partition_key="2024-01-02", instance=cls.instance, run_config=run_config)
        cls.pipeline = get_monitored_pipeline(test_asset_graph, dg.AssetKey("end"))
        cls.status_df = get_asset_status_dataframe(cls.instance, cls.pipeline)

    @classmethod
    def tearDownClass(cls):
        """
        Dispose of the ephemeral Dagster instance.
        """
        cls.instance.dispose()
        super().tearDownClass()

    def test_get_asset_status_dataframe(self):
        """
        The DataFrame contains the status of each pipeline asset for every partition.
        """
        self.assertEqual(len(self.status_df), len(self.partition_keys) * len(self.pipeline.asset_keys))
        statuses = self.status_df.set_index(["partition_key", "asset_key"])["status"]
        self.assertEqual(statuses[("Mali~ML01~2020-01-01~ok", "end")], AssetStatus.MATERIALIZED)
        self.assertEqual(statuses[("Mali~ML02~2020-01-01~left", "right")], AssetStatus.MATERIALIZED)
        self.assertEqual(statuses[("Mali~ML02~2020-01-01~left", "left")], AssetStatus.FAILED)
        self.assertEqual(statuses[("Niger~NE01~2020-01-01~none", "start")], AssetStatus.MISSING)
        self.assertEqual(
            set(self.status_df[self.status_df["partition_key"].str.startswith("Niger")]["group"]), {"Niger"}
        )

    def test_get_asset_status_dataframe_for_time_window_partitions(self):
        """
        Pipelines with time window partitions include every partition in the window.
        """
        pipeline = get_monitored_pipeline(test_asset_graph, dg.AssetKey(["daily", "loaded"]))
        status_df = get_asset_status_dataframe(self.instance, pipeline)
        summary_df = get_partition_summary_dataframe(status_df, pipeline).set_index("partition_key")
        self.assertEqual(list(summary_df.index), ["2024-01-01", "2024-01-02", "2024-01-03"])
        self.assertEqual(summary_df.loc["2024-01-02", "status"], PartitionStatus.COMPLETE)
        self.assertEqual(summary_df.loc["2024-01-01", "status"], PartitionStatus.NOT_STARTED)

    def test_get_asset_status_dataframe_for_selected_partitions(self):
        """
        The DataFrame can be restricted to selected partitions.
        """
        status_df = get_asset_status_dataframe(
            self.instance, self.pipeline, partition_keys=["Mali~ML01~2020-01-01~ok"]
        )
        self.assertEqual(set(status_df["partition_key"]), {"Mali~ML01~2020-01-01~ok"})

    def test_get_partition_summary_dataframe(self):
        """
        The summary identifies the overall status and root failures for each partition.
        """
        summary_df = get_partition_summary_dataframe(self.status_df, self.pipeline).set_index("partition_key")
        self.assertEqual(summary_df.loc["Mali~ML01~2020-01-01~ok", "status"], PartitionStatus.COMPLETE)
        self.assertEqual(
            summary_df.loc["Mali~ML01~2020-01-01~ok", "materialized_count"], len(self.pipeline.asset_keys)
        )
        self.assertEqual(summary_df.loc["Mali~ML02~2020-01-01~left", "status"], PartitionStatus.FAILED)
        self.assertEqual(summary_df.loc["Mali~ML02~2020-01-01~left", "root_failures"], ["left"])
        self.assertEqual(summary_df.loc["Niger~NE01~2020-01-01~none", "status"], PartitionStatus.NOT_STARTED)

    def test_get_asset_partition_details(self):
        """
        The details include the latest materialization, the run that most recently attempted each asset, and the
        error for failed assets.
        """
        details = get_asset_partition_details(self.instance, self.pipeline.dependencies, "Mali~ML02~2020-01-01~left")
        self.assertIsNotNone(details["right"]["last_materialized"])
        self.assertEqual(details["right"]["last_materialized_run_id"], details["right"]["latest_run_id"])
        self.assertIsNone(details["right"]["failure"])
        self.assertIsNone(details["left"]["last_materialized"])
        self.assertEqual(details["left"]["latest_run"].status, "FAILURE")
        self.assertEqual(details["left"]["failure"].message, "ValueError: Left failed")
        self.assertIn("raise ValueError", details["left"]["failure"].stack)

    def test_get_partition_runs(self):
        """
        The runs for a partition are found from the partition tag.
        """
        runs = get_partition_runs(self.instance, "Mali~ML02~2020-01-01~left")
        self.assertEqual([run.status for run in runs], ["FAILURE"])
        self.assertEqual(runs[0].partition_key, "Mali~ML02~2020-01-01~left")
        self.assertEqual(runs[0].url, f"/pipelines/runs/{runs[0].run_id}")
        self.assertEqual(get_partition_runs(self.instance, "Niger~NE01~2020-01-01~none"), [])

    def test_build_snapshot(self):
        """
        The snapshot contains plain data, with the error and run for each failed partition, and the latest runs.
        """
        snapshot = build_snapshot(self.instance, self.pipeline)
        self.assertEqual(snapshot.slug, "end")
        self.assertEqual(snapshot.asset_keys, ["start", "left", "right", "joined", "end"])
        self.assertEqual(
            snapshot.status_counts,
            {"Complete": 1, "Failed": 1, "In Progress": 0, "Incomplete": 0, "Not Started": 1},
        )
        summary_df = snapshot.summary_df.set_index("partition_key")
        self.assertEqual(summary_df.loc["Mali~ML02~2020-01-01~left", "error"], "ValueError: Left failed")
        self.assertIsNotNone(summary_df.loc["Mali~ML02~2020-01-01~left", "run_id"])
        self.assertIsNone(summary_df.loc["Mali~ML01~2020-01-01~ok", "error"])
        self.assertEqual(snapshot.latest_run.partition_key, "Mali~ML02~2020-01-01~left")
        self.assertEqual(snapshot.last_materialization.partition_key, "Mali~ML01~2020-01-01~ok")
        self.assertEqual(snapshot.get_partition_statuses("Mali~ML02~2020-01-01~left")["left"], AssetStatus.FAILED)
        self.assertEqual(snapshot.get_partition_statuses("Mali~XX99~2020-01-01"), {})
        overview = snapshot.overview
        self.assertEqual(overview.failed_count, 1)
        self.assertAlmostEqual(overview.percent_complete, 100 / 3)
        self.assertEqual([segment["status"] for segment in overview.status_bar], ["Complete", "Failed", "Not Started"])


@override_settings(CACHES=LOCMEM_CACHES)
class PipelineSnapshotCacheTestCase(SimpleTestCase):
    """
    Tests for caching the pipeline snapshots and deciding when to refresh them.
    """

    @classmethod
    def setUpClass(cls):
        """
        Materialize the test pipeline into an ephemeral Dagster instance, recording when the run started.
        """
        super().setUpClass()
        cls.instance = dg.DagsterInstance.ephemeral()
        cls.instance.add_dynamic_partitions(partitions_def.name, ["Mali~ML01~2020-01-01~ok"])
        cls.before_run = datetime.datetime.now(datetime.timezone.utc)
        dg.materialize(
            test_assets,
            partition_key="Mali~ML01~2020-01-01~ok",
            instance=cls.instance,
            run_config={"loggers": {"console": {"config": {"log_level": "CRITICAL"}}}},
        )
        cls.pipelines = get_monitored_pipelines(test_asset_graph)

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

    def test_refresh_snapshots(self):
        """
        Refreshing caches a snapshot for each pipeline, and an index with an overview of each one.
        """
        index = refresh_snapshots(self.instance, self.pipelines)
        self.assertEqual([overview.slug for overview in index.pipelines], ["daily__loaded", "end"])
        self.assertEqual(get_index(), index)
        self.assertEqual(get_snapshot("end").status_counts["Complete"], 1)
        self.assertEqual(index.errors, {})

    def test_failed_refresh_keeps_previous_snapshot(self):
        """
        A pipeline that fails to refresh keeps its previous snapshot, and the error is recorded in the index.
        """
        refresh_snapshots(self.instance, self.pipelines)
        previous = get_snapshot("end")
        with (
            mock.patch("viz.snapshots.build_snapshot", side_effect=RuntimeError("Dagster is down")),
            self.assertLogs("viz.snapshots", level="ERROR"),
        ):
            index = refresh_snapshots(self.instance, self.pipelines, ["end"])
        self.assertEqual(index.errors, {"end": "RuntimeError: Dagster is down"})
        self.assertEqual(get_snapshot("end").updated, previous.updated)
        self.assertEqual([overview.slug for overview in index.pipelines], ["daily__loaded", "end"])
        # A successful refresh clears the error
        self.assertEqual(refresh_snapshots(self.instance, self.pipelines, ["end"]).errors, {})

    def test_get_pipelines_to_refresh(self):
        """
        Snapshots are refreshed when missing, expired, requested, or when a run that affects them has changed.
        """
        now = datetime.datetime.now(datetime.timezone.utc)
        self.assertEqual(
            get_pipelines_to_refresh(self.instance, self.pipelines, None, now),
            {"daily__loaded": "no snapshot", "end": "no snapshot"},
        )
        refresh_snapshots(self.instance, self.pipelines)
        now = datetime.datetime.now(datetime.timezone.utc)
        later = now + RUN_UPDATE_OVERLAP
        self.assertEqual(get_pipelines_to_refresh(self.instance, self.pipelines, later, later), {})
        # The run has no asset selection, because it materialized every asset passed to `materialize`
        self.assertEqual(
            get_pipelines_to_refresh(self.instance, self.pipelines, self.before_run, now),
            {"daily__loaded": "1 run(s) updated", "end": "1 run(s) updated"},
        )
        # A run with an asset selection only affects the pipelines that contain one of the selected assets.
        # It is created in a separate instance, because run update times may only be stored to the second.
        with dg.DagsterInstance.ephemeral() as instance:
            instance.create_run_for_job(
                dg.Definitions(assets=[extracted, loaded]).resolve_implicit_global_asset_job_def(),
                asset_selection=frozenset({dg.AssetKey(["daily", "loaded"])}),
            )
            self.assertEqual(
                get_pipelines_to_refresh(instance, self.pipelines, now, now), {"daily__loaded": "1 run(s) updated"}
            )
        self.assertEqual(
            get_pipelines_to_refresh(self.instance, self.pipelines, later, now + MAX_SNAPSHOT_AGE * 2),
            {"daily__loaded": "snapshot expired", "end": "snapshot expired"},
        )
        request_refresh()
        self.assertEqual(
            set(get_pipelines_to_refresh(self.instance, self.pipelines, later, later).values()), {"refresh requested"}
        )

    def test_clear_refresh_request(self):
        """
        A refresh request is only cleared by a refresh that started after it was made.
        """
        before = datetime.datetime.now(datetime.timezone.utc)
        request_refresh()
        clear_refresh_request(before)
        self.assertIsNotNone(get_refresh_requested())
        clear_refresh_request(datetime.datetime.now(datetime.timezone.utc))
        self.assertIsNone(get_refresh_requested())

    def test_pipeline_status_sensor(self):
        """
        The sensor builds the missing snapshots, then skips until something changes. It never requests runs.
        """
        context = dg.build_sensor_context(instance=self.instance, repository_def=test_defs.get_repository_def())
        result = pipeline_status_sensor(context)
        self.assertIsInstance(result, dg.SkipReason)
        self.assertIn("Refreshed daily__loaded (no snapshot), end (no snapshot)", result.skip_message)
        self.assertIsNotNone(get_snapshot("end"))
        self.assertIsNotNone(datetime.datetime.fromisoformat(context.cursor))

        # Evaluate as if the previous evaluation was after every run, so that only a refresh request triggers one
        cursor = (datetime.datetime.now(datetime.timezone.utc) + RUN_UPDATE_OVERLAP).isoformat()
        repository_def = test_defs.get_repository_def()
        result = pipeline_status_sensor(
            dg.build_sensor_context(instance=self.instance, repository_def=repository_def, cursor=cursor)
        )
        self.assertEqual(result.skip_message, "Pipeline status snapshots are up to date")

        request_refresh()
        result = pipeline_status_sensor(
            dg.build_sensor_context(instance=self.instance, repository_def=repository_def, cursor=cursor)
        )
        self.assertIn("end (refresh requested)", result.skip_message)

        # A launch request for a partition that isn't complete becomes a run request, and is then removed
        self.instance.add_dynamic_partitions(partitions_def.name, ["Niger~NE01~2020-01-01~none"])
        self.addCleanup(self.instance.delete_dynamic_partition, partitions_def.name, "Niger~NE01~2020-01-01~none")
        request = request_launch("end", "Niger~NE01~2020-01-01~none", "tester")
        request_launch("end", "Mali~ML01~2020-01-01~ok", "tester")
        # The sensor context's log doesn't use a logger registered with `logging`, so it is mocked to keep the test quiet
        with mock.patch.object(dg.SensorEvaluationContext, "log", new_callable=mock.PropertyMock) as log:
            result = pipeline_status_sensor(
                dg.build_sensor_context(instance=self.instance, repository_def=repository_def, cursor=cursor)
            )
        logged = [call.args[0] for call in log.return_value.info.call_args_list]
        self.assertEqual(logged[0], "Launched 5 assets of Niger~NE01~2020-01-01~none from start for tester")
        self.assertIn("Mali~ML01~2020-01-01~ok is complete", logged[1])
        self.assertIsInstance(result, dg.SensorResult)
        self.assertEqual(len(result.run_requests), 1)
        run_request = result.run_requests[0]
        self.assertEqual(run_request.partition_key, "Niger~NE01~2020-01-01~none")
        self.assertEqual(
            run_request.asset_selection, [dg.AssetKey(key) for key in ["start", "left", "right", "joined", "end"]]
        )
        self.assertEqual(run_request.tags, {"hea/requested_by": "tester"})
        self.assertEqual(run_request.run_key, request.run_key)
        self.assertEqual(get_launch_requests(), {})
        self.assertIsNone(get_refresh_requested())
