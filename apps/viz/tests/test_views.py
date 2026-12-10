import datetime
import json
import pickle
import tempfile
from io import BytesIO
from pathlib import Path
from urllib.parse import urlencode

import dagster as dg
import openpyxl
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse
from openpyxl.styles import Font

from baseline.tests.factories import LivelihoodZoneBaselineFactory
from common.tests.factories import UserFactory
from pipelines.partitions import bss_instances_partitions_def
from viz.snapshots import write_index, write_snapshot
from viz.views import get_asset_graph_svg

LOCMEM_CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}

PIPELINE = "imported_baseline"
COMPLETE_PARTITION = "Mali~ML01~2020-01-01"
FAILED_PARTITION = "Mali~ML02~2020-01-01"
NOT_STARTED_PARTITION = "Niger~NE01~2021-01-01"
RUN = {
    "run_id": "0123456789abcdef",
    "status": "FAILURE",
    "job_name": "__ASSET_JOB",
    "partition_key": FAILED_PARTITION,
    "start_time": "2026-11-26T08:00:00+00:00",
    "end_time": "2026-11-26T08:05:00+00:00",
}

# A snapshot in the format written by the pipeline_status_sensor, see viz.snapshots
SNAPSHOT = {
    "slug": PIPELINE,
    "label": "BSS import",
    "terminal_asset": "imported_baseline",
    "group_label": "Country",
    "updated": "2026-11-26T09:00:00+00:00",
    "assets": ["corrected_files", "livelihood_activity_instances", "imported_baseline"],
    "dependencies": {
        "corrected_files": [],
        "livelihood_activity_instances": ["corrected_files"],
        "imported_baseline": ["livelihood_activity_instances"],
    },
    "latest_run": RUN,
    "last_materialization": {
        "timestamp": "2026-11-25T08:00:00+00:00",
        "run_id": "fedcba9876543210",
        "partition_key": COMPLETE_PARTITION,
    },
    "partitions": [
        {
            "key": COMPLETE_PARTITION,
            "group": "Mali",
            "status": "Complete",
            "asset_statuses": ["Materialized", "Materialized", "Materialized"],
            "root_failures": [],
            "error": None,
            "run_id": None,
        },
        {
            "key": FAILED_PARTITION,
            "group": "Mali",
            "status": "Failed",
            "asset_statuses": ["Materialized", "Failed", "Failed"],
            "root_failures": ["livelihood_activity_instances"],
            "error": "ValueError: WealthGroupCategoryLookup found multiple matches",
            "run_id": RUN["run_id"],
        },
        {
            "key": NOT_STARTED_PARTITION,
            "group": "Niger",
            "status": "Not Started",
            "asset_statuses": ["Missing", "Missing", "Missing"],
            "root_failures": [],
            "error": None,
            "run_id": None,
        },
    ],
}

INDEX = {
    "updated": SNAPSHOT["updated"],
    "pipelines": [
        {
            "slug": PIPELINE,
            "label": "BSS import",
            "terminal_asset": "imported_baseline",
            "asset_count": 3,
            "partition_count": 3,
            "status_counts": {"Complete": 1, "Failed": 1, "In Progress": 0, "Incomplete": 0, "Not Started": 1},
            "latest_run": RUN,
            "last_materialization": SNAPSHOT["last_materialization"],
            "updated": SNAPSHOT["updated"],
        }
    ],
    "errors": {},
}


def get_workbook_content(value: int) -> bytes:
    """
    Return an .xlsx workbook with a WB worksheet and a Data worksheet that has `value` in B3 and a formula in C3.

    The Data worksheet also has a formatted but empty cell in F10, so that it has trailing empty rows and columns.
    """
    workbook = openpyxl.Workbook()
    workbook.active.title = "WB"
    workbook["WB"]["A1"] = "Wealth group"
    worksheet = workbook.create_sheet("Data")
    worksheet["A1"] = "Livelihood activity"
    worksheet["B3"] = value
    worksheet["C3"] = "=B3*2"
    worksheet["F10"].font = Font(bold=True)
    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


@override_settings(CACHES=LOCMEM_CACHES)
class PipelineStatusViewTestCase(TestCase):
    """
    Tests for the pipeline status views, using a snapshot in the cache like the one the sensor writes.
    """

    @classmethod
    def setUpTestData(cls):
        """
        Create a user with access to the Dagster UI and a user without it.
        """
        cls.user = UserFactory()
        cls.user_without_permission = UserFactory(is_superuser=False)

    def setUp(self):
        """
        Cache the snapshot and the index, as the pipeline_status_sensor would.
        """
        cache.clear()
        write_snapshot(SNAPSHOT)
        write_index(INDEX)

    def get(self, **params):
        """
        Return the response for the pipeline status page with the query parameters, as the user with permission.
        """
        self.client.force_login(self.user)
        return self.client.get(reverse("viz:pipeline_status"), params)

    def test_pipeline_status_requires_login(self):
        """
        Anonymous users are redirected to the login page.
        """
        response = self.client.get(reverse("viz:pipeline_status"))
        self.assertEqual(response.status_code, 302)
        self.assertIn("/admin/login/", response["Location"])

    def test_pipeline_status_requires_permission(self):
        """
        Users without permission to access the Dagster UI cannot see the pipeline status.
        """
        self.client.force_login(self.user_without_permission)
        with self.assertLogs("django.request", level="WARNING"):
            self.assertEqual(self.client.get(reverse("viz:pipeline_status")).status_code, 403)

    def test_pipeline_status_without_snapshot(self):
        """
        Before the sensor has built a snapshot, the page explains that one is on the way and reloads automatically,
        even when the url selects a pipeline and partition.
        """
        cache.clear()
        response = self.get(pipeline=PIPELINE, partition=FAILED_PARTITION)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "There is no snapshot yet")
        self.assertContains(response, '<meta http-equiv="refresh" content="60">', html=True)
        self.assertNotIn("snapshot", response.context)

    def test_pipeline_status(self):
        """
        The only monitored pipeline is selected automatically, with its KPIs, failures, chart and heatmap.
        """
        response = self.get()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["selected_pipeline"], PIPELINE)
        overview = response.context["pipelines"][0]["overview"]
        self.assertEqual(overview["failed_count"], 1)
        self.assertAlmostEqual(overview["percent_complete"], 100 / 3)
        kpis = {kpi["status"]: kpi["count"] for kpi in response.context["kpis"]}
        self.assertEqual(kpis, {"Complete": 1, "Failed": 1, "In Progress": 0, "Incomplete": 0, "Not Started": 1})
        failures = response.context["failures"]
        self.assertEqual([failure["partition_key"] for failure in failures], [FAILED_PARTITION])
        self.assertEqual(failures[0]["error"], "ValueError: WealthGroupCategoryLookup found multiple matches")
        self.assertEqual(failures[0]["run_url"], "/pipelines/runs/0123456789abcdef")
        self.assertEqual(
            response.context["heatmap"]["data"][0]["y"], [COMPLETE_PARTITION, FAILED_PARTITION, NOT_STARTED_PARTITION]
        )
        self.assertEqual(response.context["groups"], ["Mali", "Niger"])
        self.assertContains(response, '<label for="id_group">Country</label>', html=True)
        self.assertNotContains(response, 'http-equiv="refresh"')

    def test_stale_warning(self):
        """
        The page warns that the sensor may not be running when it hasn't checked the snapshots recently.
        """
        warning = "The snapshot is out of date"
        self.assertContains(self.get(), warning)
        write_index({**INDEX, "updated": datetime.datetime.now(datetime.timezone.utc).isoformat()})
        self.assertNotContains(self.get(), warning)

    def test_root_failure_chart_links_select_failed_partitions(self):
        """
        The chart counts failed partitions, so its links select the Failed status, whatever status is selected.
        """
        response = self.get(pipeline=PIPELINE, status="Complete")
        chart = response.context["root_failure_chart"]["data"][0]
        self.assertEqual(chart["y"], ["livelihood_activity_instances"])
        self.assertIn("status=Failed", chart["customdata"][0])
        self.assertIn("asset=livelihood_activity_instances", chart["customdata"][0])

    def test_filters_that_match_no_partitions(self):
        """
        Combining a root failure asset with a status that no failed partition has shows an empty page, not an error.
        """
        response = self.get(pipeline=PIPELINE, asset="livelihood_activity_instances", status="Not Started")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["partition_count"], 0)
        self.assertEqual(response.context["failures"], [])
        self.assertIsNone(response.context["heatmap"])

    def test_pipeline_status_filtered_by_group(self):
        """
        The pipeline status can be filtered by group, i.e. country for the BSS import pipeline.
        """
        response = self.get(pipeline=PIPELINE, group="Niger")
        self.assertEqual(response.context["partition_count"], 1)
        self.assertEqual(response.context["heatmap"]["data"][0]["y"], [NOT_STARTED_PARTITION])

    def test_kpi_cards_filter_by_status(self):
        """
        Each KPI card links to the page filtered by its status, and the active card links back to all statuses.
        """
        response = self.get(pipeline=PIPELINE, status="Complete", heatmap_page="1")
        self.assertEqual(response.context["heatmap"]["data"][0]["y"], [COMPLETE_PARTITION])
        kpis = {kpi["status"]: kpi for kpi in response.context["kpis"]}
        self.assertTrue(kpis["Complete"]["is_active"])
        self.assertNotIn("status=", kpis["Complete"]["url"])
        # Changing a filter resets the pagination
        self.assertNotIn("heatmap_page", kpis["Failed"]["url"])

    def test_pipeline_not_found(self):
        """
        Pipelines that aren't monitored return a 404.
        """
        with self.assertLogs("django.request", level="WARNING"):
            response = self.get(pipeline="consolidated_fixture")
        self.assertEqual(response.status_code, 404)

    def test_pipeline_status_partition(self):
        """
        The partition section shows the status of each asset and the error, with links to the Dagster UI.
        """
        response = self.get(pipeline=PIPELINE, partition=FAILED_PARTITION)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["partition_status"], "Failed")
        assets = response.context["assets"]
        self.assertEqual([asset["status"] for asset in assets], ["Materialized", "Failed", "Failed"])
        self.assertEqual(
            [asset["asset_key"] for asset in response.context["root_failures"]], ["livelihood_activity_instances"]
        )
        self.assertEqual(response.context["partition_run_url"], "/pipelines/runs/0123456789abcdef")
        self.assertEqual(
            response.context["bss_viewer_url"],
            f"{reverse('viz:bss_viewer')}?{urlencode({'partition_key': FAILED_PARTITION})}",
        )
        self.assertContains(response, "WealthGroupCategoryLookup found multiple matches")
        self.assertContains(response, "<svg")
        self.assertContains(response, 'id="partition"')

    def test_asset_graph_with_backslash_in_error(self):
        """
        An error message that ends in a backslash, which Graphviz treats as an escape character, doesn't break the graph.
        """
        svg = get_asset_graph_svg(
            FAILED_PARTITION,
            {"corrected_files": "Failed"},
            {"corrected_files": []},
            ["corrected_files"],
            {"corrected_files": "corrected_files: ValueError: Invalid path C:\\"},
        )
        self.assertIn("Invalid path C:\\", svg)

    def test_pipeline_status_partition_not_found(self):
        """
        Partitions that don't exist return a 404.
        """
        with self.assertLogs("django.request", level="WARNING"):
            response = self.get(pipeline=PIPELINE, partition="Mali~XX99~2020-01-01")
        self.assertEqual(response.status_code, 404)

    def test_legacy_urls_redirect(self):
        """
        The urls of the earlier separate pipeline and partition pages redirect to the combined page.
        """
        self.client.force_login(self.user)
        response = self.client.get(f"{reverse('viz:pipeline_status')}{PIPELINE}/{NOT_STARTED_PARTITION}/")
        self.assertRedirects(
            response,
            f"{reverse('viz:pipeline_status')}?pipeline={PIPELINE}&partition=Niger%7ENE01%7E2021-01-01",
            status_code=301,
        )


class BSSViewerViewTestCase(TestCase):
    """
    Tests for the BSS viewer, using a temporary Dagster instance.
    """

    @classmethod
    def setUpTestData(cls):
        """
        Create a baseline with an original BSS, a user with access to the Dagster UI and a user without it.
        """
        cls.user = UserFactory()
        cls.user_without_permission = UserFactory(is_superuser=False)
        cls.livelihood_zone_baseline = LivelihoodZoneBaselineFactory(bss__data=get_workbook_content(2))
        livelihood_zone = cls.livelihood_zone_baseline.livelihood_zone
        cls.partition_key = (
            f"{livelihood_zone.country.iso_en_ro_proper}~{livelihood_zone.code}~"
            f"{cls.livelihood_zone_baseline.reference_year_end_date.isoformat()}"
        )
        cls.url = reverse("viz:bss_viewer")

    def setUp(self):
        """
        Create a temporary Dagster instance containing the partition for the baseline.
        """
        instance_context = dg.instance_for_test()
        self.instance = instance_context.__enter__()
        self.addCleanup(instance_context.__exit__, None, None, None)
        self.instance.add_dynamic_partitions(bss_instances_partitions_def.name, [self.partition_key])
        self.client.force_login(self.user)

    def test_bss_viewer_requires_permission(self):
        """
        Users without permission to access the Dagster UI cannot see the BSS viewer.
        """
        self.client.force_login(self.user_without_permission)
        with self.assertLogs("django.request", level="WARNING"):
            response = self.client.get(self.url, {"partition_key": self.partition_key})
        self.assertEqual(response.status_code, 403)

    def test_bss_viewer_without_baseline(self):
        """
        The viewer lists the baselines until one is selected.
        """
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["partition_keys"], [self.partition_key])
        self.assertNotIn("rows", response.context)

    def test_bss_viewer_values(self):
        """
        The viewer shows the saved values from the Data worksheet by default, without trailing empty cells.
        """
        response = self.client.get(self.url, {"partition_key": self.partition_key})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["sheet_names"], ["WB", "Data"])
        self.assertEqual(response.context["sheet_name"], "Data")
        # openpyxl doesn't save calculated values, so the formula in C3 has no saved value
        self.assertEqual(response.context["columns"], ["A", "B"])
        self.assertEqual(response.context["rows"], [["Livelihood activity", ""], ["", ""], ["", "2"]])
        # The livelihood_activity_instances asset hasn't been materialized, so there are no row sources
        self.assertEqual(response.context["row_sources"], {})

    def test_bss_viewer_formulas(self):
        """
        The viewer shows the formulas instead of the values for cells that have one.
        """
        response = self.client.get(self.url, {"partition_key": self.partition_key, "formulas": "1"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["columns"], ["A", "B", "C"])
        self.assertEqual(response.context["rows"][2], ["", "2", "=B3*2"])
        self.assertContains(response, "<td>=B3*2</td>", html=True)

    def test_bss_viewer_sheet(self):
        """
        The viewer shows the requested worksheet.
        """
        response = self.client.get(self.url, {"partition_key": self.partition_key, "sheet": "WB"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["sheet_name"], "WB")
        self.assertEqual(response.context["rows"], [["Wealth group"]])

    def test_bss_viewer_frozen_rows(self):
        """
        The viewer freezes column A and the wealth group rows, 3:5, on the Data worksheet.
        """
        response = self.client.get(self.url, {"partition_key": self.partition_key})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "bss-viewer__grid--frozen")
        # The Data worksheet in the test workbook only has 3 rows, so only row 3 is frozen
        self.assertContains(response, '<tr class="bss-viewer__frozen-row">', count=1)

    def test_bss_viewer_corrected(self):
        """
        The viewer shows the corrected BSS from the latest materialization of the corrected_files asset.
        """
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "corrected_files.pickle"
            path.write_bytes(pickle.dumps(BytesIO(get_workbook_content(3))))
            self.instance.report_runless_asset_event(
                dg.AssetMaterialization(
                    asset_key="corrected_files",
                    partition=self.partition_key,
                    metadata={"path": dg.MetadataValue.path(str(path))},
                )
            )
            response = self.client.get(self.url, {"partition_key": self.partition_key, "file": "corrected"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["rows"][2], ["", "3"])

    def test_bss_viewer_row_sources(self):
        """
        The labels in Column A show the row sources from the latest materialization of the instances asset.
        """
        instances = {
            "LivelihoodStrategy": [
                {
                    "bss_sheet": "Data",
                    "row_sources": {
                        "1": {
                            "label": "Livelihood activity",
                            "source": "Override",
                            "attributes": {"strategy_type": "MilkProduction", "is_start": True},
                        },
                        # Instances materialized before the row sources included the attributes
                        "3": 'Regular Expression - r"{product_pattern}"',
                    },
                },
                # Row sources from other worksheets are ignored
                {"bss_sheet": "Data2", "row_sources": {"2": {"label": "", "source": "Override", "attributes": {}}}},
            ]
        }
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "livelihood_activity_instances.json"
            path.write_text(json.dumps(instances))
            self.instance.report_runless_asset_event(
                dg.AssetMaterialization(
                    asset_key="livelihood_activity_instances",
                    partition=self.partition_key,
                    metadata={"path": dg.MetadataValue.path(str(path))},
                )
            )
            response = self.client.get(self.url, {"partition_key": self.partition_key})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.context["row_sources"],
            {
                1: "Override\nstrategy_type: MilkProduction\nis_start: True",
                3: 'Regular Expression - r"{product_pattern}"',
            },
        )
        self.assertContains(
            response,
            '<td class="bss-viewer__row-source" title="Override\nstrategy_type: MilkProduction\nis_start: True">'
            "Livelihood activity</td>",
            html=True,
        )

    def test_bss_viewer_worksheet_name_with_space(self):
        """
        A worksheet named 'Data 2' shows the row sources and frozen rows for 'Data2'.
        """
        workbook = openpyxl.Workbook()
        workbook.active.title = "Data 2"
        for row in range(1, 6):
            workbook["Data 2"][f"A{row}"] = f"Label {row}"
        content = BytesIO()
        workbook.save(content)
        instances = {
            "LivelihoodStrategy": [
                {
                    "bss_sheet": "Data2",
                    "row_sources": {"2": {"label": "Label 2", "source": "Override", "attributes": {}}},
                }
            ]
        }
        with tempfile.TemporaryDirectory() as directory:
            corrected_path = Path(directory) / "corrected_files.pickle"
            corrected_path.write_bytes(pickle.dumps(content))
            instances_path = Path(directory) / "other_cash_income_instances.json"
            instances_path.write_text(json.dumps(instances))
            for asset_key, path in [
                ("corrected_files", corrected_path),
                ("other_cash_income_instances", instances_path),
            ]:
                self.instance.report_runless_asset_event(
                    dg.AssetMaterialization(
                        asset_key=asset_key,
                        partition=self.partition_key,
                        metadata={"path": dg.MetadataValue.path(str(path))},
                    )
                )
            response = self.client.get(
                self.url, {"partition_key": self.partition_key, "file": "corrected", "sheet": "Data 2"}
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["sheet_name"], "Data 2")
        self.assertEqual(response.context["row_sources"], {2: "Override"})
        self.assertEqual(response.context["frozen_rows"], range(3, 6))

    def test_bss_viewer_corrected_not_materialized(self):
        """
        The viewer explains that the corrected BSS is missing if the corrected_files asset hasn't been materialized.
        """
        response = self.client.get(self.url, {"partition_key": self.partition_key, "file": "corrected"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "The corrected file has not been materialized for this baseline.")

    def test_bss_viewer_partition_not_found(self):
        """
        Partitions that don't exist return a 404.
        """
        with self.assertLogs("django.request", level="WARNING"):
            response = self.client.get(self.url, {"partition_key": "Mali~XX99~2020-01-01"})
        self.assertEqual(response.status_code, 404)
