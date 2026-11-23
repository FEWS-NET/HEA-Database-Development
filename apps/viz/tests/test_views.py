import dagster as dg
from django.contrib.messages import get_messages
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse

from common.tests.factories import UserFactory
from pipelines import defs
from pipelines.partitions import bss_instances_partitions_def
from viz.snapshots import get_launch_requests, get_refresh_requested, refresh_snapshots
from viz.status import get_monitored_pipelines, get_upstream_asset_keys

LOCMEM_CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
ASSET_GRAPH = defs.resolve_asset_graph()
PIPELINE_ASSET_KEYS = get_upstream_asset_keys(ASSET_GRAPH, dg.AssetKey("imported_baseline"))


@override_settings(CACHES=LOCMEM_CACHES)
class PipelineStatusViewTestCase(TestCase):
    """
    Tests for the pipeline status views for the BSS import pipeline, using a temporary Dagster instance.
    """

    pipeline = "imported_baseline"
    complete_partition = "Mali~ML01~2020-01-01"
    started_partition = "Niger~NE01~2021-01-01"
    asset_keys = PIPELINE_ASSET_KEYS

    @classmethod
    def setUpTestData(cls):
        """
        Create a user with access to the Dagster UI and a user without it.
        """
        cls.user = UserFactory()
        cls.user_without_permission = UserFactory(is_superuser=False)

    def setUp(self):
        """
        Create a temporary Dagster instance with one complete partition and one partially materialized partition,
        and cache the snapshots as the `pipeline_status_sensor` would.
        """
        cache.clear()
        instance_context = dg.instance_for_test()
        self.instance = instance_context.__enter__()
        self.addCleanup(instance_context.__exit__, None, None, None)

        self.instance.add_dynamic_partitions(
            bss_instances_partitions_def.name, [self.complete_partition, self.started_partition]
        )
        for asset_key in self.asset_keys:
            self.instance.report_runless_asset_event(
                dg.AssetMaterialization(asset_key=asset_key, partition=self.complete_partition)
            )
        self.instance.report_runless_asset_event(
            dg.AssetMaterialization(asset_key=self.asset_keys[0], partition=self.started_partition)
        )
        refresh_snapshots(self.instance, get_monitored_pipelines(ASSET_GRAPH))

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
        Users without permission to access the Dagster UI cannot see the pipeline status, refresh it or launch runs.
        """
        self.client.force_login(self.user_without_permission)
        for method, url in [
            ("get", reverse("viz:pipeline_status")),
            ("get", reverse("viz:pipeline_status_snapshot")),
            ("post", reverse("viz:pipeline_status_refresh")),
            ("post", reverse("viz:pipeline_status_launch")),
        ]:
            with self.subTest(url=url), self.assertLogs("django.request", level="WARNING"):
                self.assertEqual(getattr(self.client, method)(url).status_code, 403)
        self.assertIsNone(get_refresh_requested())

    def test_pipeline_status_without_snapshot(self):
        """
        Before the sensor has built a snapshot, the page explains that one is on the way and reloads automatically.
        """
        cache.clear()
        response = self.get()
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "There is no snapshot yet")
        self.assertContains(response, 'data-auto-reload="true"')
        self.assertNotIn("snapshot", response.context)

    def test_pipeline_status(self):
        """
        The only monitored pipeline is selected automatically, with its KPIs, heatmap and run information.
        """
        response = self.get()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["selected_pipeline"], self.pipeline)
        overview = response.context["pipelines"][0]["overview"]
        self.assertEqual(overview.label, "BSS import")
        self.assertEqual(overview.partition_count, 2)
        self.assertEqual(overview.percent_complete, 50)
        kpis = {kpi["status"]: kpi["count"] for kpi in response.context["kpis"]}
        self.assertEqual(kpis["Complete"], 1)
        self.assertEqual(kpis["Incomplete"], 1)
        self.assertEqual(response.context["failures"], [])
        self.assertIsNone(response.context["root_failure_chart"])
        self.assertEqual(
            response.context["heatmap"]["data"][0]["y"], [self.complete_partition, self.started_partition]
        )
        self.assertEqual(response.context["groups"], ["Mali", "Niger"])
        self.assertEqual(response.context["snapshot"].last_materialization.partition_key, self.complete_partition)
        self.assertContains(response, '<label for="id_group">Country</label>', html=True)
        self.assertFalse(response.context["is_stale"])

    def test_pipeline_status_filtered_by_group(self):
        """
        The pipeline status can be filtered by group, i.e. country for the BSS import pipeline.
        """
        response = self.get(pipeline=self.pipeline, group="Niger")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["partition_count"], 1)
        self.assertEqual(response.context["heatmap"]["data"][0]["y"], [self.started_partition])

    def test_kpi_cards_filter_by_status(self):
        """
        Each KPI card links to the page filtered by its status, and the active card links back to all statuses.
        """
        kpis = {kpi["status"]: kpi for kpi in self.get(pipeline=self.pipeline).context["kpis"]}
        self.assertIn("status=Complete", kpis["Complete"]["url"])
        response = self.get(pipeline=self.pipeline, status="Complete", heatmap_page="1")
        self.assertEqual(response.context["heatmap"]["data"][0]["y"], [self.complete_partition])
        kpis = {kpi["status"]: kpi for kpi in response.context["kpis"]}
        self.assertTrue(kpis["Complete"]["is_active"])
        self.assertNotIn("status=", kpis["Complete"]["url"])
        # Changing a filter resets the pagination
        self.assertNotIn("heatmap_page", kpis["Incomplete"]["url"])

    def test_pipeline_not_found(self):
        """
        Pipelines that aren't monitored return a 404.
        """
        with self.assertLogs("django.request", level="WARNING"):
            response = self.get(pipeline="consolidated_fixture")
        self.assertEqual(response.status_code, 404)

    def test_pipeline_status_partition(self):
        """
        The partition section shows the status of each asset, its runs, and the assets a launch would materialize.
        """
        response = self.get(pipeline=self.pipeline, partition=self.started_partition)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["partition_status"], "Incomplete")
        assets = response.context["assets"]
        self.assertEqual(assets[0]["asset_key"], "corrected_files")
        self.assertEqual(assets[0]["status"], "Materialized")
        self.assertIsNotNone(assets[0]["last_materialized"])
        self.assertEqual(assets[-1]["asset_key"], "imported_baseline")
        self.assertEqual(assets[-1]["status"], "Missing")
        self.assertEqual(response.context["partition_runs"], [])
        self.assertTrue(response.context["can_launch"])
        self.assertEqual(response.context["launch_assets"], [key.to_user_string() for key in self.asset_keys[1:]])
        self.assertContains(response, "<svg")
        self.assertContains(response, 'id="partition"')

    def test_pipeline_status_partition_not_found(self):
        """
        Partitions that don't exist return a 404.
        """
        with self.assertLogs("django.request", level="WARNING"):
            response = self.get(pipeline=self.pipeline, partition="Mali~XX99~2020-01-01")
        self.assertEqual(response.status_code, 404)

    def test_legacy_urls_redirect(self):
        """
        The urls of the earlier separate pipeline and partition pages redirect to the combined page.
        """
        self.client.force_login(self.user)
        response = self.client.get(f"{reverse('viz:pipeline_status')}{self.pipeline}/{self.started_partition}/")
        self.assertRedirects(
            response,
            f"{reverse('viz:pipeline_status')}?pipeline={self.pipeline}&partition=Niger%7ENE01%7E2021-01-01",
            status_code=301,
        )
        response = self.client.get(f"{reverse('viz:pipeline_status')}{self.pipeline}/")
        self.assertRedirects(response, f"{reverse('viz:pipeline_status')}?pipeline={self.pipeline}", status_code=301)

    def test_snapshot_state(self):
        """
        The snapshot endpoint reports when the snapshots were updated and whether a refresh is outstanding.
        """
        self.client.force_login(self.user)
        state = self.client.get(reverse("viz:pipeline_status_snapshot")).json()
        self.assertIsNotNone(state["updated"])
        self.assertFalse(state["refresh_requested"])

    def test_refresh(self):
        """
        Refreshing records a request for the sensor, and returns to the page that made it.
        """
        self.client.force_login(self.user)
        next_url = f"{reverse('viz:pipeline_status')}?pipeline={self.pipeline}"
        response = self.client.post(reverse("viz:pipeline_status_refresh"), {"next": next_url})
        self.assertRedirects(response, next_url)
        self.assertIsNotNone(get_refresh_requested())
        self.assertTrue(self.client.get(reverse("viz:pipeline_status_snapshot")).json()["refresh_requested"])

    def test_refresh_ignores_unsafe_next_url(self):
        """
        Refreshing never redirects to another site.
        """
        self.client.force_login(self.user)
        response = self.client.post(reverse("viz:pipeline_status_refresh"), {"next": "https://example.com/"})
        self.assertRedirects(response, reverse("viz:pipeline_status"))

    def test_launch(self):
        """
        Launching records a request for the sensor, once per partition, and the page shows it as requested.
        """
        self.client.force_login(self.user)
        for _ in range(2):
            response = self.client.post(
                reverse("viz:pipeline_status_launch"),
                {"pipeline": self.pipeline, "partition": self.started_partition},
            )
        self.assertRedirects(response, reverse("viz:pipeline_status"), fetch_redirect_response=False)
        requests = list(get_launch_requests().values())
        self.assertEqual(
            [(request.slug, request.partition_key) for request in requests], [(self.pipeline, self.started_partition)]
        )
        self.assertEqual(requests[0].requested_by, self.user.get_username())
        self.assertIn("Run requested", str(list(get_messages(response.wsgi_request))[0]))
        response = self.get(pipeline=self.pipeline, partition=self.started_partition)
        self.assertIn(self.started_partition, response.context["pending_launches"])
        self.assertContains(response, "Run requested")

    def test_launch_complete_partition(self):
        """
        A complete partition has nothing to launch.
        """
        self.client.force_login(self.user)
        response = self.client.post(
            reverse("viz:pipeline_status_launch"), {"pipeline": self.pipeline, "partition": self.complete_partition}
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(get_launch_requests(), {})
        self.assertIn("already materialized", str(list(get_messages(response.wsgi_request))[0]))
