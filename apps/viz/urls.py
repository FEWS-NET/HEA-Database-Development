"""
URL routes for visualizations of the HEA data and pipelines.
"""

from urllib.parse import urlencode

from django.urls import path, reverse
from django.views.generic import RedirectView

from .views import (
    BSSViewerView,
    PipelineStatusLaunchView,
    PipelineStatusRefreshView,
    PipelineStatusSnapshotView,
    PipelineStatusView,
)

app_name = "viz"


class LegacyPipelineStatusRedirectView(RedirectView):
    """
    Redirect the urls of the earlier separate pipeline and partition pages to the combined pipeline status page.
    """

    permanent = True

    def get_redirect_url(self, *args, **kwargs) -> str:
        """
        Return the combined page url with the pipeline, and partition if there is one, as query parameters.
        """
        params = {"pipeline": kwargs["pipeline"]}
        if kwargs.get("partition_key"):
            params["partition"] = kwargs["partition_key"]
        return f"{reverse('viz:pipeline_status')}?{urlencode(params)}"


urlpatterns = [
    path("bss-viewer/", BSSViewerView.as_view(), name="bss_viewer"),
    path("pipeline-status/", PipelineStatusView.as_view(), name="pipeline_status"),
    path("pipeline-status/snapshot/", PipelineStatusSnapshotView.as_view(), name="pipeline_status_snapshot"),
    path("pipeline-status/refresh/", PipelineStatusRefreshView.as_view(), name="pipeline_status_refresh"),
    path("pipeline-status/launch/", PipelineStatusLaunchView.as_view(), name="pipeline_status_launch"),
    path("pipeline-status/<str:pipeline>/", LegacyPipelineStatusRedirectView.as_view()),
    path("pipeline-status/<str:pipeline>/<path:partition_key>/", LegacyPipelineStatusRedirectView.as_view()),
]
