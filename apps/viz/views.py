"""
Views for visualizing the status and quality of the HEA data and pipelines.

The pipeline status views only read the JSON snapshots that the `pipeline_status_sensor` in the `pipelines` code
location writes to the cache, and link to the Dagster UI for anything else, so they don't use Dagster.
"""

import datetime
import json
import logging
import os
import pickle
import zipfile
from collections import Counter
from io import BytesIO
from urllib.parse import quote, urlencode

import graphviz
import openpyxl
import plotly.graph_objects as go
from dagster import AssetKey, AssetRecordsFilter, DagsterInstance
from django.contrib.auth.mixins import LoginRequiredMixin, PermissionRequiredMixin
from django.core.paginator import Page, Paginator
from django.http import Http404, HttpRequest
from django.urls import reverse
from django.utils.dateparse import parse_datetime
from django.views.generic import TemplateView
from openpyxl.utils import get_column_letter
from plotly.utils import PlotlyJSONEncoder
from upath import UPath

from baseline.models import LivelihoodZoneBaseline

from .snapshots import (
    STALE_SENSOR_TICK_AGE,
    AssetStatus,
    PartitionStatus,
    get_index,
    get_snapshot,
)

logger = logging.getLogger(__name__)

# The name of pipelines.partitions.bss_instances_partitions_def. Importing it would load the Dagster definitions.
BSS_INSTANCES_PARTITIONS = "bss_instances"

FAILURES_PER_PAGE = 50
HEATMAP_PARTITIONS_PER_PAGE = 200

# Query parameters that select what the pipeline status page shows. Changing a filter resets the pagination.
FILTER_PARAMS = ("pipeline", "group", "status", "asset")
PAGE_PARAMS = ("failures_page", "heatmap_page")

# Tag that Dagster sets on runs for a single partition
PARTITION_TAG = "dagster/partition"

# Colors from the Dagster UI light theme (accent-green, accent-red, accent-blue and core-gray200)
STATUS_COLORS = {
    AssetStatus.MATERIALIZED: "#2ECC81",
    AssetStatus.FAILED: "#C72A1C",
    AssetStatus.IN_PROGRESS: "#4F43DD",
    AssetStatus.MISSING: "#C2C7D0",
}

PARTITION_STATUS_COLORS = {
    PartitionStatus.COMPLETE: STATUS_COLORS[AssetStatus.MATERIALIZED],
    PartitionStatus.FAILED: STATUS_COLORS[AssetStatus.FAILED],
    PartitionStatus.IN_PROGRESS: STATUS_COLORS[AssetStatus.IN_PROGRESS],
    PartitionStatus.INCOMPLETE: "#F2A93B",
    PartitionStatus.NOT_STARTED: STATUS_COLORS[AssetStatus.MISSING],
}


def get_dagster_url(path: str) -> str:
    """
    Return the url for a page in the Dagster UI, served through the Django proxy.
    """
    return f"/{os.environ.get('DAGSTER_WEBSERVER_PREFIX', 'pipelines')}/{path}"


def get_dagster_asset_url(asset_key: str, **params: str) -> str:
    """
    Return the url for an asset in the Dagster UI, with optional query parameters such as `view=lineage`.

    `asset_key` is a user string, so prefixed asset keys like `drc_price/normalized` keep their `/` separators.
    """
    url = get_dagster_url(f"assets/{quote(asset_key, safe='/')}")
    return f"{url}?{urlencode(params, quote_via=quote, safe='')}" if params else url


def get_dagster_asset_partition_url(asset_key: str, partition_key: str) -> str:
    """
    Return the url for the partitions view of an asset in the Dagster UI, with the partition selected.
    """
    return get_dagster_asset_url(asset_key, view="partitions", partition=partition_key)


def get_dagster_run_url(run_id: str) -> str:
    """
    Return the url for a run in the Dagster UI.
    """
    return get_dagster_url(f"runs/{run_id}")


def get_dagster_partition_runs_url(partition_key: str) -> str:
    """
    Return the url for the Dagster UI runs list, filtered to the runs for a partition.
    """
    return get_dagster_url(f"runs?{urlencode({'q[]': f'tag:{PARTITION_TAG}={partition_key}'}, quote_via=quote)}")


def get_run_context(run: dict | None) -> dict | None:
    """
    Return a run from a snapshot with its times as datetimes and its url in the Dagster UI, for the templates.
    """
    if not run:
        return None
    return {
        **run,
        "url": get_dagster_run_url(run["run_id"]),
        "start_time": parse_datetime(run["start_time"]) if run["start_time"] else None,
        "end_time": parse_datetime(run["end_time"]) if run["end_time"] else None,
    }


def get_materialization_context(materialization: dict | None) -> dict | None:
    """
    Return a materialization from a snapshot with its time as a datetime and its run url, for the templates.
    """
    if not materialization:
        return None
    return {
        **materialization,
        "timestamp": parse_datetime(materialization["timestamp"]),
        "run_url": get_dagster_run_url(materialization["run_id"]),
    }


def get_overview_context(overview: dict) -> dict:
    """
    Return the overview of a pipeline with the failed count, percent complete and status bar, for the templates.
    """
    partition_count = overview["partition_count"]
    status_counts = overview["status_counts"]
    return {
        **overview,
        "failed_count": status_counts.get(PartitionStatus.FAILED, 0),
        "percent_complete": (
            100 * status_counts.get(PartitionStatus.COMPLETE, 0) / partition_count if partition_count else 0
        ),
        "status_bar": [
            {
                "status": str(status),
                "count": status_counts.get(status, 0),
                "percent": 100 * status_counts.get(status, 0) / partition_count,
                "color": PARTITION_STATUS_COLORS[status],
            }
            for status in PartitionStatus
            if partition_count and status_counts.get(status, 0)
        ],
        "latest_run": get_run_context(overview["latest_run"]),
        "last_materialization": get_materialization_context(overview["last_materialization"]),
        "updated": parse_datetime(overview["updated"]),
    }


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


def get_status_heatmap_figure(assets: list[str], partitions: list[dict]) -> dict:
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

    partition_keys = [partition["key"] for partition in partitions]
    figure = go.Figure(
        go.Heatmap(
            z=[[status_codes[status] for status in partition["asset_statuses"]] for partition in partitions],
            x=assets,
            y=partition_keys,
            customdata=[partition["asset_statuses"] for partition in partitions],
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
        height=160 + 22 * len(partitions),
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


def get_root_failure_figure(failed_partitions: list[dict], assets: list[str], urls: dict[str, str]) -> dict | None:
    """
    Return the JSON data for a Plotly bar chart of the number of failed partitions at each root failure asset.

    Each bar carries the url that filters the page to that asset, for the click handler. Returns None if there are
    no failed partitions.
    """
    counts = Counter(asset for partition in failed_partitions for asset in partition["root_failures"])
    chart_assets = [asset for asset in assets if counts[asset]]
    if not chart_assets:
        return None
    figure = go.Figure(
        go.Bar(
            x=[counts[asset] for asset in chart_assets],
            y=chart_assets,
            orientation="h",
            marker_color=STATUS_COLORS[AssetStatus.FAILED],
            customdata=[urls[asset] for asset in chart_assets],
            hovertemplate="%{y}: %{x} failed partitions<extra></extra>",
        )
    )
    figure.update_layout(
        height=80 + 26 * len(chart_assets),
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
            # Escape backslashes in error messages, which Graphviz would treat as escape sequences
            tooltip=graphviz.escape(tooltips.get(asset_key, f"{asset_key}: {status}")),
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
        overviews = [get_overview_context(overview) for overview in index["pipelines"]] if index else []
        checked = parse_datetime(index["updated"]) if index else None

        slug = self.request.GET.get("pipeline") or (overviews[0]["slug"] if len(overviews) == 1 else "")
        context.update(
            {
                "title": "Pipeline Status",
                "index": index,
                "now": now,
                "checked": checked,
                "is_stale": bool(checked and now - checked > STALE_SENSOR_TICK_AGE),
                "pipelines": [
                    {"overview": overview, "url": get_page_url(self.request, pipeline=overview["slug"])}
                    for overview in overviews
                ],
                "selected_pipeline": slug,
            }
        )
        # Until the sensor has built the first snapshot, show the page without the pipeline, keeping the query
        # string, so that it shows the requested pipeline when it reloads with the first snapshot.
        if slug and index:
            snapshot = get_snapshot(slug)
            if snapshot is None:
                raise Http404(f"Pipeline '{slug}' is not monitored")
            context.update(self.get_pipeline_context(snapshot))
            partition_key = self.request.GET.get("partition")
            if partition_key:
                context.update(self.get_partition_context(snapshot, partition_key))
        return context

    def get_pipeline_context(self, snapshot: dict) -> dict:
        """
        Return the context for the pipeline section: run metadata, KPI cards, root failure chart, failures and heatmap.
        """
        request = self.request
        partitions = snapshot["partitions"]
        group = request.GET.get("group", "")
        partition_status = request.GET.get("status", "")
        asset = request.GET.get("asset", "")

        group_partitions = [partition for partition in partitions if not group or partition["group"] == group]
        filtered_partitions = [
            partition
            for partition in group_partitions
            if (not partition_status or partition["status"] == partition_status)
            and (not asset or asset in partition["root_failures"])
        ]

        group_counts = Counter(partition["status"] for partition in group_partitions)
        kpis = [
            {
                "status": str(status),
                "count": group_counts[status],
                "color": PARTITION_STATUS_COLORS[status],
                "is_active": partition_status == status,
                "url": get_page_url(request, status=None if partition_status == status else str(status)),
            }
            for status in PartitionStatus
        ]

        # The chart counts the failed partitions, so its links select the Failed status as well as the asset
        root_failure_chart = get_root_failure_figure(
            [partition for partition in group_partitions if partition["status"] == PartitionStatus.FAILED],
            snapshot["assets"],
            {
                asset_key: get_page_url(request, "failures", asset=asset_key, status=str(PartitionStatus.FAILED))
                for asset_key in snapshot["assets"]
            },
        )

        failures_page = Paginator(
            [partition for partition in filtered_partitions if partition["status"] == PartitionStatus.FAILED],
            FAILURES_PER_PAGE,
        ).get_page(request.GET.get("failures_page"))
        failures = [
            {
                "partition_key": partition["key"],
                "group": partition["group"],
                "url": get_page_url(request, "partition", partition=partition["key"]),
                "root_failures": [
                    {"asset_key": asset_key, "url": get_dagster_asset_partition_url(asset_key, partition["key"])}
                    for asset_key in partition["root_failures"]
                ],
                "error": partition["error"],
                "run_url": get_dagster_run_url(partition["run_id"]) if partition["run_id"] else None,
            }
            for partition in failures_page.object_list
        ]

        heatmap_page = Paginator(filtered_partitions, HEATMAP_PARTITIONS_PER_PAGE).get_page(
            request.GET.get("heatmap_page")
        )

        return {
            "snapshot": snapshot,
            "latest_run": get_run_context(snapshot["latest_run"]),
            "last_materialization": get_materialization_context(snapshot["last_materialization"]),
            "terminal_asset_url": get_dagster_asset_url(snapshot["terminal_asset"], view="partitions"),
            "lineage_url": get_dagster_asset_url(snapshot["terminal_asset"], view="lineage"),
            "groups": sorted({partition["group"] for partition in partitions if partition["group"]}),
            "partition_statuses": [str(status) for status in PartitionStatus],
            "selected_group": group,
            "selected_status": partition_status,
            "selected_asset": asset,
            "clear_asset_url": get_page_url(request, "failures", asset=None),
            "kpis": kpis,
            "partition_count": len(filtered_partitions),
            "root_failure_chart": root_failure_chart,
            "failures": failures,
            "failures_page": failures_page,
            "failures_page_urls": self.get_page_urls(failures_page, "failures_page", "failures"),
            "heatmap": (
                get_status_heatmap_figure(snapshot["assets"], list(heatmap_page.object_list))
                if heatmap_page.object_list
                else None
            ),
            "heatmap_page": heatmap_page,
            "heatmap_page_urls": self.get_page_urls(heatmap_page, "heatmap_page", "heatmap"),
            "partition_url": get_page_url(request, "partition", partition="PARTITION_KEY"),
            "legend": [{"status": str(status), "color": color} for status, color in STATUS_COLORS.items()],
        }

    def get_page_urls(self, page: Page, param: str, fragment: str) -> dict:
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

    def get_partition_context(self, snapshot: dict, partition_key: str) -> dict:
        """
        Return the context for the partition section, with links to the Dagster UI for the details.
        """
        partition = next(
            (partition for partition in snapshot["partitions"] if partition["key"] == partition_key), None
        )
        if partition is None:
            raise Http404(f"Partition '{partition_key}' does not exist")
        statuses = dict(zip(snapshot["assets"], partition["asset_statuses"]))
        root_failures = partition["root_failures"]
        assets = [
            {
                "asset_key": asset_key,
                "status": status,
                "is_root_failure": asset_key in root_failures,
                "url": get_dagster_asset_partition_url(asset_key, partition_key),
            }
            for asset_key, status in statuses.items()
        ]
        # The snapshot has the error for the first root failure, which is the one Dagster reached first
        error_asset = root_failures[0] if root_failures and partition["error"] else None
        return {
            "partition_key": partition_key,
            "partition_status": partition["status"],
            "root_failures": [asset for asset in assets if asset["is_root_failure"]],
            "partition_error": partition["error"],
            "partition_run_url": get_dagster_run_url(partition["run_id"]) if partition["run_id"] else None,
            "assets": assets,
            "partition_runs_url": get_dagster_partition_runs_url(partition_key),
            "close_partition_url": get_page_url(self.request, "failures", partition=None),
            # A pipeline's assets share its partitions definition, so only bss_instances pipelines have corrected_files
            "bss_viewer_url": (
                f"{reverse('viz:bss_viewer')}?{urlencode({'partition_key': partition_key})}"
                if "corrected_files" in snapshot["assets"]
                else None
            ),
            "graph_svg": get_asset_graph_svg(
                partition_key,
                statuses,
                snapshot["dependencies"],
                root_failures,
                {error_asset: f"{error_asset}: {partition['error']}"} if error_asset else None,
            ),
        }


def get_materialization_path(asset_key: str, partition_key: str) -> UPath | None:
    """
    Return the path of the latest materialization of an asset partition, or None if it has not been materialized.

    The path is recorded in the materialization metadata by the IO manager.
    """
    with DagsterInstance.get() as instance:
        records = instance.fetch_materializations(
            AssetRecordsFilter(asset_key=AssetKey(asset_key), asset_partitions=[partition_key]), limit=1
        ).records
    return UPath(records[0].asset_materialization.metadata["path"].value) if records else None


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
    path = get_materialization_path("corrected_files", partition_key)
    if not path:
        return None
    # The PickleIOManager stores the BytesIO returned by the corrected_files asset as a pickle
    with path.open("rb") as file:
        return pickle.load(file).getvalue()


# The instances asset that contains the Livelihood Strategies, and their row sources, for each worksheet
INSTANCES_ASSETS = {
    "Data": "livelihood_activity_instances",
    "Data2": "other_cash_income_instances",
    "Data3": "wild_foods_instances",
}


# The rows with the wealth groups in each worksheet, which the viewer keeps visible along with the labels in column A
FROZEN_ROWS = {
    "WB": range(3, 6),
    "Data": range(3, 6),
    "Data2": range(3, 6),
    "Data3": range(3, 6),
    "Summ": range(4, 5),
    "Exp factors": range(4, 5),
}


def get_row_sources(partition_key: str, sheet_name: str) -> dict[int, str]:
    """
    Return how the pipeline recognized the label in each row of a worksheet, formatted for display.

    The row sources are read from the latest materialization of the instances asset for the worksheet. Returns an
    empty dict if the worksheet doesn't contain Livelihood Activities or the asset has not been materialized.
    """
    if sheet_name not in INSTANCES_ASSETS:
        return {}
    path = get_materialization_path(INSTANCES_ASSETS[sheet_name], partition_key)
    if not path:
        return {}
    with path.open() as file:
        livelihood_strategies = json.load(file).get("LivelihoodStrategy", [])
    row_sources = {}
    for livelihood_strategy in livelihood_strategies:
        if livelihood_strategy["bss_sheet"] == sheet_name:
            for row, row_source in livelihood_strategy.get("row_sources", {}).items():
                # Instances materialized before the row sources included the attributes only contain the source
                if isinstance(row_source, str):
                    row_source = {"source": row_source, "attributes": {}}
                attributes = [f"{attribute}: {value}" for attribute, value in row_source["attributes"].items()]
                # The JSON IO Manager saves the row numbers as strings
                row_sources[int(row)] = "\n".join([row_source["source"], *attributes])
    return row_sources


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
        # The pipeline saves the rows from a worksheet named e.g. 'Data 2' as 'Data2', see get_bss_dataframe
        pipeline_sheet_name = next(
            (name for name in INSTANCES_ASSETS if name.lower() == sheet_name.replace(" ", "").lower()), sheet_name
        )
        context.update(
            {
                "sheet_names": sheet_names,
                "sheet_name": sheet_name,
                "columns": [get_column_letter(number) for number in range(1, len(rows[0]) + 1)] if rows else [],
                "rows": rows,
                "row_sources": get_row_sources(partition_key, pipeline_sheet_name),
                "frozen_rows": FROZEN_ROWS.get(pipeline_sheet_name, range(0)),
            }
        )
        return context
