"""
Views for visualizing the status and quality of the HEA data and pipelines.

The pipeline status views read the snapshots that the `pipeline_status_sensor` writes to the cache, so they never
load the Dagster definitions. Only the details of the single partition being viewed are read live from the Dagster
instance, so that run statuses and errors are current.
"""

import datetime
import json
import logging
import pickle
import zipfile
from io import BytesIO
from urllib.parse import urlencode

import graphviz
import openpyxl
import pandas as pd
import plotly.graph_objects as go
from dagster import AssetKey, AssetRecordsFilter, DagsterInstance
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin, PermissionRequiredMixin
from django.core.paginator import Paginator
from django.http import Http404, HttpRequest, HttpResponseRedirect, JsonResponse
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views import View
from django.views.generic import TemplateView
from openpyxl.utils import get_column_letter
from plotly.utils import PlotlyJSONEncoder
from upath import UPath

from baseline.models import LivelihoodZoneBaseline

from .snapshots import (
    MAX_SNAPSHOT_AGE,
    STALE_SNAPSHOT_AGE,
    get_index,
    get_launch_requests,
    get_refresh_requested,
    get_snapshot,
    request_launch,
    request_refresh,
)
from .status import (
    PARTITION_STATUS_COLORS,
    STATUS_COLORS,
    AssetStatus,
    PartitionStatus,
    PipelineSnapshot,
    get_asset_partition_details,
    get_assets_to_launch,
    get_dagster_asset_partition_url,
    get_dagster_asset_url,
    get_dagster_partition_runs_url,
    get_dagster_run_url,
    get_partition_runs,
    get_partition_status,
    get_root_failures,
)

logger = logging.getLogger(__name__)

# The name of pipelines.partitions.bss_instances_partitions_def. Importing it would load the Dagster definitions.
BSS_INSTANCES_PARTITIONS = "bss_instances"

FAILURES_PER_PAGE = 50
HEATMAP_PARTITIONS_PER_PAGE = 200

# Query parameters that select what the pipeline status page shows. Changing a filter resets the pagination.
FILTER_PARAMS = ("pipeline", "group", "status", "asset")
PAGE_PARAMS = ("failures_page", "heatmap_page")


def get_page_url(request: HttpRequest, fragment: str = "", **changes: str | None) -> str:
    """
    Return the url of the pipeline status page with some query parameters changed, and None values removed.

    Changing the pipeline also clears the other filters and the partition, and changing any filter resets the pages.
    """
    params = request.GET.copy()
    if "pipeline" in changes and changes["pipeline"] != params.get("pipeline"):
        for param in (*FILTER_PARAMS, "partition"):
            params.pop(param, None)
    if any(param in FILTER_PARAMS for param in changes):
        for param in PAGE_PARAMS:
            params.pop(param, None)
    for param, value in changes.items():
        if value in (None, ""):
            params.pop(param, None)
        else:
            params[param] = value
    query = params.urlencode()
    return reverse("viz:pipeline_status") + (f"?{query}" if query else "") + (f"#{fragment}" if fragment else "")


def get_plotly_json(figure: go.Figure) -> dict:
    """
    Return a Plotly figure as JSON-serializable data for the `json_script` template filter.
    """
    return json.loads(json.dumps(figure.to_plotly_json(), cls=PlotlyJSONEncoder))


def get_status_heatmap_figure(status_df: pd.DataFrame, asset_keys: list[str], partition_keys: list[str]) -> dict:
    """
    Return the JSON data for a Plotly heatmap of asset status, with a row for each partition and a column for each asset.
    """
    statuses = list(AssetStatus)
    status_codes = {status: code for code, status in enumerate(statuses)}
    # Stepped colorscale so that each integer status code gets a single, discrete color
    colorscale = []
    for code, status in enumerate(statuses):
        colorscale.append([code / len(statuses), STATUS_COLORS[status]])
        colorscale.append([(code + 1) / len(statuses), STATUS_COLORS[status]])

    page_df = status_df[status_df["partition_key"].isin(partition_keys)]
    pivot_df = page_df.pivot(index="partition_key", columns="asset_key", values="status").reindex(
        index=partition_keys, columns=asset_keys
    )
    figure = go.Figure(
        go.Heatmap(
            z=pivot_df.map(status_codes.get).values,
            x=asset_keys,
            y=partition_keys,
            customdata=pivot_df.map(str).values,
            colorscale=colorscale,
            zmin=-0.5,
            zmax=len(statuses) - 0.5,
            showscale=False,
            xgap=1,
            ygap=1,
            hovertemplate="<b>%{y}</b><br>%{x}: %{customdata}<extra></extra>",
        )
    )
    figure.update_layout(
        height=160 + 22 * len(partition_keys),
        margin={"l": 10, "r": 10, "t": 150, "b": 10},
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        xaxis={"side": "top", "tickangle": -45, "fixedrange": True},
        yaxis={
            "autorange": "reversed",
            "automargin": True,
            "fixedrange": True,
            "tickmode": "array",
            "tickvals": partition_keys,
        },
    )
    return get_plotly_json(figure)


def get_root_failure_figure(failed_df: pd.DataFrame, asset_keys: list[str], urls: dict[str, str]) -> dict | None:
    """
    Return the JSON data for a Plotly bar chart of the number of failed partitions at each root failure asset.

    Each bar carries the url that filters the page to that asset, for the click handler. Returns None if there are
    no failed partitions.
    """
    counts = failed_df["root_failures"].explode().value_counts()
    assets = [asset_key for asset_key in asset_keys if counts.get(asset_key)]
    if not assets:
        return None
    figure = go.Figure(
        go.Bar(
            x=[int(counts[asset_key]) for asset_key in assets],
            y=assets,
            orientation="h",
            marker_color=STATUS_COLORS[AssetStatus.FAILED],
            customdata=[urls[asset_key] for asset_key in assets],
            hovertemplate="%{y}: %{x} failed partitions<extra></extra>",
        )
    )
    figure.update_layout(
        height=80 + 26 * len(assets),
        margin={"l": 10, "r": 10, "t": 10, "b": 30},
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        xaxis={"fixedrange": True, "title": "Failed partitions"},
        yaxis={"autorange": "reversed", "automargin": True, "fixedrange": True},
    )
    return get_plotly_json(figure)


def get_asset_graph_svg(
    partition_key: str,
    statuses: dict[str, str],
    dependencies: dict[str, list[str]],
    root_failures: list[str],
    tooltips: dict[str, str] | None = None,
) -> str | None:
    """
    Return an SVG diagram of the assets in the pipeline for a partition, colored by status.

    Root failures are drawn with a heavy border, and each asset links to its partition in the Dagster UI.
    Returns None if the Graphviz `dot` executable is not installed.
    """
    tooltips = tooltips or {}
    dot = graphviz.Digraph(
        graph_attr={"rankdir": "LR", "bgcolor": "transparent"},
        node_attr={"shape": "box", "style": "rounded,filled", "fontname": "sans-serif", "fontsize": "10"},
    )
    for asset_key, status in statuses.items():
        dot.node(
            asset_key,
            asset_key,
            fillcolor=STATUS_COLORS[status],
            fontcolor="white" if status in (AssetStatus.FAILED, AssetStatus.IN_PROGRESS) else "black",
            penwidth="3" if asset_key in root_failures else "1",
            URL=get_dagster_asset_partition_url(asset_key, partition_key),
            target="_top",
            tooltip=tooltips.get(asset_key, f"{asset_key}: {status}"),
        )
    for asset_key, parents in dependencies.items():
        for parent in parents:
            dot.edge(parent, asset_key)
    try:
        svg = dot.pipe(format="svg", encoding="utf-8")
    except graphviz.ExecutableNotFound:
        logger.warning("Graphviz dot executable not found, so the pipeline asset graph cannot be drawn")
        return None
    # Strip the XML declaration and doctype so that the SVG can be embedded in the page
    return svg[svg.index("<svg") :]


def get_snapshot_or_404(slug: str) -> PipelineSnapshot:
    """
    Return the cached snapshot for a pipeline, or raise Http404 if there isn't one.
    """
    snapshot = get_snapshot(slug)
    if snapshot is None:
        raise Http404(f"Pipeline '{slug}' is not monitored, or doesn't have a status snapshot yet")
    return snapshot


def get_redirect_url(request: HttpRequest) -> str:
    """
    Return the safe `next` url from a POST request, or the pipeline status page.
    """
    next_url = request.POST.get("next", "")
    if url_has_allowed_host_and_scheme(
        next_url, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        return next_url
    return reverse("viz:pipeline_status")


class PipelineStatusMixin(LoginRequiredMixin, PermissionRequiredMixin):
    """
    Restrict the pipeline status views to users with access to the Dagster UI.
    """

    permission_required = "common.access_dagster_ui"
    login_url = "/admin/login/"
    raise_exception = False


class PipelineStatusView(PipelineStatusMixin, TemplateView):
    """
    Show the status of the monitored pipelines, one pipeline in detail, and optionally one partition in detail.

    The query string holds all the state, so views can be shared and the browser history works:
    `pipeline`, `group`, `status`, `asset` (a root failure asset), `partition`, `failures_page` and `heatmap_page`.
    """

    template_name = "viz/pipeline_status.html"

    def get_context_data(self, **kwargs) -> dict:
        """
        Build the overview from the cached index, and the pipeline and partition sections from the snapshot.
        """
        context = super().get_context_data(**kwargs)
        now = datetime.datetime.now(datetime.timezone.utc)
        index = get_index()
        refresh_requested = get_refresh_requested()
        launch_requests = get_launch_requests(now)
        pipelines = index.pipelines if index else []
        oldest_update = index.oldest_update if index else None

        slug = self.request.GET.get("pipeline") or (pipelines[0].slug if len(pipelines) == 1 else "")
        context.update(
            {
                "title": "Pipeline Status",
                "index": index,
                "now": now,
                "oldest_update": oldest_update,
                "is_stale": bool(oldest_update and now - oldest_update > STALE_SNAPSHOT_AGE),
                "max_snapshot_age_minutes": int(MAX_SNAPSHOT_AGE.total_seconds() // 60),
                "refresh_requested": refresh_requested,
                # The partitions of the selected pipeline with a run requested, for which the sensor hasn't run yet
                "pending_launches": {
                    request.partition_key: request for request in launch_requests.values() if request.slug == slug
                },
                "has_pending_launches": bool(launch_requests),
                "pipelines": [
                    {"overview": overview, "url": get_page_url(self.request, pipeline=overview.slug)}
                    for overview in pipelines
                ],
                "selected_pipeline": slug,
                "partition_status_colors": [
                    {"status": str(status), "color": color} for status, color in PARTITION_STATUS_COLORS.items()
                ],
                "snapshot_url": reverse("viz:pipeline_status_snapshot"),
                "refresh_url": reverse("viz:pipeline_status_refresh"),
                "launch_url": reverse("viz:pipeline_status_launch"),
                "current_url": self.request.get_full_path(),
            }
        )
        if slug:
            snapshot = get_snapshot_or_404(slug)
            context.update(self.get_pipeline_context(snapshot))
            partition_key = self.request.GET.get("partition")
            if partition_key:
                context.update(self.get_partition_context(snapshot, partition_key))
        return context

    def get_pipeline_context(self, snapshot: PipelineSnapshot) -> dict:
        """
        Return the context for the pipeline section: run metadata, KPI cards, root failure chart, failures and heatmap.
        """
        request = self.request
        summary_df = snapshot.summary_df
        group = request.GET.get("group", "")
        partition_status = request.GET.get("status", "")
        asset = request.GET.get("asset", "")

        group_df = summary_df[summary_df["group"] == group] if group else summary_df
        filtered_df = group_df
        if partition_status:
            filtered_df = filtered_df[filtered_df["status"] == partition_status]
        if asset:
            filtered_df = filtered_df[filtered_df["root_failures"].map(lambda root_failures: asset in root_failures)]

        group_counts = group_df["status"].value_counts()
        kpis = [
            {
                "status": str(status),
                "count": int(group_counts.get(status, 0)),
                "color": PARTITION_STATUS_COLORS[status],
                "is_active": partition_status == status,
                "url": get_page_url(request, status=None if partition_status == status else str(status)),
            }
            for status in PartitionStatus
        ]

        failed_group_df = group_df[group_df["status"] == PartitionStatus.FAILED]
        root_failure_chart = get_root_failure_figure(
            failed_group_df,
            snapshot.asset_keys,
            {asset_key: get_page_url(request, "failures", asset=asset_key) for asset_key in snapshot.asset_keys},
        )

        failures_df = filtered_df[filtered_df["status"] == PartitionStatus.FAILED]
        failures_page = Paginator(failures_df.to_dict("records"), FAILURES_PER_PAGE).get_page(
            request.GET.get("failures_page")
        )
        failures = [
            {
                "partition_key": row["partition_key"],
                "group": row["group"],
                "url": get_page_url(request, "partition", partition=row["partition_key"]),
                "root_failures": [
                    {"asset_key": asset_key, "url": get_dagster_asset_partition_url(asset_key, row["partition_key"])}
                    for asset_key in row["root_failures"]
                ],
                "error": row["error"],
                "run_url": get_dagster_run_url(row["run_id"]) if row["run_id"] else None,
            }
            for row in failures_page.object_list
        ]

        heatmap_page = Paginator(filtered_df["partition_key"].tolist(), HEATMAP_PARTITIONS_PER_PAGE).get_page(
            request.GET.get("heatmap_page")
        )

        return {
            "snapshot": snapshot,
            "overview": snapshot.overview,
            "terminal_asset_url": get_dagster_asset_url(snapshot.terminal_asset, view="partitions"),
            "lineage_url": get_dagster_asset_url(snapshot.terminal_asset, view="lineage"),
            "groups": sorted(group for group in summary_df["group"].unique() if group),
            "partition_statuses": [str(status) for status in PartitionStatus],
            "selected_group": group,
            "selected_status": partition_status,
            "selected_asset": asset,
            "clear_asset_url": get_page_url(request, "failures", asset=None),
            "kpis": kpis,
            "partition_count": len(filtered_df),
            "root_failure_chart": root_failure_chart,
            "failures": failures,
            "failures_page": failures_page,
            "failures_page_urls": self.get_page_urls(failures_page, "failures_page", "failures"),
            "heatmap": (
                get_status_heatmap_figure(snapshot.status_df, snapshot.asset_keys, list(heatmap_page.object_list))
                if heatmap_page.object_list
                else None
            ),
            "heatmap_page": heatmap_page,
            "heatmap_page_urls": self.get_page_urls(heatmap_page, "heatmap_page", "heatmap"),
            "partition_url": get_page_url(request, "partition", partition="PARTITION_KEY"),
            "legend": [{"status": str(status), "color": color} for status, color in STATUS_COLORS.items()],
        }

    def get_page_urls(self, page, param: str, fragment: str) -> dict:
        """
        Return the urls for the previous and next pages of a paginated section.
        """
        return {
            "previous": (
                get_page_url(self.request, fragment, **{param: str(page.previous_page_number())})
                if page.has_previous()
                else None
            ),
            "next": (
                get_page_url(self.request, fragment, **{param: str(page.next_page_number())})
                if page.has_next()
                else None
            ),
        }

    def get_partition_context(self, snapshot: PipelineSnapshot, partition_key: str) -> dict:
        """
        Return the context for the partition section, with run details and errors read live from Dagster.
        """
        statuses = snapshot.get_partition_statuses(partition_key)
        if not statuses:
            raise Http404(f"Partition '{partition_key}' does not exist")
        root_failures = get_root_failures(statuses, snapshot.dependencies)
        try:
            with DagsterInstance.get() as instance:
                details = get_asset_partition_details(instance, snapshot.asset_keys, partition_key)
                runs = get_partition_runs(instance, partition_key)
        except Exception:
            logger.exception("Failed to read the live details for partition %s", partition_key)
            messages.warning(self.request, "The live run details from Dagster are not available.")
            details, runs = {}, []

        assets = []
        for asset_key, status in statuses.items():
            asset_details = details.get(asset_key, {})
            assets.append(
                {
                    "asset_key": asset_key,
                    "status": str(status),
                    "is_root_failure": asset_key in root_failures,
                    "url": get_dagster_asset_partition_url(asset_key, partition_key),
                    "last_materialized": asset_details.get("last_materialized"),
                    "last_materialized_run_url": (
                        get_dagster_run_url(asset_details["last_materialized_run_id"])
                        if asset_details.get("last_materialized_run_id")
                        else None
                    ),
                    "latest_run": asset_details.get("latest_run"),
                    "failure": asset_details.get("failure"),
                }
            )
        partition_status = get_partition_status(statuses, snapshot.terminal_asset)
        launch_assets = get_assets_to_launch(statuses, snapshot.dependencies)
        return {
            "partition_key": partition_key,
            "partition_status": str(partition_status),
            "partition_group": next(
                iter(snapshot.status_df.loc[snapshot.status_df["partition_key"] == partition_key, "group"]), ""
            ),
            "root_failures": [asset for asset in assets if asset["is_root_failure"]],
            "assets": assets,
            "partition_runs": runs,
            "partition_runs_url": get_dagster_partition_runs_url(partition_key),
            "close_partition_url": get_page_url(self.request, "failures", partition=None),
            # A pipeline's assets share its partitions definition, so only bss_instances pipelines have corrected_files
            "bss_viewer_url": (
                f"{reverse('viz:bss_viewer')}?{urlencode({'partition_key': partition_key})}"
                if "corrected_files" in snapshot.asset_keys
                else None
            ),
            "launch_assets": launch_assets,
            "can_launch": bool(launch_assets) and partition_status != PartitionStatus.IN_PROGRESS,
            "graph_svg": get_asset_graph_svg(
                partition_key,
                statuses,
                snapshot.dependencies,
                root_failures,
                {
                    asset["asset_key"]: f"{asset['asset_key']}: {asset['failure'].message}"
                    for asset in assets
                    if asset["failure"]
                },
            ),
        }


class PipelineStatusSnapshotView(PipelineStatusMixin, View):
    """
    Return when the snapshots were last updated, so the page can tell when newer data is available.
    """

    def get(self, request: HttpRequest) -> JsonResponse:
        """
        Return the update time of the index and whether a refresh is outstanding.
        """
        index = get_index()
        return JsonResponse(
            {
                "updated": index.updated.isoformat() if index and index.updated else None,
                "refresh_requested": get_refresh_requested() is not None,
                "launches_requested": len(get_launch_requests()),
            }
        )


class PipelineStatusRefreshView(PipelineStatusMixin, View):
    """
    Ask the `pipeline_status_sensor` to rebuild every snapshot on its next evaluation.
    """

    def post(self, request: HttpRequest) -> HttpResponseRedirect:
        """
        Record the refresh request and return to the page that made it.
        """
        request_refresh()
        messages.info(request, "Refresh requested. The page will reload when the new snapshot is ready.")
        return HttpResponseRedirect(get_redirect_url(request))


class PipelineStatusLaunchView(PipelineStatusMixin, View):
    """
    Ask the `pipeline_status_sensor` to launch a run that completes a partition.

    The sensor launches the run on its next evaluation, within a minute, materializing the assets that are not
    materialized at that time and everything downstream of them.
    """

    def post(self, request: HttpRequest) -> HttpResponseRedirect:
        """
        Record the launch request for the posted pipeline and partition, and return to the page that made it.
        """
        snapshot = get_snapshot_or_404(request.POST.get("pipeline", ""))
        partition_key = request.POST.get("partition", "")
        statuses = snapshot.get_partition_statuses(partition_key)
        if not statuses:
            raise Http404(f"Partition '{partition_key}' does not exist")
        redirect_url = get_redirect_url(request)
        if get_partition_status(statuses, snapshot.terminal_asset) == PartitionStatus.IN_PROGRESS:
            messages.warning(request, f"{partition_key} is already in progress.")
            return HttpResponseRedirect(redirect_url)
        asset_keys = get_assets_to_launch(statuses, snapshot.dependencies)
        if not asset_keys:
            messages.info(request, f"Every asset for {partition_key} is already materialized.")
            return HttpResponseRedirect(redirect_url)
        request_launch(snapshot.slug, partition_key, request.user.get_username())
        logger.info("User %s requested a run for partition %s", request.user, partition_key)
        messages.success(
            request,
            f"Run requested for {partition_key}, from {asset_keys[0]}. The pipeline_status_sensor launches it within a "
            "minute, and this page reloads when it starts.",
        )
        return HttpResponseRedirect(redirect_url)


def get_bss_content(partition_key: str, corrected: bool) -> bytes | None:
    """
    Return the content of the original or corrected BSS for a `bss_instances` partition.

    The original BSS is the file uploaded to the Livelihood Zone Baseline, and the corrected BSS is the latest
    materialization of the `corrected_files` asset. Returns None if the corrected BSS has not been materialized.
    """
    if not corrected:
        livelihood_zone_baseline = LivelihoodZoneBaseline.objects.get_by_natural_key(*partition_key.split("~")[1:])
        with livelihood_zone_baseline.bss.open() as file:
            return file.read()
    with DagsterInstance.get() as instance:
        records = instance.fetch_materializations(
            AssetRecordsFilter(asset_key=AssetKey("corrected_files"), asset_partitions=[partition_key]), limit=1
        ).records
    if not records:
        return None
    # The PickleIOManager stores the BytesIO returned by the corrected_files asset as a pickle
    with UPath(records[0].asset_materialization.metadata["path"].value).open("rb") as file:
        return pickle.load(file).getvalue()


def read_worksheet(content: bytes, sheet_name: str, formulas: bool) -> tuple[list[str], str, list[list[str]]]:
    """
    Return the worksheet names, the selected worksheet name and the cells of the selected worksheet as strings.

    Selects `sheet_name` if the workbook contains it, otherwise the Data worksheet, otherwise the first worksheet.
    The cells contain the values saved in the file, or, if `formulas` is True, the formulas of cells that have one.
    Trailing empty rows and columns are removed, and the remaining rows are padded to the same length.
    """
    # openpyxl returns either the saved values or the formulas, depending on data_only, but not both at once
    workbook = openpyxl.load_workbook(BytesIO(content), read_only=True, data_only=not formulas)
    try:
        sheet_names = workbook.sheetnames
        if sheet_name not in sheet_names:
            sheet_name = "Data" if "Data" in sheet_names else sheet_names[0]
        worksheet = workbook[sheet_name]
        # Read every cell, like pandas.read_excel does, in case the dimensions saved in the worksheet are wrong
        worksheet.reset_dimensions()
        # Array formulas are returned as ArrayFormula objects with the formula in the text attribute
        rows = [
            ["" if value is None else str(getattr(value, "text", value)) for value in row]
            for row in worksheet.iter_rows(values_only=True)
        ]
    finally:
        workbook.close()
    last_row = max((number for number, row in enumerate(rows, start=1) if any(row)), default=0)
    last_col = max((number for row in rows for number, value in enumerate(row, start=1) if value), default=0)
    return sheet_names, sheet_name, [row[:last_col] + [""] * (last_col - len(row)) for row in rows[:last_row]]


class BSSViewerView(PipelineStatusMixin, TemplateView):
    """
    Show a worksheet from the original or corrected BSS for a Livelihood Zone Baseline as a spreadsheet grid.

    The baseline is identified by its `bss_instances` partition key, to match the pipeline status views, and the
    `file`, `sheet` and `formulas` query parameters select the file, the worksheet and whether to show formulas.
    """

    template_name = "viz/bss_viewer.html"

    def get_context_data(self, **kwargs) -> dict:
        """
        Read the selected worksheet from the selected BSS.
        """
        context = super().get_context_data(**kwargs)
        partition_key = self.request.GET.get("partition_key", "")
        corrected = self.request.GET.get("file") == "corrected"
        formulas = bool(self.request.GET.get("formulas"))
        with DagsterInstance.get() as instance:
            partition_keys = sorted(instance.get_dynamic_partitions(BSS_INSTANCES_PARTITIONS))
        context.update(
            {
                "title": "BSS Viewer",
                "partition_keys": partition_keys,
                "partition_key": partition_key,
                "corrected": corrected,
                "formulas": formulas,
            }
        )
        if not partition_key:
            return context
        if partition_key not in partition_keys:
            raise Http404(f"Partition '{partition_key}' does not exist")

        content = get_bss_content(partition_key, corrected)
        if content is None:
            context["error"] = "The corrected file has not been materialized for this baseline."
            return context
        try:
            sheet_names, sheet_name, rows = read_worksheet(content, self.request.GET.get("sheet", ""), formulas)
        except zipfile.BadZipFile:
            # shortcut: openpyxl can't read .xls files and no current BSS is one, use xlrd if .xls BSSs are loaded
            context["error"] = "Only .xlsx and .xlsm files can be displayed."
            return context
        context.update(
            {
                "sheet_names": sheet_names,
                "sheet_name": sheet_name,
                "columns": [get_column_letter(number) for number in range(1, len(rows[0]) + 1)] if rows else [],
                "rows": rows,
            }
        )
        return context
