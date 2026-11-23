/*
 * Pipeline status dashboard: draws the Plotly charts, confirms run launches, scrolls to the opened partition and
 * polls for newer snapshots. All state is in the url, so every interaction is a plain link or form submission.
 */
(function () {
    "use strict";

    const POLL_SECONDS = 15;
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

    // Ask for confirmation before launching a Dagster run
    document.querySelectorAll(".pipeline-status__launch-form").forEach(function (form) {
        form.addEventListener("submit", function (event) {
            if (!window.confirm(form.dataset.confirm)) {
                event.preventDefault();
            }
        });
    });

    // Bring the opened partition into view, because it is below the failures table
    if (!window.location.hash && new URLSearchParams(window.location.search).has("partition")) {
        const partition = document.getElementById("partition");
        if (partition) {
            partition.scrollIntoView();
        }
    }

    // Poll for a newer snapshot. Reload automatically if the user asked for a refresh or there was no snapshot,
    // otherwise offer a reload link so the page doesn't change while it is being read.
    const reloadLink = document.getElementById("pipeline-status-reload");
    const refreshState = document.getElementById("pipeline-status-refresh-state");
    reloadLink.addEventListener("click", function (event) {
        event.preventDefault();
        window.location.reload();
    });
    function poll() {
        fetch(root.dataset.snapshotUrl, {credentials: "same-origin", headers: {Accept: "application/json"}})
            .then(function (response) {
                return response.ok ? response.json() : null;
            })
            .then(function (state) {
                if (!state) {
                    return;
                }
                const isNewer = state.updated && state.updated !== root.dataset.updated;
                if (isNewer && root.dataset.autoReload) {
                    window.location.reload();
                    return;
                }
                reloadLink.hidden = !isNewer;
                if (refreshState && !state.refresh_requested) {
                    refreshState.textContent = "";
                }
            })
            .catch(function () {
                // Ignore network errors, and try again on the next poll
            })
            .finally(function () {
                window.setTimeout(poll, POLL_SECONDS * 1000);
            });
    }
    window.setTimeout(poll, POLL_SECONDS * 1000);
}());
