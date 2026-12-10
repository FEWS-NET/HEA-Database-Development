"""
Mixins shared by the Baseline admin and API viewsets.
"""

import operator
import re
from functools import reduce

from django.contrib.auth.models import AnonymousUser
from django.db.models import Exists, Q, QuerySet
from django.http import HttpRequest
from rest_framework.settings import api_settings

from .models import LivelihoodZone, LivelihoodZoneBaseline

VIEW_UNPUBLISHED_PERMISSION = "baseline.view_unpublished_livelihoodzonebaseline"


class LivelihoodZoneSearchMixin:
    """
    Restrict search results to matching Livelihood Zones when a search term is the start of a zone code.

    Text search matches substrings anywhere in the search fields, so a search for `CD18` also
    returns records from other zones, e.g. because a shared Season lists `a (cd18)` in its aliases.
    When any search term of at least `livelihood_zone_search_min_length` characters matches the
    start of a `LivelihoodZone.code` or `alternate_code` (case-insensitive), records that belong to a non-matching zone are excluded. For example,
    `ML02` matches both `ML02` and `ML02-TAR`, but excludes ML03 and other non-matching zones, even if they
    share a season definition.

    Works with a `ModelAdmin` (via `get_search_results`) and a DRF `GenericAPIView`
    (via `filter_queryset`). Set `livelihood_zone_search_field` to the lookup path from
    the model to its `LivelihoodZone`.
    """

    livelihood_zone_search_field = "livelihood_zone_baseline__livelihood_zone"
    # Shorter terms, e.g. `TAR` or `B`, start too many zone codes and ordinary words.
    livelihood_zone_search_min_length = 4

    def filter_by_livelihood_zone(self, queryset: QuerySet, search_term: str) -> QuerySet:
        """
        Exclude records from other zones if any search term starts a Livelihood Zone code or alternate code.

        Runs as a single query: the zone condition only applies when the zone subquery returns rows.
        """
        terms = {
            term
            for term in re.split(r"[\s,:\"']+", search_term)
            if len(term) >= self.livelihood_zone_search_min_length
        }
        if not terms:
            return queryset
        zones = LivelihoodZone.objects.filter(
            reduce(operator.or_, (Q(code__istartswith=term) | Q(alternate_code__istartswith=term) for term in terms))
        )
        return queryset.filter(~Exists(zones) | Q(**{f"{self.livelihood_zone_search_field}__in": zones}))

    def get_search_results(self, request: HttpRequest, queryset: QuerySet, search_term: str) -> tuple[QuerySet, bool]:
        """
        Apply the Livelihood Zone restriction to Django admin search results.

        Called by the admin changelist and autocomplete views.
        """
        queryset, may_have_duplicates = super().get_search_results(request, queryset, search_term)
        return self.filter_by_livelihood_zone(queryset, search_term), may_have_duplicates

    def filter_queryset(self, queryset: QuerySet) -> QuerySet:
        """
        Apply the Livelihood Zone restriction to DRF search results.

        Reads the same query parameter as `rest_framework.filters.SearchFilter`.
        """
        queryset = super().filter_queryset(queryset)
        return self.filter_by_livelihood_zone(queryset, self.request.query_params.get(api_settings.SEARCH_PARAM, ""))


class VisibleBaselineMixin:
    """
    Restrict get_queryset to rows whose baseline the current user may see.

    A user may see the published baselines, plus any unpublished ones granted
    by the `baseline.view_unpublished_livelihoodzonebaseline` permission or through a preview group. See
    `LivelihoodZoneBaselineQuerySet.for_user`.
    """

    baseline_lookup: str = "livelihood_zone_baseline"

    def filter_visible(self, user, queryset: QuerySet) -> QuerySet:
        """
        Remove rows that belong to baselines the user may not see.
        """
        if user.has_perm(VIEW_UNPUBLISHED_PERMISSION):
            return queryset
        return queryset.filter(**{f"{self.baseline_lookup}__in": LivelihoodZoneBaseline.objects.for_user(user)})

    def get_queryset(self, *args) -> QuerySet:
        """
        Return the queryset without rows that belong to baselines the user may not see.

        ModelAdmin passes the request as an argument, while DRF viewsets use `self.request`.
        """
        request = args[0] if args else self.request
        # drf-spectacular schema generation can call get_queryset without an authenticated request
        user = getattr(request, "user", None) or AnonymousUser()
        return self.filter_visible(user, super().get_queryset(*args))


class VisibleBaselineAdminMixin(VisibleBaselineMixin):
    """
    VisibleBaselineMixin for ModelAdmins and InlineModelAdmins.

    It also limits foreign key choices to the instances the user may see, when the related model's admin uses
    VisibleBaselineMixin, so that hidden baselines do not appear in drop-downs either.
    """

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        """
        Remove instances that belong to baselines the user may not see from foreign key choices.
        """
        formfield = super().formfield_for_foreignkey(db_field, request, **kwargs)
        related_model = db_field.remote_field.model
        if formfield is not None and self.admin_site.is_registered(related_model):
            related_admin = self.admin_site.get_model_admin(related_model)
            if isinstance(related_admin, VisibleBaselineMixin):
                formfield.queryset = related_admin.filter_visible(request.user, formfield.queryset)
        return formfield
