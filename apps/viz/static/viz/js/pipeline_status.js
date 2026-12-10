/*
 * Pipeline status dashboard: draws the Plotly charts and scrolls to the opened partition.
 * All state is in the url, so every interaction is a plain link or form submission.
 */
(function () {
    "use strict";

    const root = document.getElementById("pipeline-status");
    if (!root) {
        return;
    }

    function readJson(id) {
        const element = document.getElementById(id);
        return element ? JSON.parse(element.textContent) : null;
    }

    // Heatmap of asset status by partition: clicking a cell opens that partition
    const heatmap = readJson("pipeline-status-heatmap-data");
    const partitionUrl = readJson("pipeline-status-partition-url");
    if (heatmap && window.Plotly) {
        const target = document.getElementById("pipeline-status-heatmap");
        Plotly.newPlot(target, heatmap.data, heatmap.layout, {displayModeBar: false, responsive: true});
        target.on("plotly_click", function (event) {
            window.location.href = partitionUrl.replace("PARTITION_KEY", encodeURIComponent(event.points[0].y));
        });
    }

    // Root failures by asset: clicking a bar filters the failing partitions to that asset
    const rootFailures = readJson("pipeline-status-root-failures-data");
    if (rootFailures && window.Plotly) {
        const target = document.getElementById("pipeline-status-root-failures");
        Plotly.newPlot(target, rootFailures.data, rootFailures.layout, {displayModeBar: false, responsive: true});
        target.on("plotly_click", function (event) {
            window.location.href = event.points[0].customdata;
        });
    }

    // Bring the opened partition into view, because it is below the failures table
    if (!window.location.hash && new URLSearchParams(window.location.search).has("partition")) {
        const partition = document.getElementById("partition");
        if (partition) {
            partition.scrollIntoView();
        }
    }
}());
