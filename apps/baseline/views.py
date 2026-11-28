from binary_database_files.views import serve_mixed
from django.db.models import Q
from django.http import Http404, HttpRequest, HttpResponse
from django.utils.cache import patch_cache_control

from common.fields import translation_fields

from .mixins import VIEW_UNPUBLISHED_PERMISSION
from .models import LivelihoodZoneBaseline


def serve_database_file(request: HttpRequest, name: str) -> HttpResponse:
    """
    Serve a stored file, such as a BSS or Profile Report, only if the user may see its baseline.
    Returns 404 rather than 403, so that the response does not reveal that the file exists.
    """
    query = Q(bss=name)
    for field in translation_fields("profile_report"):
        query |= Q(**{field: name})
    baselines = LivelihoodZoneBaseline.objects.filter(query)

    if not baselines.published().exists():
        if not baselines.for_user(request.user).exists() and not request.user.has_perm(VIEW_UNPUBLISHED_PERMISSION):
            raise Http404
        response = serve_mixed(request, name=name)
        patch_cache_control(response, private=True)
        return response

    return serve_mixed(request, name=name)
