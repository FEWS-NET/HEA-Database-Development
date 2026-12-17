import datetime
import hashlib
from collections import defaultdict

import django_filters
from dal import autocomplete
from django.apps import apps
from django.conf import settings
from django.core.cache import cache
from django.db import models
from django.db.models import (
    CharField,
    Expression,
    ExpressionWrapper,
    F,
    FloatField,
    IntegerField,
    Max,
    Min,
    OuterRef,
    Q,
    QuerySet,
    Subquery,
    Sum,
    TextField,
    Value,
)
from django.db.models.functions import Cast, Coalesce, ExtractYear, NullIf, Round
from django.http import HttpResponse
from django.utils import translation
from django.utils.decorators import method_decorator
from django.utils.translation import override
from django.views.decorators.cache import cache_control
from django.views.decorators.http import condition
from django_cte import CTE, with_cte
from django_filters import rest_framework as filters
from django_filters.filters import CharFilter
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework import mixins, viewsets
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response
from rest_framework.settings import api_settings
from rest_framework.views import APIView

from common.enums import AggregationScope
from common.fields import translation_fields
from common.filters import DefaultingDateFilter, MultiFieldFilter, UpperCaseFilter
from common.models import ClassifiedProduct
from common.viewsets import AggregatingViewSet, ApiOnlyPagination, BaseModelViewSet
from metadata.models import LivelihoodStrategyType, WealthGroupCategory

from .mixins import LivelihoodZoneSearchMixin, VisibleBaselineMixin
from .models import (
    BaselineLivelihoodActivity,
    BaselineSeasonalActivityOccurrence,
    BaselineWealthGroup,
    BaselineWealthGroupCharacteristicValue,
    ButterProduction,
    Community,
    CommunityCropProduction,
    CommunityLivestock,
    CommunityWealthGroup,
    CommunityWealthGroupCharacteristicValue,
    CopingStrategy,
    CropProduction,
    Event,
    ExpandabilityFactor,
    Fishing,
    FoodPurchase,
    Hazard,
    Hunting,
    KeyParameter,
    LivelihoodActivity,
    LivelihoodProductCategory,
    LivelihoodStrategy,
    LivelihoodZone,
    LivelihoodZoneBaseline,
    LivestockSale,
    MarketPrice,
    MeatProduction,
    MilkProduction,
    OtherCashIncome,
    OtherLivestockProduction,
    OtherPurchase,
    PaymentInKind,
    ReliefGiftOther,
    ResponseLivelihoodActivity,
    SeasonalActivity,
    SeasonalActivityOccurrence,
    SeasonalProductionPerformance,
    SourceOrganization,
    WealthGroup,
    WealthGroupCharacteristicValue,
    WealthGroupQuerySet,
    WildFoodGathering,
)
from .serializers import (
    BaselineLivelihoodActivitySerializer,
    BaselineSeasonalActivityOccurrenceSerializer,
    BaselineWealthGroupCharacteristicValueSerializer,
    BaselineWealthGroupSerializer,
    ButterProductionSerializer,
    CommunityCropProductionSerializer,
    CommunityLivestockSerializer,
    CommunitySerializer,
    CommunityWealthGroupCharacteristicValueSerializer,
    CommunityWealthGroupSerializer,
    CopingStrategySerializer,
    CropProductionSerializer,
    EventSerializer,
    ExpandabilityFactorSerializer,
    FishingSerializer,
    FoodPurchaseSerializer,
    HazardSerializer,
    HuntingSerializer,
    KeyParameterSerializer,
    LivelihoodActivitySerializer,
    LivelihoodActivitySummarySerializer,
    LivelihoodProductCategorySerializer,
    LivelihoodStrategySerializer,
    LivelihoodZoneBaselineGeoSerializer,
    LivelihoodZoneBaselineSerializer,
    LivelihoodZoneSerializer,
    LivestockSaleSerializer,
    MarketPriceSerializer,
    MeatProductionSerializer,
    MilkProductionSerializer,
    OtherCashIncomeSerializer,
    OtherLivestockProductionSerializer,
    OtherPurchaseSerializer,
    PaymentInKindSerializer,
    ReliefGiftOtherSerializer,
    ResponseLivelihoodActivitySerializer,
    SeasonalActivityOccurrenceSerializer,
    SeasonalActivitySerializer,
    SeasonalProductionPerformanceSerializer,
    SourceOrganizationSerializer,
    ThresholdComponentSerializer,
    WealthGroupCharacteristicValueSerializer,
    WealthGroupSerializer,
    WildFoodGatheringSerializer,
)


def get_baseline_last_modified(request, *args, **kwargs) -> datetime.datetime | None:
    """
    Return when the list of baselines that the user may see last changed, for use with Django's condition decorator.

    That is the most recent modification of those baselines, or of their Livelihood Zones and Source Organizations,
    whose names are in the response. Or the start of the most recent publication date, if that is later, because a
    baseline becomes visible on its publication date without being modified.

    The result is stored on the request, because condition() and get_baseline_etag() both need it.
    """
    if hasattr(request, "baseline_last_modified"):
        return request.baseline_last_modified
    today = datetime.datetime.now(datetime.timezone.utc).date()
    # shortcut: Country has no modified field, so a renamed country only appears when the date in the ETag changes at
    # midnight UTC. Add a modified field to Country if that matters.
    dates = LivelihoodZoneBaseline.objects.for_user(request.user).aggregate(
        Max("modified"),
        Max("livelihood_zone__modified"),
        Max("source_organization__modified"),
        last_published=Max("publication_date", filter=Q(publication_date__lte=today)),
    )
    if dates["last_published"]:
        dates["last_published"] = datetime.datetime.combine(
            dates["last_published"], datetime.time.min, tzinfo=datetime.timezone.utc
        )
    request.baseline_last_modified = max((date for date in dates.values() if date), default=None)
    return request.baseline_last_modified


def get_baseline_etag(request, *args, **kwargs) -> str:
    """
    Return a weak ETag for the list of baselines that the user may see, in the requested language and format.

    The ETag is calculated from everything the response depends on: when the baselines last changed, which baselines
    the user may see, the date, the release, and the language, format and query parameters of the request. The visible
    baseline ids are included because a baseline can be published, deleted or shared with a preview group without
    changing when the baselines were last modified.

    LivelihoodZoneBaselineViewSet.list() only serves a response from the server cache if it was stored with the
    current ETag, so the ETag must change whenever the response does.

    The result is stored on the request, because condition() and list() both need it.

    Uses weak ETag (W/ prefix) because we're comparing semantic equivalence of the data,
    not byte-for-byte equality. See https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/ETag
    """
    if hasattr(request, "baseline_etag"):
        return request.baseline_etag
    visible_ids = LivelihoodZoneBaseline.objects.for_user(request.user).order_by("pk").values_list("pk", flat=True)
    version = "~".join(
        [
            str(get_baseline_last_modified(request)),
            ",".join(str(pk) for pk in visible_ids),
            # Relative dates in the query, such as as_of_date=today, select different baselines each day
            datetime.datetime.now(datetime.timezone.utc).date().isoformat(),
            # A release can change the response without changing the data
            settings.APP_VERSION,
            translation.get_language(),
            request.accepted_renderer.format,
            request.GET.urlencode(),
            # The browsable API page shows the user's name
            str(request.user.pk) if request.accepted_renderer.format == "api" else "",
        ]
    )
    request.baseline_etag = f'W/"{hashlib.md5(version.encode()).hexdigest()}"'
    return request.baseline_etag


class SourceOrganizationFilterSet(filters.FilterSet):
    class Meta:
        model = SourceOrganization
        fields = [
            "name",
            "full_name",
            "description",
        ]


class SourceOrganizationViewSet(BaseModelViewSet):
    """
    API endpoint that allows source organizations to be viewed or edited.
    """

    queryset = SourceOrganization.objects.all()
    serializer_class = SourceOrganizationSerializer
    filterset_class = SourceOrganizationFilterSet
    search_fields = [
        "description",
        "full_name",
        "name",
    ]


class LivelihoodZoneFilterSet(filters.FilterSet):
    class Meta:
        model = LivelihoodZone
        fields = (
            "code",
            *translation_fields("description"),
            *translation_fields("name"),
        )

    country = MultiFieldFilter(
        [
            "country__iso3166a2",
            "country__iso_en_ro_name",
            "country__iso_en_name",
            "country__iso_en_ro_proper",
            "country__iso_en_proper",
            "country__iso_fr_name",
            "country__iso_fr_proper",
            "country__iso_es_name",
        ],
        lookup_expr="iexact",
        label="Country",
    )


class LivelihoodZoneViewSet(BaseModelViewSet):
    """
    API endpoint that allows livelihood zones to be viewed or edited.
    """

    queryset = LivelihoodZone.objects.select_related(
        "country",
    )
    serializer_class = LivelihoodZoneSerializer
    filterset_class = LivelihoodZoneFilterSet
    search_fields = (
        "code",
        "alternate_code",
        *translation_fields("description"),
        *translation_fields("name"),
    )
    ordering_fields = ["code", "alternate_code"]


class LivelihoodZoneBaselineFilterSet(filters.FilterSet):
    class Meta:
        model = LivelihoodZoneBaseline
        fields = (
            "livelihood_zone",
            "primary_livelihood_system",
            "source_organization",
            "reference_year_start_date",
            "reference_year_end_date",
            "valid_from_date",
            "valid_to_date",
            "population_source",
            "currency",
            *translation_fields("description"),
            *translation_fields("name"),
        )

    country = MultiFieldFilter(
        [
            "livelihood_zone__country__iso3166a2",
            "livelihood_zone__country__iso_en_ro_name",
            "livelihood_zone__country__iso_en_name",
            "livelihood_zone__country__iso_en_ro_proper",
            "livelihood_zone__country__iso_en_proper",
            "livelihood_zone__country__iso_fr_name",
            "livelihood_zone__country__iso_fr_proper",
            "livelihood_zone__country__iso_es_name",
        ],
        lookup_expr="iexact",
        label="Country",
    )
    population_estimate = filters.RangeFilter(label="Population estimate range")
    product = CharFilter(method="filter_by_product", label="Filter by Product")
    wealth_characteristic = CharFilter(
        method="filter_by_wealth_characteristic", label="Filter by Wealth Characteristic"
    )
    strategy_type = CharFilter(method="filter_by_strategy_type", label="Filter by Strategy Type")
    as_of_date = DefaultingDateFilter(
        label="As of Date",
        help_text="Filter baselines valid as of this date (YYYY-MM-DD format or special values like 'today').",
    )

    def filter_by_product(self, queryset, name, value):
        """
        Filter the baseline by matching products
        """
        field_lookups = [
            *[(field, "icontains") for field in translation_fields("product__common_name")],
            ("product__cpc", "istartswith"),
            *[(field, "icontains") for field in translation_fields("product__description")],
            ("product__aliases", "icontains"),
        ]

        q_object = Q()
        for field, lookup in field_lookups:
            q_object |= Q(**{f"{field}__{lookup}": value})

        matching_baselines = LivelihoodStrategy.objects.filter(q_object).values("livelihood_zone_baseline")

        return queryset.filter(id__in=Subquery(matching_baselines))

    def filter_by_wealth_characteristic(self, queryset, name, value):
        """
        Filter the baseline by matching wealth_characteristic
        """
        field_lookups = [
            *[(field, "icontains") for field in translation_fields("wealth_characteristic__name")],
            ("wealth_characteristic__code", "iexact"),
            *[(field, "icontains") for field in translation_fields("wealth_characteristic__description")],
            ("wealth_characteristic__aliases", "icontains"),
        ]

        q_object = Q()
        for field, lookup in field_lookups:
            q_object |= Q(**{f"{field}__{lookup}": value})

        matching_baselines = WealthGroupCharacteristicValue.objects.filter(q_object).values(
            "wealth_group__livelihood_zone_baseline"
        )

        return queryset.filter(id__in=Subquery(matching_baselines))

    def filter_by_strategy_type(self, queryset, name, value):
        """
        Filter the baseline by matching livelihood strategy type
        """
        matching_baselines = LivelihoodStrategy.objects.filter(strategy_type=value).values("livelihood_zone_baseline")
        return queryset.filter(id__in=matching_baselines)


class LivelihoodZoneBaselineViewSet(VisibleBaselineMixin, BaseModelViewSet):
    """
    API endpoint that allows livelihood zone baselines to be viewed or edited.
    """

    baseline_lookup = "pk"

    queryset = (
        LivelihoodZoneBaseline.objects.with_bss_file_metadata()
        .with_baseline_average_household_size()
        .with_poor_average_household_size()
        .select_related(
            "livelihood_zone__country",
            "source_organization",
        )
    )
    serializer_class = LivelihoodZoneBaselineSerializer
    filterset_class = LivelihoodZoneBaselineFilterSet
    search_fields = (
        *translation_fields("description"),
        *translation_fields("name"),
        "population_source",
    )
    ordering_fields = ["livelihood_zone__code", "reference_year_end_date"]
    ordering = ["livelihood_zone__code", "reference_year_end_date"]

    def get_serializer_class(self):
        # accepted_renderer is only set once DRF content negotiation has run against a real request. During schema
        # generation, drf-spectacular introspects this method against a synthetic request that has no renderer yet.
        accepted_renderer = getattr(self.request, "accepted_renderer", None)
        if accepted_renderer and accepted_renderer.format == "geojson":
            return LivelihoodZoneBaselineGeoSerializer  # Use GeoFeatureModelSerializer for GeoJSON
        return LivelihoodZoneBaselineSerializer

    def get_queryset(self):
        """
        Avoid loading the large geography columns that the response does not use.

        GeoJSON serves the simplified geography, falling back to the full geography in the same query for a baseline
        that has not been simplified yet. The other formats do not include a geography at all.
        """
        queryset = super().get_queryset().defer("geography", "simplified_geography")
        if self.get_serializer_class() is LivelihoodZoneBaselineGeoSerializer:
            queryset = queryset.annotate(display_geography=Coalesce("simplified_geography", "geography"))
        return queryset

    # cache_control() is above condition(), as the Django documentation recommends, so that a 304 response has the
    # same Cache-Control header as a 200 response, as RFC 9110 requires. See
    # https://docs.djangoproject.com/en/5.2/topics/conditional-view-processing/
    # Every response is private, so that a shared cache, such as a proxy, never gives one user's list to another, and
    # no-cache, so that browsers check the ETag before they use their copy.
    @method_decorator(cache_control(no_cache=True, private=True))
    @method_decorator(condition(etag_func=get_baseline_etag, last_modified_func=get_baseline_last_modified))
    def list(self, request, *args, **kwargs):
        """
        List the Livelihood Zone Baselines.

        Responses have an ETag header, so a client can send it back in an If-None-Match header, and get a
        304 Not Modified response if the list hasn't changed.
        """
        # The server cache holds the latest response for each URL, language and format, with its ETag. A response is
        # only served from the cache if its ETag is still current, which also stops a user who can see unpublished
        # baselines getting the public list, because their ETag includes the ids of the baselines they can see.
        representation = (
            f"{request.build_absolute_uri()}~{translation.get_language()}~{request.accepted_renderer.format}"
        )
        key = f"livelihoodzonebaseline-list-{hashlib.md5(representation.encode()).hexdigest()}"
        etag = get_baseline_etag(request)
        cached = cache.get(key)
        if cached and cached[0] == etag:
            return cached[1]
        response = super().list(request, *args, **kwargs)
        # Only cache responses that are the same for every user: not the browsable API, which shows the user's name, or
        # the list for a user who can see unpublished baselines. This is checked after the list is built, in case the
        # user was given access to an unpublished baseline while it was being built.
        if request.accepted_renderer.format != "api" and not LivelihoodZoneBaseline.objects.has_unpublished_for_user(
            request.user
        ):
            # DRF renders the response after list() returns, so cache it once it has been rendered. Cache a plain
            # HttpResponse, because a DRF Response also keeps the serialized data, which is larger than the content.
            response.add_post_render_callback(
                lambda rendered: cache.set(
                    key,
                    (etag, HttpResponse(rendered.content, status=rendered.status_code, headers=rendered.headers)),
                    60 * 60 * 24,
                )
            )
        return response


class LivelihoodProductCategoryFilterSet(filters.FilterSet):

    baseline_livelihood_activity = django_filters.ModelChoiceFilter(
        queryset=BaselineLivelihoodActivity.objects.select_related(
            "livelihood_strategy__livelihood_zone_baseline__livelihood_zone",
            "livelihood_strategy__product",
            "wealth_group__wealth_group_category",
            "wealth_group__community",
        ),
        label="Baseline Livelihood Activity",
    )
    livelihood_strategy = django_filters.ModelChoiceFilter(
        field_name="baseline_livelihood_activity__livelihood_strategy",
        queryset=LivelihoodStrategy.objects.select_related(
            "livelihood_zone_baseline__livelihood_zone",
            "season",
            "product",
        ),
        widget=autocomplete.ModelSelect2(url="livelihoodstrategy-autocomplete"),
        label="Livelihood Strategy",
    )
    livelihood_zone_baseline = django_filters.ModelChoiceFilter(
        field_name="baseline_livelihood_activity__livelihood_zone_baseline",
        queryset=LivelihoodZoneBaseline.objects.select_related("livelihood_zone"),
        widget=autocomplete.ModelSelect2(url="livelihoodzonebaseline-autocomplete"),
        label="Livelihood Zone Baseline",
    )
    livelihood_zone = django_filters.ModelChoiceFilter(
        field_name="baseline_livelihood_activity__livelihood_zone_baseline__livelihood_zone",
        queryset=LivelihoodZone.objects.select_related("country"),
        widget=autocomplete.ModelSelect2(url="livelihoodzone-autocomplete"),
        label="Livelihood Zone",
    )
    wealth_group = django_filters.ModelChoiceFilter(
        field_name="baseline_livelihood_activity__wealth_group",
        queryset=WealthGroup.objects.select_related(
            "community__livelihood_zone_baseline__livelihood_zone",
            "livelihood_zone_baseline__livelihood_zone",
            "wealth_group_category",
        ),
        widget=autocomplete.ModelSelect2(url="wealthgroup-autocomplete"),
        label="Wealth Group",
    )
    wealth_group_category = django_filters.ModelChoiceFilter(
        field_name="baseline_livelihood_activity__wealth_group__wealth_group_category",
        queryset=WealthGroupCategory.objects.all(),
        label="Wealth Group Category",
    )
    product = MultiFieldFilter(
        [
            *[
                (field, "icontains")
                for field in translation_fields(
                    "baseline_livelihood_activity__livelihood_strategy__product__common_name"
                )
            ],
            ("baseline_livelihood_activity__livelihood_strategy__product__cpc", "istartswith"),
            *[
                (field, "icontains")
                for field in translation_fields(
                    "baseline_livelihood_activity__livelihood_strategy__product__description"
                )
            ],
            ("baseline_livelihood_activity__livelihood_strategy__product__aliases", "icontains"),
        ],
        label="Product",
    )

    class Meta:
        model = LivelihoodProductCategory
        fields = [
            "baseline_livelihood_activity",
            "basket",
        ]


class LivelihoodProductCategoryViewSet(VisibleBaselineMixin, BaseModelViewSet):
    """
    API endpoint that allows livelihood product categories to be viewed or edited.

    Each Livelihood Product Category includes the amounts from the Baseline Livelihood Activity,
    the amounts allocated to the Basket, and the contribution to the Threshold for the Basket as a
    percentage of the kcals required by the household.

    Use the `thresholdcomponent` endpoint to get the components of the Thresholds for each Wealth Group,
    including the Livelihood Product Categories that are inherited from the Poor Wealth Group.
    """

    baseline_lookup = "baseline_livelihood_activity__livelihood_zone_baseline"

    queryset = LivelihoodProductCategory.objects.select_related(
        "baseline_livelihood_activity__livelihood_zone_baseline__livelihood_zone__country",
        "baseline_livelihood_activity__livelihood_zone_baseline__source_organization",
        "baseline_livelihood_activity__livelihood_strategy__product",
        "baseline_livelihood_activity__livelihood_strategy__season",
        "baseline_livelihood_activity__wealth_group__wealth_group_category",
    ).with_basket_contribution()
    serializer_class = LivelihoodProductCategorySerializer
    filterset_class = LivelihoodProductCategoryFilterSet
    ordering_fields = ["baseline_livelihood_activity"]
    ordering = ["baseline_livelihood_activity", "basket"]

    def _refresh_instance(self, serializer):
        """
        Reload the saved instance from the queryset so that the response includes the recalculated annotations.

        The annotations are calculated by the database when the queryset is evaluated, so they aren't updated by
        saving the instance, and a newly created instance doesn't have them at all.
        """
        serializer.instance = self.get_queryset().get(pk=serializer.instance.pk)

    def perform_create(self, serializer):
        """
        Create the Livelihood Product Category and reload it with the annotations.
        """
        super().perform_create(serializer)
        self._refresh_instance(serializer)

    def perform_update(self, serializer):
        """
        Update the Livelihood Product Category and reload it with the recalculated annotations.
        """
        super().perform_update(serializer)
        self._refresh_instance(serializer)


class ThresholdComponentFilterSet(filters.FilterSet):
    """
    FilterSet for the components of the Survival and Livelihoods Protection Thresholds for each Wealth Group.

    The `wealth_group` and `wealth_group_category` filters select the Wealth Group for the Threshold, which is
    different from the Wealth Group that the Livelihood Product Category is defined for when the Livelihood
    Product Category is inherited from the Poor Wealth Group.
    """

    livelihood_zone_baseline = django_filters.ModelChoiceFilter(
        field_name="baseline_livelihood_activity__livelihood_zone_baseline",
        queryset=LivelihoodZoneBaseline.objects.select_related("livelihood_zone"),
        widget=autocomplete.ModelSelect2(url="livelihoodzonebaseline-autocomplete"),
        label="Livelihood Zone Baseline",
    )
    livelihood_zone = django_filters.ModelChoiceFilter(
        field_name="baseline_livelihood_activity__livelihood_zone_baseline__livelihood_zone",
        queryset=LivelihoodZone.objects.select_related("country"),
        widget=autocomplete.ModelSelect2(url="livelihoodzone-autocomplete"),
        label="Livelihood Zone",
    )
    wealth_group = django_filters.ModelChoiceFilter(
        method="filter_wealth_group",
        queryset=BaselineWealthGroup.objects.select_related(
            "livelihood_zone_baseline__livelihood_zone",
            "wealth_group_category",
        ),
        widget=autocomplete.ModelSelect2(url="wealthgroup-autocomplete"),
        label="Wealth Group",
    )
    wealth_group_category = django_filters.ModelChoiceFilter(
        method="filter_wealth_group_category",
        queryset=WealthGroupCategory.objects.all(),
        label="Wealth Group Category",
    )
    basket = filters.MultipleChoiceFilter(
        choices=LivelihoodProductCategory.ProductBasket.choices,
        label="Basket",
    )
    is_inherited = filters.BooleanFilter(label="Inherited from the Poor Wealth Group")
    livelihood_strategy = django_filters.ModelChoiceFilter(
        field_name="baseline_livelihood_activity__livelihood_strategy",
        queryset=LivelihoodStrategy.objects.select_related(
            "livelihood_zone_baseline__livelihood_zone",
            "season",
            "product",
        ),
        widget=autocomplete.ModelSelect2(url="livelihoodstrategy-autocomplete"),
        label="Livelihood Strategy",
    )

    def filter_wealth_group(self, queryset, name, value):
        """
        Return the components of the Thresholds for the specified Wealth Group.
        """
        if value:
            return queryset.filter(threshold_wealth_group=value.pk)
        return queryset

    def filter_wealth_group_category(self, queryset, name, value):
        """
        Return the components of the Thresholds for the Wealth Groups with the specified Wealth Group Category.
        """
        if value:
            return queryset.filter(threshold_wealth_group_category=value.pk)
        return queryset

    class Meta:
        model = LivelihoodProductCategory
        fields = [
            "livelihood_zone_baseline",
            "livelihood_zone",
            "wealth_group",
            "wealth_group_category",
            "basket",
            "is_inherited",
            "livelihood_strategy",
        ]


class ThresholdComponentViewSet(VisibleBaselineMixin, mixins.ListModelMixin, viewsets.GenericViewSet):
    """
    API endpoint that returns the components of the Survival and Livelihoods Protection Thresholds.

    Each component is a Livelihood Product Category and the Baseline Wealth Group whose Thresholds it contributes
    to. Livelihood Product Categories for Baskets 1, 2 and 3 are defined for the Poor Wealth Group and apply to every
    Wealth Group. Livelihood Product Categories for Basket 4 can be defined for each Wealth Group, and a Wealth Group
    inherits the Livelihood Product Category from the Poor Wealth Group if it doesn't have its own. Therefore, the
    same `livelihood_product_category` can appear in the components for more than one Wealth Group.

    The `wealth_group` fields describe the Wealth Group for the Threshold, and the `source_wealth_group` fields
    describe the Wealth Group that the Livelihood Product Category is defined for.

    For example, `?livelihood_zone_baseline=123` returns the components for all the Wealth Groups in a Baseline.
    The `basket_percentage_kcals` for each `wealth_group` sum to its
    `livelihoods_protection_threshold_as_percentage_kcals`, and adding `&basket=1&basket=2&basket=3` returns the
    components that sum to its `survival_threshold_as_percentage_kcals`.
    """

    baseline_lookup = "baseline_livelihood_activity__livelihood_zone_baseline"

    queryset = (
        LivelihoodProductCategory.objects.select_related(
            "baseline_livelihood_activity__livelihood_zone_baseline__livelihood_zone__country",
            "baseline_livelihood_activity__livelihood_zone_baseline__source_organization",
            "baseline_livelihood_activity__livelihood_strategy__product",
            "baseline_livelihood_activity__livelihood_strategy__season",
            "baseline_livelihood_activity__wealth_group__wealth_group_category",
        )
        .for_threshold_wealth_groups()
        .with_basket_contribution()
    )
    serializer_class = ThresholdComponentSerializer
    filterset_class = ThresholdComponentFilterSet
    pagination_class = ApiOnlyPagination
    ordering_fields = ["basket", "basket_percentage_kcals"]
    ordering = ["threshold_wealth_group", "basket", "baseline_livelihood_activity"]


class CommunityFilterSet(filters.FilterSet):
    livelihood_zone_baseline = django_filters.ModelChoiceFilter(
        queryset=LivelihoodZoneBaseline.objects.select_related("livelihood_zone"),
        widget=autocomplete.ModelSelect2(url="livelihoodzonebaseline-autocomplete"),
        label="Livelihood Zone Baseline",
    )

    class Meta:
        model = Community
        fields = [
            "code",
            "name",
            "full_name",
        ]

    country = MultiFieldFilter(
        [
            "livelihood_zone_baseline__livelihood_zone__country__iso3166a2",
            "livelihood_zone_baseline__livelihood_zone__country__iso_en_ro_name",
            "livelihood_zone_baseline__livelihood_zone__country__iso_en_name",
            "livelihood_zone_baseline__livelihood_zone__country__iso_en_ro_proper",
            "livelihood_zone_baseline__livelihood_zone__country__iso_en_proper",
            "livelihood_zone_baseline__livelihood_zone__country__iso_fr_name",
            "livelihood_zone_baseline__livelihood_zone__country__iso_fr_proper",
            "livelihood_zone_baseline__livelihood_zone__country__iso_es_name",
        ],
        lookup_expr="iexact",
        label="Country",
    )


class CommunityViewSet(VisibleBaselineMixin, BaseModelViewSet):
    """
    API endpoint that allows communities to be viewed or edited.
    """

    queryset = Community.objects.select_related(
        "livelihood_zone_baseline__livelihood_zone__country",
        "livelihood_zone_baseline__source_organization",
    )
    serializer_class = CommunitySerializer
    filterset_class = CommunityFilterSet
    permission_classes = [IsAuthenticated]
    search_fields = [
        "code",
        "name",
    ]
    ordering_fields = ["code", "name", "full_name"]


class WealthGroupFilterSet(filters.FilterSet):
    livelihood_zone_baseline = django_filters.ModelChoiceFilter(
        queryset=LivelihoodZoneBaseline.objects.select_related("livelihood_zone"),
        widget=autocomplete.ModelSelect2(url="livelihoodzonebaseline-autocomplete"),
        label="Livelihood Zone Baseline",
    )
    livelihood_zone = django_filters.ModelChoiceFilter(
        field_name="livelihood_zone_baseline__livelihood_zone",
        queryset=LivelihoodZone.objects.select_related("country"),
        widget=autocomplete.ModelSelect2(url="livelihoodzone-autocomplete"),
        label="Livelihood Zone",
    )
    community = django_filters.ModelChoiceFilter(
        queryset=Community.objects.select_related("livelihood_zone_baseline__livelihood_zone"),
        widget=autocomplete.ModelSelect2(url="community-autocomplete"),
        label="Community",
    )

    class Meta:
        model = WealthGroup
        fields = [
            "wealth_group_category",
        ]

    country = MultiFieldFilter(
        [
            "livelihood_zone_baseline__livelihood_zone__country__iso3166a2",
            "livelihood_zone_baseline__livelihood_zone__country__iso_en_ro_name",
            "livelihood_zone_baseline__livelihood_zone__country__iso_en_name",
            "livelihood_zone_baseline__livelihood_zone__country__iso_en_ro_proper",
            "livelihood_zone_baseline__livelihood_zone__country__iso_en_proper",
            "livelihood_zone_baseline__livelihood_zone__country__iso_fr_name",
            "livelihood_zone_baseline__livelihood_zone__country__iso_fr_proper",
            "livelihood_zone_baseline__livelihood_zone__country__iso_es_name",
        ],
        lookup_expr="iexact",
        label="Country",
    )


class WealthGroupViewSet(VisibleBaselineMixin, BaseModelViewSet):
    """
    API endpoint that allows wealth groups to be viewed or edited.
    """

    permission_classes = [IsAuthenticated]
    queryset = WealthGroup.objects.select_related(
        # Normally it would be better to join to livelihood_zone_baseline via community,
        # but baseline wealth groups don't have a community join.
        "community",
        "livelihood_zone_baseline__livelihood_zone__country",
        "livelihood_zone_baseline__source_organization",
    )
    serializer_class = WealthGroupSerializer
    filterset_class = WealthGroupFilterSet
    ordering = [
        "livelihood_zone_baseline",
        "wealth_group_category__ordering",
        "community",
    ]
    ordering_fields = ordering


class BaselineWealthGroupFilterSet(filters.FilterSet):
    livelihood_zone_baseline = django_filters.ModelChoiceFilter(
        queryset=LivelihoodZoneBaseline.objects.select_related("livelihood_zone"),
        widget=autocomplete.ModelSelect2(url="livelihoodzonebaseline-autocomplete"),
        label="Livelihood Zone Baseline",
    )

    class Meta:
        model = BaselineWealthGroup
        fields = [
            "wealth_group_category",
        ]

    country = MultiFieldFilter(
        [
            "livelihood_zone_baseline__livelihood_zone__country__iso3166a2",
            "livelihood_zone_baseline__livelihood_zone__country__iso_en_ro_name",
            "livelihood_zone_baseline__livelihood_zone__country__iso_en_name",
            "livelihood_zone_baseline__livelihood_zone__country__iso_en_ro_proper",
            "livelihood_zone_baseline__livelihood_zone__country__iso_en_proper",
            "livelihood_zone_baseline__livelihood_zone__country__iso_fr_name",
            "livelihood_zone_baseline__livelihood_zone__country__iso_fr_proper",
            "livelihood_zone_baseline__livelihood_zone__country__iso_es_name",
        ],
        lookup_expr="iexact",
        label="Country",
    )


class BaselineWealthGroupViewSet(VisibleBaselineMixin, BaseModelViewSet):
    """
    API endpoint that allows baseline wealth groups to be viewed or edited.
    """

    queryset = BaselineWealthGroup.objects.select_related(
        "livelihood_zone_baseline__livelihood_zone__country",
        "livelihood_zone_baseline__source_organization",
        "wealth_group_category",
    ).defer(
        "livelihood_zone_baseline__geography",
    )
    serializer_class = BaselineWealthGroupSerializer
    filterset_class = BaselineWealthGroupFilterSet
    ordering = [
        "livelihood_zone_baseline",
        "wealth_group_category__ordering",
    ]
    ordering_fields = ordering

    def get_queryset(self):
        """
        Annotate the queryset with `percentage_of_population` and `population_estimate`.
        """
        return WealthGroupQuerySet.with_percentage_of_population(super().get_queryset()).annotate(
            population_estimate=ExpressionWrapper(
                Round(F("livelihood_zone_baseline__population_estimate") * F("percentage_of_population")),
                output_field=IntegerField(),
            )
        )


class CommunityWealthGroupFilterSet(filters.FilterSet):
    livelihood_zone_baseline = django_filters.ModelChoiceFilter(
        queryset=LivelihoodZoneBaseline.objects.select_related("livelihood_zone"),
        widget=autocomplete.ModelSelect2(url="livelihoodzonebaseline-autocomplete"),
        label="Livelihood Zone Baseline",
    )
    community = django_filters.ModelChoiceFilter(
        queryset=Community.objects.select_related("livelihood_zone_baseline__livelihood_zone"),
        widget=autocomplete.ModelSelect2(url="community-autocomplete"),
        label="Community",
    )

    class Meta:
        model = CommunityWealthGroup
        fields = [
            "wealth_group_category",
        ]

    country = MultiFieldFilter(
        [
            "community__livelihood_zone_baseline__livelihood_zone__country__iso3166a2",
            "community__livelihood_zone_baseline__livelihood_zone__country__iso_en_ro_name",
            "community__livelihood_zone_baseline__livelihood_zone__country__iso_en_name",
            "community__livelihood_zone_baseline__livelihood_zone__country__iso_en_ro_proper",
            "community__livelihood_zone_baseline__livelihood_zone__country__iso_en_proper",
            "community__livelihood_zone_baseline__livelihood_zone__country__iso_fr_name",
            "community__livelihood_zone_baseline__livelihood_zone__country__iso_fr_proper",
            "community__livelihood_zone_baseline__livelihood_zone__country__iso_es_name",
        ],
        lookup_expr="iexact",
        label="Country",
    )


class CommunityWealthGroupViewSet(VisibleBaselineMixin, BaseModelViewSet):
    """
    API endpoint that allows community wealth groups to be viewed or edited.
    """

    permission_classes = [IsAuthenticated]
    queryset = CommunityWealthGroup.objects.select_related(
        "community__livelihood_zone_baseline__livelihood_zone__country",
        "community__livelihood_zone_baseline__source_organization",
    )
    serializer_class = CommunityWealthGroupSerializer
    filterset_class = CommunityWealthGroupFilterSet
    ordering = [
        "livelihood_zone_baseline",
        "wealth_group_category__ordering",
        "community",
    ]
    ordering_fields = ordering


class WealthGroupCharacteristicValueFilterSet(filters.FilterSet):
    wealth_group = django_filters.ModelChoiceFilter(
        queryset=WealthGroup.objects.select_related(
            "community__livelihood_zone_baseline__livelihood_zone",
            "livelihood_zone_baseline__livelihood_zone",
            "wealth_group_category",
        ),
        widget=autocomplete.ModelSelect2(url="wealthgroup-autocomplete"),
        label="Wealth Group",
    )

    class Meta:
        model = WealthGroupCharacteristicValue
        fields = [
            "wealth_characteristic",
        ]

    livelihood_zone_baseline = filters.ModelMultipleChoiceFilter(
        field_name="wealth_group__community__livelihood_zone_baseline",
        queryset=LivelihoodZoneBaseline.objects.all(),
        label="Livelihood zone baseline",
    )
    wealth_group_category = filters.ModelMultipleChoiceFilter(
        field_name="wealth_group__community__wealth_group_category",
        queryset=WealthGroupCategory.objects.all(),
        label="Wealth group category",
    )
    country = MultiFieldFilter(
        [
            "wealth_group__community__livelihood_zone_baseline__livelihood_zone__country__iso3166a2",
            "wealth_group__community__livelihood_zone_baseline__livelihood_zone__country__iso_en_ro_name",
            "wealth_group__community__livelihood_zone_baseline__livelihood_zone__country__iso_en_name",
            "wealth_group__community__livelihood_zone_baseline__livelihood_zone__country__iso_en_ro_proper",
            "wealth_group__community__livelihood_zone_baseline__livelihood_zone__country__iso_en_proper",
            "wealth_group__community__livelihood_zone_baseline__livelihood_zone__country__iso_fr_name",
            "wealth_group__community__livelihood_zone_baseline__livelihood_zone__country__iso_fr_proper",
            "wealth_group__community__livelihood_zone_baseline__livelihood_zone__country__iso_es_name",
        ],
        lookup_expr="iexact",
        label="Country",
    )
    product = MultiFieldFilter(
        [
            *[(field, "icontains") for field in translation_fields("product__common_name")],
            ("product__cpc", "istartswith"),
            *[(field, "icontains") for field in translation_fields("product__description")],
            ("product__aliases", "icontains"),
        ],
        label="Product",
    )


class WealthGroupCharacteristicValueViewSet(VisibleBaselineMixin, BaseModelViewSet):
    """
    API endpoint that allows wealth characteristic values to be viewed or edited.
    """

    baseline_lookup = "wealth_group__livelihood_zone_baseline"

    permission_classes = [IsAuthenticated]
    queryset = WealthGroupCharacteristicValue.objects.select_related(
        # Rule of thumb: When there is a choice of routes, eg, here we could use
        # "wealth_group__community__livelihood_zone_baseline" or
        # "wealth_group__livelihood_zone_baseline" (ie, not going via community),
        # favour the option with the lowest cardinality.
        # Here for example, if I use wealth_group__livelihood_zone_baseline, the
        # Django ORM will have to populate a LivelihoodZoneBaseline instance for
        # every WealthGroup instance. By going via the community join, the Django
        # ORM only has to populate a LivelihoodZoneBaseline per Community, which
        # will be 4 or 5 times fewer instances. We also remove the need for a third
        # select_related parameter "wealth_group__community". Performance is not
        # critical, but we need a rule of thumb so everything matches up.
        "wealth_characteristic__characteristic_group",
        "wealth_group__community__livelihood_zone_baseline__livelihood_zone__country",
        "wealth_group__community__livelihood_zone_baseline__source_organization",
        "wealth_group__wealth_group_category",
        "product",
        "unit_of_measure",
    )
    serializer_class = WealthGroupCharacteristicValueSerializer
    filterset_class = WealthGroupCharacteristicValueFilterSet
    ordering = [
        "wealth_group__community__livelihood_zone_baseline__livelihood_zone__code",
        "wealth_group__community__livelihood_zone_baseline__reference_year_end_date",
        "wealth_group__wealth_group_category__ordering",
        "wealth_group__community__name",
        "wealth_characteristic__characteristic_group__ordering",
        "wealth_characteristic__ordering",
        "product",
        "wealth_characteristic__code",
    ]
    ordering_fields = ordering


class BaselineWealthGroupCharacteristicValueFilterSet(filters.FilterSet):
    wealth_group = django_filters.ModelChoiceFilter(
        queryset=WealthGroup.objects.filter(community__isnull=True).select_related(
            "community__livelihood_zone_baseline__livelihood_zone",
            "livelihood_zone_baseline__livelihood_zone",
            "wealth_group_category",
        ),
        widget=autocomplete.ModelSelect2(url="wealthgroup-autocomplete"),
        label="Wealth Group",
    )

    class Meta:
        model = BaselineWealthGroupCharacteristicValue
        fields = [
            "wealth_characteristic",
        ]

    livelihood_zone_baseline = filters.ModelMultipleChoiceFilter(
        field_name="wealth_group__livelihood_zone_baseline",
        queryset=LivelihoodZoneBaseline.objects.all(),
        label="Livelihood zone baseline",
    )
    wealth_group_category = filters.ModelMultipleChoiceFilter(
        field_name="wealth_group__wealth_group_category",
        queryset=WealthGroupCategory.objects.all(),
        label="Wealth group category",
    )
    country = MultiFieldFilter(
        [
            "wealth_group__livelihood_zone_baseline__livelihood_zone__country__iso3166a2",
            "wealth_group__livelihood_zone_baseline__livelihood_zone__country__iso_en_ro_name",
            "wealth_group__livelihood_zone_baseline__livelihood_zone__country__iso_en_name",
            "wealth_group__livelihood_zone_baseline__livelihood_zone__country__iso_en_ro_proper",
            "wealth_group__livelihood_zone_baseline__livelihood_zone__country__iso_en_proper",
            "wealth_group__livelihood_zone_baseline__livelihood_zone__country__iso_fr_name",
            "wealth_group__livelihood_zone_baseline__livelihood_zone__country__iso_fr_proper",
            "wealth_group__livelihood_zone_baseline__livelihood_zone__country__iso_es_name",
        ],
        lookup_expr="iexact",
        label="Country",
    )
    product = MultiFieldFilter(
        [
            *[(field, "icontains") for field in translation_fields("product__common_name")],
            ("product__cpc", "istartswith"),
            *[(field, "icontains") for field in translation_fields("product__description")],
            ("product__aliases", "icontains"),
        ],
        label="Product",
    )

    has_value = filters.BooleanFilter(
        method="filter_has_value",
        label="Has Value",
    )

    def filter_has_value(self, queryset, name, value):
        """
        Filter records based on whether they have meaningful values.
        """
        if value is False:
            return queryset.filter(
                Q(value__isnull=True)
                | Q(value__exact="")
                | Q(value__exact=0)
                | Q(value__exact=[])
                | Q(value__exact={})
            )
        else:
            # This ensures that specifying the filter without a value still returns only records with meaningful values
            return queryset.exclude(
                Q(value__isnull=True)
                | Q(value__exact="")
                | Q(value__exact=0)
                | Q(value__exact=[])
                | Q(value__exact={})
            )


class BaselineWealthGroupCharacteristicValueViewSet(VisibleBaselineMixin, BaseModelViewSet):
    """
    API endpoint that allows wealth characteristic values for baseline wealth groups to be viewed or edited.
    """

    baseline_lookup = "wealth_group__livelihood_zone_baseline"

    queryset = BaselineWealthGroupCharacteristicValue.objects.select_related(
        "wealth_characteristic__characteristic_group",
        "wealth_group__livelihood_zone_baseline__livelihood_zone__country",
        "wealth_group__livelihood_zone_baseline__source_organization",
        "wealth_group__wealth_group_category",
        "product",
        "unit_of_measure",
    )
    serializer_class = BaselineWealthGroupCharacteristicValueSerializer
    filterset_class = BaselineWealthGroupCharacteristicValueFilterSet
    ordering = [
        "wealth_group__livelihood_zone_baseline__livelihood_zone__code",
        "wealth_group__livelihood_zone_baseline__reference_year_end_date",
        "wealth_group__wealth_group_category__ordering",
        "wealth_characteristic__characteristic_group__ordering",
        "wealth_characteristic__ordering",
        "product",
        "wealth_characteristic__code",
    ]
    ordering_fields = ordering


class CommunityWealthGroupCharacteristicValueFilterSet(filters.FilterSet):
    wealth_group = django_filters.ModelChoiceFilter(
        queryset=WealthGroup.objects.exclude(community__isnull=True).select_related(
            "community__livelihood_zone_baseline__livelihood_zone",
            "livelihood_zone_baseline__livelihood_zone",
            "wealth_group_category",
        ),
        widget=autocomplete.ModelSelect2(url="wealthgroup-autocomplete"),
        label="Wealth Group",
    )

    class Meta:
        model = CommunityWealthGroupCharacteristicValue
        fields = [
            "wealth_characteristic",
        ]

    livelihood_zone_baseline = filters.ModelMultipleChoiceFilter(
        field_name="wealth_group__community__livelihood_zone_baseline",
        queryset=LivelihoodZoneBaseline.objects.all(),
        label="Livelihood zone baseline",
    )
    country = MultiFieldFilter(
        [
            "wealth_group__livelihood_zone_baseline__livelihood_zone__country__iso3166a2",
            "wealth_group__livelihood_zone_baseline__livelihood_zone__country__iso_en_ro_name",
            "wealth_group__livelihood_zone_baseline__livelihood_zone__country__iso_en_name",
            "wealth_group__livelihood_zone_baseline__livelihood_zone__country__iso_en_ro_proper",
            "wealth_group__livelihood_zone_baseline__livelihood_zone__country__iso_en_proper",
            "wealth_group__livelihood_zone_baseline__livelihood_zone__country__iso_fr_name",
            "wealth_group__livelihood_zone_baseline__livelihood_zone__country__iso_fr_proper",
            "wealth_group__livelihood_zone_baseline__livelihood_zone__country__iso_es_name",
        ],
        lookup_expr="iexact",
        label="Country",
    )
    product = MultiFieldFilter(
        [
            *[(field, "icontains") for field in translation_fields("product__common_name")],
            ("product__cpc", "istartswith"),
            *[(field, "icontains") for field in translation_fields("product__description")],
            ("product__aliases", "icontains"),
        ],
        label="Product",
    )
    has_value = filters.BooleanFilter(
        method="filter_has_value",
        label="Has Value",
    )

    def filter_has_value(self, queryset, name, value):
        """
        Filter records based on whether they have meaningful values.
        """
        if value is False:
            return queryset.filter(
                Q(value__isnull=True)
                | Q(value__exact="")
                | Q(value__exact=0)
                | Q(value__exact=[])
                | Q(value__exact={})
            )
        else:
            return queryset.exclude(
                Q(value__isnull=True)
                | Q(value__exact="")
                | Q(value__exact=0)
                | Q(value__exact=[])
                | Q(value__exact={})
            )


class CommunityWealthGroupCharacteristicValueViewSet(VisibleBaselineMixin, BaseModelViewSet):
    """
    API endpoint that allows wealth characteristic values for community wealth groups to be viewed or edited.
    """

    baseline_lookup = "wealth_group__livelihood_zone_baseline"

    permission_classes = [IsAuthenticated]
    queryset = CommunityWealthGroupCharacteristicValue.objects.select_related(
        # Rule of thumb: When there is a choice of routes, eg, here we could use
        # "wealth_group__community__livelihood_zone_baseline" or
        # "wealth_group__livelihood_zone_baseline" (ie, not going via community),
        # favour the option with the lowest cardinality.
        # Here for example, if I use wealth_group__livelihood_zone_baseline, the
        # Django ORM will have to populate a LivelihoodZoneBaseline instance for
        # every WealthGroup instance. By going via the community join, the Django
        # ORM only has to populate a LivelihoodZoneBaseline per Community, which
        # will be 4 or 5 times fewer instances. We also remove the need for a third
        # select_related parameter "wealth_group__community". Performance is not
        # critical, but we need a rule of thumb so everything matches up.
        "wealth_characteristic__characteristic_group",
        "wealth_group__community__livelihood_zone_baseline__livelihood_zone__country",
        "wealth_group__community__livelihood_zone_baseline__source_organization",
        "wealth_group__wealth_group_category",
        "product",
        "unit_of_measure",
    )
    serializer_class = CommunityWealthGroupCharacteristicValueSerializer
    filterset_class = CommunityWealthGroupCharacteristicValueFilterSet
    ordering = [
        "wealth_group__community__livelihood_zone_baseline__livelihood_zone__code",
        "wealth_group__community__livelihood_zone_baseline__reference_year_end_date",
        "wealth_group__wealth_group_category__ordering",
        "wealth_group__community__name",
        "wealth_characteristic__characteristic_group__ordering",
        "wealth_characteristic__ordering",
        "product",
        "wealth_characteristic__code",
    ]
    ordering_fields = ordering


class LivelihoodStrategyFilterSet(filters.FilterSet):
    livelihood_zone_baseline = django_filters.ModelChoiceFilter(
        queryset=LivelihoodZoneBaseline.objects.select_related("livelihood_zone"),
        widget=autocomplete.ModelSelect2(url="livelihoodzonebaseline-autocomplete"),
        label="Livelihood Zone Baseline",
    )
    livelihood_zone = django_filters.ModelChoiceFilter(
        field_name="livelihood_zone_baseline__livelihood_zone",
        queryset=LivelihoodZone.objects.all(),
        widget=autocomplete.ModelSelect2(url="livelihoodzone-autocomplete"),
        label="Livelihood Zone",
    )

    class Meta:
        model = LivelihoodStrategy
        fields = [
            "strategy_type",
            "season",
            "product",
            "unit_of_measure",
            "currency",
            "additional_identifier",
        ]

    country = MultiFieldFilter(
        [
            "livelihood_zone_baseline__livelihood_zone__country__iso3166a2",
            "livelihood_zone_baseline__livelihood_zone__country__iso_en_ro_name",
            "livelihood_zone_baseline__livelihood_zone__country__iso_en_name",
            "livelihood_zone_baseline__livelihood_zone__country__iso_en_ro_proper",
            "livelihood_zone_baseline__livelihood_zone__country__iso_en_proper",
            "livelihood_zone_baseline__livelihood_zone__country__iso_fr_name",
            "livelihood_zone_baseline__livelihood_zone__country__iso_fr_proper",
            "livelihood_zone_baseline__livelihood_zone__country__iso_es_name",
        ],
        lookup_expr="iexact",
        label="Country",
    )
    product = MultiFieldFilter(
        [
            *[(field, "icontains") for field in translation_fields("product__common_name")],
            ("product__cpc", "istartswith"),
            *[(field, "icontains") for field in translation_fields("product__description")],
            ("product__aliases", "icontains"),
        ],
        label="Product",
    )
    cpc = UpperCaseFilter("product__cpc", lookup_expr="startswith", label="Product code (CPC)")


class LivelihoodStrategyViewSet(LivelihoodZoneSearchMixin, VisibleBaselineMixin, BaseModelViewSet):
    """
    API endpoint that allows livelihood strategies to be viewed or edited.
    """

    queryset = LivelihoodStrategy.objects.select_related(
        "livelihood_zone_baseline__livelihood_zone__country",
        "livelihood_zone_baseline__source_organization",
        "season",
        "unit_of_measure",
    )
    serializer_class = LivelihoodStrategySerializer
    filterset_class = LivelihoodStrategyFilterSet
    ordering = [
        "livelihood_zone_baseline",
        "strategy_type",
        "season",
        "product",
        "additional_identifier",
    ]
    ordering_fields = ordering
    search_fields = [
        "additional_identifier",
        "strategy_type",
        "livelihood_zone_baseline__livelihood_zone__code",
        "livelihood_zone_baseline__livelihood_zone__alternate_code",
        "reference_year",
    ]

    def get_queryset(self):
        return (
            super()
            .get_queryset()
            .annotate(
                reference_year=Cast(
                    ExtractYear("livelihood_zone_baseline__reference_year_end_date"),
                    output_field=CharField(),
                )
            )
        )


class KeyParameterFilterSet(filters.FilterSet):
    livelihood_strategy = django_filters.ModelChoiceFilter(
        queryset=LivelihoodStrategy.objects.select_related(
            "livelihood_zone_baseline__livelihood_zone__country",
            "season",
            "product",
        ),
        widget=autocomplete.ModelSelect2(url="livelihoodstrategy-autocomplete"),
        label="Livelihood Strategy",
    )
    livelihood_zone_baseline = django_filters.ModelChoiceFilter(
        field_name="livelihood_strategy__livelihood_zone_baseline",
        queryset=LivelihoodZoneBaseline.objects.select_related("livelihood_zone"),
        widget=autocomplete.ModelSelect2(url="livelihoodzonebaseline-autocomplete"),
        label="Livelihood Zone Baseline",
    )
    livelihood_zone = django_filters.ModelChoiceFilter(
        field_name="livelihood_strategy__livelihood_zone_baseline__livelihood_zone",
        queryset=LivelihoodZone.objects.all(),
        widget=autocomplete.ModelSelect2(url="livelihoodzone-autocomplete"),
        label="Livelihood Zone",
    )
    country = MultiFieldFilter(
        [
            "livelihood_strategy__livelihood_zone_baseline__livelihood_zone__country__iso3166a2",
            "livelihood_strategy__livelihood_zone_baseline__livelihood_zone__country__iso_en_ro_name",
            "livelihood_strategy__livelihood_zone_baseline__livelihood_zone__country__iso_en_name",
            "livelihood_strategy__livelihood_zone_baseline__livelihood_zone__country__iso_en_ro_proper",
            "livelihood_strategy__livelihood_zone_baseline__livelihood_zone__country__iso_en_proper",
            "livelihood_strategy__livelihood_zone_baseline__livelihood_zone__country__iso_fr_name",
            "livelihood_strategy__livelihood_zone_baseline__livelihood_zone__country__iso_fr_proper",
            "livelihood_strategy__livelihood_zone_baseline__livelihood_zone__country__iso_es_name",
        ],
        lookup_expr="iexact",
        label="Country",
    )
    product = MultiFieldFilter(
        [
            *[(field, "icontains") for field in translation_fields("livelihood_strategy__product__common_name")],
            ("livelihood_strategy__product__cpc", "istartswith"),
            *[(field, "icontains") for field in translation_fields("livelihood_strategy__product__description")],
            ("livelihood_strategy__product__aliases", "icontains"),
        ],
        label="Product",
    )
    strategy_type = filters.MultipleChoiceFilter(
        choices=LivelihoodStrategyType.choices,
        field_name="livelihood_strategy__strategy_type",
        label="Strategy Type",
    )

    class Meta:
        model = KeyParameter
        fields = [
            "livelihood_strategy",
            "livelihood_zone_baseline",
            "livelihood_zone",
            "monitor_quantity",
            "monitor_price",
        ]


class KeyParameterViewSet(LivelihoodZoneSearchMixin, VisibleBaselineMixin, BaseModelViewSet):
    """
    API endpoint that allows key parameters to be viewed or edited.
    """

    baseline_lookup = "livelihood_strategy__livelihood_zone_baseline"

    queryset = KeyParameter.objects.select_related(
        "livelihood_strategy__livelihood_zone_baseline__livelihood_zone__country",
        "livelihood_strategy__livelihood_zone_baseline__source_organization",
        "livelihood_strategy__season",
        "livelihood_strategy__product",
        "livelihood_strategy__unit_of_measure",
    )
    serializer_class = KeyParameterSerializer
    filterset_class = KeyParameterFilterSet
    ordering = [
        "livelihood_strategy__livelihood_zone_baseline",
        "livelihood_strategy__strategy_type",
        "livelihood_strategy__season",
        "livelihood_strategy__product",
        "livelihood_strategy__additional_identifier",
    ]
    ordering_fields = ordering
    livelihood_zone_search_field = "livelihood_strategy__livelihood_zone_baseline__livelihood_zone"
    search_fields = [
        "livelihood_strategy__additional_identifier",
        "livelihood_strategy__livelihood_zone_baseline__livelihood_zone__code",
        "livelihood_strategy__livelihood_zone_baseline__livelihood_zone__alternate_code",
        "livelihood_strategy__product__cpc",
    ]


LIVELIHOOD_ACTIVITY_ORDER_BY = ["sort_key"]


class LivelihoodActivityFilterSet(filters.FilterSet):
    livelihood_strategy = django_filters.ModelChoiceFilter(
        queryset=LivelihoodStrategy.objects.select_related(
            "livelihood_zone_baseline__livelihood_zone",
            "season",
            "product",
        ),
        widget=autocomplete.ModelSelect2(url="livelihoodstrategy-autocomplete"),
        label="Livelihood Strategy",
    )
    livelihood_zone_baseline = django_filters.ModelChoiceFilter(
        queryset=LivelihoodZoneBaseline.objects.select_related("livelihood_zone"),
        widget=autocomplete.ModelSelect2(url="livelihoodzonebaseline-autocomplete"),
        label="Livelihood Zone Baseline",
    )
    livelihood_zone = django_filters.ModelChoiceFilter(
        field_name="livelihood_zone_baseline__livelihood_zone",
        queryset=LivelihoodZone.objects.all(),
        widget=autocomplete.ModelSelect2(url="livelihoodzone-autocomplete"),
        label="Livelihood Zone",
    )
    wealth_group = django_filters.ModelChoiceFilter(
        queryset=WealthGroup.objects.select_related(
            "community__livelihood_zone_baseline__livelihood_zone",
            "livelihood_zone_baseline__livelihood_zone",
            "wealth_group_category",
        ),
        widget=autocomplete.ModelSelect2(url="wealthgroup-autocomplete"),
        label="Wealth Group",
    )
    wealth_group_category = django_filters.ModelMultipleChoiceFilter(
        field_name="wealth_group__wealth_group_category",
        queryset=WealthGroupCategory.objects.all(),
        label="Wealth Group Category",
    )

    class Meta:
        model = LivelihoodActivity
        fields = [
            "strategy_type",
            "scenario",
            "quantity_produced",
            "quantity_sold",
            "quantity_other_uses",
            "quantity_consumed",
            "price",
            "income",
            "expenditure",
            "kcals_consumed",
            "percentage_kcals",
        ]

    country = MultiFieldFilter(
        [
            "livelihood_zone_baseline__livelihood_zone__country__iso3166a2",
            "livelihood_zone_baseline__livelihood_zone__country__iso_en_ro_name",
            "livelihood_zone_baseline__livelihood_zone__country__iso_en_name",
            "livelihood_zone_baseline__livelihood_zone__country__iso_en_ro_proper",
            "livelihood_zone_baseline__livelihood_zone__country__iso_en_proper",
            "livelihood_zone_baseline__livelihood_zone__country__iso_fr_name",
            "livelihood_zone_baseline__livelihood_zone__country__iso_fr_proper",
            "livelihood_zone_baseline__livelihood_zone__country__iso_es_name",
        ],
        lookup_expr="iexact",
        label="Country",
    )
    product = MultiFieldFilter(
        [
            *[(field, "icontains") for field in translation_fields("livelihood_strategy__product__common_name")],
            ("livelihood_strategy__product__cpc", "istartswith"),
            *[(field, "icontains") for field in translation_fields("livelihood_strategy__product__description")],
            ("livelihood_strategy__product__aliases", "icontains"),
        ],
        label="Product",
    )
    cpc = UpperCaseFilter("livelihood_strategy__product__cpc", lookup_expr="startswith", label="Product code (CPC)")
    livelihood_zone = CharFilter(
        field_name="livelihood_zone_baseline__livelihood_zone__code",
        lookup_expr="iexact",
        label="Livelihood Zone",
    )


class LivelihoodActivityViewSet(LivelihoodZoneSearchMixin, VisibleBaselineMixin, BaseModelViewSet):
    """
    API endpoint that allows livelihood activities to be viewed or edited.
    """

    permission_classes = [IsAuthenticated]
    queryset = LivelihoodActivity.objects.select_related(
        "livelihood_strategy__product",
        "livelihood_strategy__season",
        "livelihood_strategy__unit_of_measure",
        "wealth_group__community__livelihood_zone_baseline__livelihood_zone__country",
        "wealth_group__community__livelihood_zone_baseline__source_organization",
        "wealth_group__wealth_group_category",
    ).order_by(*LIVELIHOOD_ACTIVITY_ORDER_BY)
    serializer_class = LivelihoodActivitySerializer
    filterset_class = LivelihoodActivityFilterSet
    search_fields = [
        "scenario",
        "strategy_type",
        "livelihood_zone_baseline__livelihood_zone__code",
        "livelihood_zone_baseline__livelihood_zone__alternate_code",
        "reference_year",
    ]
    ordering_fields = LIVELIHOOD_ACTIVITY_ORDER_BY

    def get_queryset(self):
        return (
            super()
            .get_queryset()
            .annotate(
                reference_year=Cast(
                    ExtractYear("livelihood_zone_baseline__reference_year_end_date"),
                    output_field=CharField(),
                )
            )
        )


class BaselineLivelihoodActivityFilterSet(LivelihoodActivityFilterSet):
    class Meta(LivelihoodActivityFilterSet.Meta):
        model = BaselineLivelihoodActivity


class BaselineLivelihoodActivityViewSet(LivelihoodActivityViewSet):
    """
    API endpoint that allows baseline livelihood activities to be viewed or edited.
    """

    permission_classes = api_settings.DEFAULT_PERMISSION_CLASSES
    queryset = BaselineLivelihoodActivity.objects.select_related(
        "livelihood_strategy__product",
        "livelihood_strategy__season",
        "livelihood_strategy__unit_of_measure",
        "wealth_group__community__livelihood_zone_baseline__livelihood_zone__country",
        "wealth_group__community__livelihood_zone_baseline__source_organization",
        "wealth_group__wealth_group_category",
    ).order_by(*LIVELIHOOD_ACTIVITY_ORDER_BY)
    serializer_class = BaselineLivelihoodActivitySerializer
    filterset_class = BaselineLivelihoodActivityFilterSet


class ResponseLivelihoodActivityFilterSet(LivelihoodActivityFilterSet):
    class Meta(LivelihoodActivityFilterSet.Meta):
        model = ResponseLivelihoodActivity


class ResponseLivelihoodActivityViewSet(LivelihoodActivityViewSet):
    """
    API endpoint that allows response livelihood activities to be viewed or edited.
    """

    permission_classes = api_settings.DEFAULT_PERMISSION_CLASSES
    queryset = ResponseLivelihoodActivity.objects.select_related(
        "livelihood_strategy__product",
        "livelihood_strategy__season",
        "livelihood_strategy__unit_of_measure",
        "wealth_group__community__livelihood_zone_baseline__livelihood_zone__country",
        "wealth_group__community__livelihood_zone_baseline__source_organization",
        "wealth_group__wealth_group_category",
    ).order_by(*LIVELIHOOD_ACTIVITY_ORDER_BY)
    serializer_class = ResponseLivelihoodActivitySerializer
    filterset_class = ResponseLivelihoodActivityFilterSet


class MilkProductionFilterSet(LivelihoodActivityFilterSet):
    class Meta(LivelihoodActivityFilterSet.Meta):
        model = MilkProduction
        fields = LivelihoodActivityFilterSet.Meta.fields + [
            "milking_animals",
            "lactation_days",
            "daily_production",
            "type_of_milk_sold_or_other_uses",
        ]


class MilkProductionViewSet(LivelihoodActivityViewSet):
    """
    API endpoint that allows milk production to be viewed or edited.
    """

    queryset = MilkProduction.objects.select_related(
        "livelihood_strategy__product",
        "livelihood_strategy__season",
        "livelihood_strategy__unit_of_measure",
        "wealth_group__community__livelihood_zone_baseline__livelihood_zone__country",
        "wealth_group__community__livelihood_zone_baseline__source_organization",
        "wealth_group__wealth_group_category",
    ).order_by(*LIVELIHOOD_ACTIVITY_ORDER_BY)
    serializer_class = MilkProductionSerializer
    filterset_class = MilkProductionFilterSet
    search_fields = [
        "scenario",
        "strategy_type",
        "type_of_milk_sold_or_other_uses",
    ]


class ButterProductionFilterSet(LivelihoodActivityFilterSet):
    class Meta(LivelihoodActivityFilterSet.Meta):
        model = ButterProduction


class ButterProductionViewSet(LivelihoodActivityViewSet):
    """
    API endpoint that allows butter production to be viewed or edited.
    """

    queryset = ButterProduction.objects.select_related(
        "livelihood_strategy__product",
        "livelihood_strategy__season",
        "livelihood_strategy__unit_of_measure",
        "wealth_group__community__livelihood_zone_baseline__livelihood_zone__country",
        "wealth_group__community__livelihood_zone_baseline__source_organization",
        "wealth_group__wealth_group_category",
    ).order_by(*LIVELIHOOD_ACTIVITY_ORDER_BY)
    serializer_class = ButterProductionSerializer
    filterset_class = ButterProductionFilterSet


class MeatProductionFilterSet(LivelihoodActivityFilterSet):
    class Meta(LivelihoodActivityFilterSet.Meta):
        model = MeatProduction
        fields = LivelihoodActivityFilterSet.Meta.fields + [
            "animals_slaughtered",
            "carcass_weight",
        ]


class MeatProductionViewSet(LivelihoodActivityViewSet):
    """
    API endpoint that allows meat production to be viewed or edited.
    """

    queryset = MeatProduction.objects.select_related(
        "livelihood_strategy__product",
        "livelihood_strategy__season",
        "livelihood_strategy__unit_of_measure",
        "wealth_group__community__livelihood_zone_baseline__livelihood_zone__country",
        "wealth_group__community__livelihood_zone_baseline__source_organization",
        "wealth_group__wealth_group_category",
    ).order_by(*LIVELIHOOD_ACTIVITY_ORDER_BY)
    serializer_class = MeatProductionSerializer
    filterset_class = MeatProductionFilterSet


class LivestockSaleFilterSet(LivelihoodActivityFilterSet):
    class Meta(LivelihoodActivityFilterSet.Meta):
        model = LivestockSale


class LivestockSaleViewSet(LivelihoodActivityViewSet):
    """
    API endpoint that allows livestock sales to be viewed or edited.
    """

    queryset = LivestockSale.objects.select_related(
        "livelihood_strategy__product",
        "livelihood_strategy__season",
        "livelihood_strategy__unit_of_measure",
        "wealth_group__community__livelihood_zone_baseline__livelihood_zone__country",
        "wealth_group__community__livelihood_zone_baseline__source_organization",
        "wealth_group__wealth_group_category",
    ).order_by(*LIVELIHOOD_ACTIVITY_ORDER_BY)
    serializer_class = LivestockSaleSerializer
    filterset_class = LivestockSaleFilterSet


class OtherLivestockProductionFilterSet(LivelihoodActivityFilterSet):
    class Meta(LivelihoodActivityFilterSet.Meta):
        model = OtherLivestockProduction


class OtherLivestockProductionViewSet(LivelihoodActivityViewSet):
    """
    API endpoint that allows other livestock production to be viewed or edited.
    """

    queryset = OtherLivestockProduction.objects.select_related(
        "livelihood_strategy__product",
        "livelihood_strategy__season",
        "livelihood_strategy__unit_of_measure",
        "wealth_group__community__livelihood_zone_baseline__livelihood_zone__country",
        "wealth_group__community__livelihood_zone_baseline__source_organization",
        "wealth_group__wealth_group_category",
    ).order_by(*LIVELIHOOD_ACTIVITY_ORDER_BY)
    serializer_class = OtherLivestockProductionSerializer
    filterset_class = OtherLivestockProductionFilterSet


class CropProductionFilterSet(LivelihoodActivityFilterSet):
    class Meta(LivelihoodActivityFilterSet.Meta):
        model = CropProduction


class CropProductionViewSet(LivelihoodActivityViewSet):
    """
    API endpoint that allows crop production to be viewed or edited.
    """

    queryset = CropProduction.objects.select_related(
        "livelihood_strategy__product",
        "livelihood_strategy__season",
        "livelihood_strategy__unit_of_measure",
        "wealth_group__community__livelihood_zone_baseline__livelihood_zone__country",
        "wealth_group__community__livelihood_zone_baseline__source_organization",
        "wealth_group__wealth_group_category",
    ).order_by(*LIVELIHOOD_ACTIVITY_ORDER_BY)
    serializer_class = CropProductionSerializer
    filterset_class = CropProductionFilterSet


class FoodPurchaseFilterSet(LivelihoodActivityFilterSet):
    class Meta(LivelihoodActivityFilterSet.Meta):
        model = FoodPurchase
        fields = LivelihoodActivityFilterSet.Meta.fields + [
            "unit_multiple",
            "times_per_month",
            "months_per_year",
        ]


class FoodPurchaseViewSet(LivelihoodActivityViewSet):
    """
    API endpoint that allows food purchases to be viewed or edited.
    """

    queryset = FoodPurchase.objects.select_related(
        "livelihood_strategy__product",
        "livelihood_strategy__season",
        "livelihood_strategy__unit_of_measure",
        "wealth_group__community__livelihood_zone_baseline__livelihood_zone__country",
        "wealth_group__community__livelihood_zone_baseline__source_organization",
        "wealth_group__wealth_group_category",
    ).order_by(*LIVELIHOOD_ACTIVITY_ORDER_BY)
    serializer_class = FoodPurchaseSerializer
    filterset_class = FoodPurchaseFilterSet


class PaymentInKindFilterSet(LivelihoodActivityFilterSet):
    class Meta(LivelihoodActivityFilterSet.Meta):
        model = PaymentInKind
        fields = LivelihoodActivityFilterSet.Meta.fields + [
            "payment_per_time",
            "people_per_household",
            "times_per_month",
            "months_per_year",
        ]


class PaymentInKindViewSet(LivelihoodActivityViewSet):
    """
    API endpoint that allows payments in kind to be viewed or edited.
    """

    queryset = PaymentInKind.objects.select_related(
        "livelihood_strategy__product",
        "livelihood_strategy__season",
        "livelihood_strategy__unit_of_measure",
        "wealth_group__community__livelihood_zone_baseline__livelihood_zone__country",
        "wealth_group__community__livelihood_zone_baseline__source_organization",
        "wealth_group__wealth_group_category",
    ).order_by(*LIVELIHOOD_ACTIVITY_ORDER_BY)
    serializer_class = PaymentInKindSerializer
    filterset_class = PaymentInKindFilterSet


class ReliefGiftOtherFilterSet(LivelihoodActivityFilterSet):
    class Meta(LivelihoodActivityFilterSet.Meta):
        model = ReliefGiftOther
        fields = LivelihoodActivityFilterSet.Meta.fields + [
            "unit_multiple",
            "times_per_year",
        ]


class ReliefGiftOtherViewSet(LivelihoodActivityViewSet):
    """
    API endpoint that allows relief, gifts and other food to be viewed or edited.
    """

    queryset = ReliefGiftOther.objects.select_related(
        "livelihood_strategy__product",
        "livelihood_strategy__season",
        "livelihood_strategy__unit_of_measure",
        "wealth_group__community__livelihood_zone_baseline__livelihood_zone__country",
        "wealth_group__community__livelihood_zone_baseline__source_organization",
        "wealth_group__wealth_group_category",
    ).order_by(*LIVELIHOOD_ACTIVITY_ORDER_BY)
    serializer_class = ReliefGiftOtherSerializer
    filterset_class = ReliefGiftOtherFilterSet


class FishingFilterSet(LivelihoodActivityFilterSet):
    class Meta(LivelihoodActivityFilterSet.Meta):
        model = Fishing


class HuntingFilterSet(LivelihoodActivityFilterSet):
    class Meta(LivelihoodActivityFilterSet.Meta):
        model = Hunting


class HuntingViewSet(LivelihoodActivityViewSet):
    """
    API endpoint that allows hunting to be viewed or edited when available
    """

    queryset = Hunting.objects.select_related(
        "livelihood_strategy__product",
        "livelihood_strategy__season",
        "livelihood_strategy__unit_of_measure",
        "wealth_group__community__livelihood_zone_baseline__livelihood_zone__country",
        "wealth_group__community__livelihood_zone_baseline__source_organization",
        "wealth_group__wealth_group_category",
    ).order_by(*LIVELIHOOD_ACTIVITY_ORDER_BY)
    serializer_class = HuntingSerializer
    filterset_class = HuntingFilterSet


class FishingViewSet(LivelihoodActivityViewSet):
    """
    API endpoint that allows fishing to be viewed or edited.
    """

    queryset = Fishing.objects.select_related(
        "livelihood_strategy__product",
        "livelihood_strategy__season",
        "livelihood_strategy__unit_of_measure",
        "wealth_group__community__livelihood_zone_baseline__livelihood_zone__country",
        "wealth_group__community__livelihood_zone_baseline__source_organization",
        "wealth_group__wealth_group_category",
    ).order_by(*LIVELIHOOD_ACTIVITY_ORDER_BY)
    serializer_class = FishingSerializer
    filterset_class = FishingFilterSet


class WildFoodGatheringFilterSet(LivelihoodActivityFilterSet):
    class Meta(LivelihoodActivityFilterSet.Meta):
        model = WildFoodGathering


class WildFoodGatheringViewSet(LivelihoodActivityViewSet):
    """
    API endpoint that allows wild food gathering to be viewed or edited.
    """

    queryset = WildFoodGathering.objects.select_related(
        "livelihood_strategy__product",
        "livelihood_strategy__season",
        "livelihood_strategy__unit_of_measure",
        "wealth_group__community__livelihood_zone_baseline__livelihood_zone__country",
        "wealth_group__community__livelihood_zone_baseline__source_organization",
        "wealth_group__wealth_group_category",
    ).order_by(*LIVELIHOOD_ACTIVITY_ORDER_BY)
    serializer_class = WildFoodGatheringSerializer
    filterset_class = WildFoodGatheringFilterSet


class OtherCashIncomeFilterSet(LivelihoodActivityFilterSet):
    class Meta(LivelihoodActivityFilterSet.Meta):
        model = OtherCashIncome
        fields = LivelihoodActivityFilterSet.Meta.fields + [
            "payment_per_time",
            "people_per_household",
            "times_per_month",
            "months_per_year",
            "times_per_year",
        ]


class OtherCashIncomeViewSet(LivelihoodActivityViewSet):
    """
    API endpoint that allows other cash income to be viewed or edited.
    """

    queryset = OtherCashIncome.objects.select_related(
        "livelihood_strategy__product",
        "livelihood_strategy__season",
        "livelihood_strategy__unit_of_measure",
        "wealth_group__community__livelihood_zone_baseline__livelihood_zone__country",
        "wealth_group__community__livelihood_zone_baseline__source_organization",
        "wealth_group__wealth_group_category",
    ).order_by(*LIVELIHOOD_ACTIVITY_ORDER_BY)
    serializer_class = OtherCashIncomeSerializer
    filterset_class = OtherCashIncomeFilterSet


class OtherPurchaseFilterSet(LivelihoodActivityFilterSet):
    class Meta(LivelihoodActivityFilterSet.Meta):
        model = OtherPurchase
        fields = LivelihoodActivityFilterSet.Meta.fields + [
            "unit_multiple",
            "times_per_month",
            "months_per_year",
        ]


class OtherPurchaseViewSet(LivelihoodActivityViewSet):
    """
    API endpoint that allows other purchases to be viewed or edited.
    """

    queryset = OtherPurchase.objects.select_related(
        "livelihood_strategy__product",
        "livelihood_strategy__season",
        "livelihood_strategy__unit_of_measure",
        "wealth_group__community__livelihood_zone_baseline__livelihood_zone__country",
        "wealth_group__community__livelihood_zone_baseline__source_organization",
        "wealth_group__wealth_group_category",
    ).order_by(*LIVELIHOOD_ACTIVITY_ORDER_BY)
    serializer_class = OtherPurchaseSerializer
    filterset_class = OtherPurchaseFilterSet


class SeasonalActivityFilterSet(filters.FilterSet):
    class Meta:
        model = SeasonalActivity
        fields = [
            "livelihood_zone_baseline",
            "seasonal_activity_type",
            "season",
            "product",
            "is_key",
        ]


class SeasonalActivityViewSet(VisibleBaselineMixin, BaseModelViewSet):
    """
    API endpoint that allows seasonal activities to be viewed or edited.
    """

    queryset = (
        SeasonalActivity.objects.select_related(
            "seasonal_activity_type",
            "livelihood_zone_baseline__livelihood_zone__country",
            "livelihood_zone_baseline__source_organization",
            "product",
        )
        .prefetch_related("season")
        .defer(
            "livelihood_zone_baseline__geography",
        )
    )
    serializer_class = SeasonalActivitySerializer
    filterset_class = SeasonalActivityFilterSet
    ordering = [
        "livelihood_zone_baseline__livelihood_zone__code",
        "livelihood_zone_baseline__reference_year_end_date",
        "seasonal_activity_type__activity_category",
        "product__cpc",
        "seasonal_activity_type__ordering",
    ]
    ordering_fields = ordering


class SeasonalActivityOccurrenceFilterSet(filters.FilterSet):
    is_key = filters.BooleanFilter(field_name="seasonal_activity__is_key", label="Key seasonal activity")
    # Community.__str__() dereferences community.livelihood_zone_baseline.livelihood_zone, so without
    # select_related the browsable API's filter dropdown does 2 extra queries per Community choice rendered.
    community = filters.ModelChoiceFilter(
        queryset=Community.objects.select_related("livelihood_zone_baseline__livelihood_zone").defer(
            "geography", "livelihood_zone_baseline__geography"
        )
    )

    class Meta:
        model = SeasonalActivityOccurrence
        fields = [
            "seasonal_activity",
            "livelihood_zone_baseline",
            "community",
            "start",
            "end",
            "is_key",
        ]


class SeasonalActivityOccurrenceViewSet(VisibleBaselineMixin, BaseModelViewSet):
    """
    API endpoint that allows seasonal activity occurrences to be viewed or edited.
    """

    permission_classes = [IsAuthenticated]
    queryset = (
        SeasonalActivityOccurrence.objects.select_related(
            "community",
            "livelihood_zone_baseline__livelihood_zone__country",
            "livelihood_zone_baseline__source_organization",
            "seasonal_activity__product",
            "seasonal_activity__seasonal_activity_type",
        )
        .prefetch_related("seasonal_activity__season")
        .defer(
            "livelihood_zone_baseline__geography",
            "community__geography",
        )
    )
    serializer_class = SeasonalActivityOccurrenceSerializer
    filterset_class = SeasonalActivityOccurrenceFilterSet
    ordering = [
        "livelihood_zone_baseline__livelihood_zone__code",
        "livelihood_zone_baseline__reference_year_end_date",
        "community__name",
        "seasonal_activity__seasonal_activity_type__activity_category",
        "seasonal_activity__product__cpc",
        "seasonal_activity__seasonal_activity_type__ordering",
    ]
    ordering_fields = ordering


class BaselineSeasonalActivityOccurrenceFilterSet(SeasonalActivityOccurrenceFilterSet):

    class Meta(SeasonalActivityOccurrenceFilterSet.Meta):
        model = BaselineSeasonalActivityOccurrence


class BaselineSeasonalActivityOccurrenceViewSet(VisibleBaselineMixin, BaseModelViewSet):
    """
    API endpoint that allows zone-level seasonal activity occurrences to be viewed or edited.
    """

    queryset = (
        BaselineSeasonalActivityOccurrence.objects.select_related(
            "livelihood_zone_baseline__livelihood_zone__country",
            "livelihood_zone_baseline__source_organization",
            "seasonal_activity__product",
            "seasonal_activity__seasonal_activity_type",
        )
        .prefetch_related("seasonal_activity__season")
        .defer(
            "livelihood_zone_baseline__geography",
        )
    )
    serializer_class = BaselineSeasonalActivityOccurrenceSerializer
    filterset_class = BaselineSeasonalActivityOccurrenceFilterSet
    ordering = [
        "livelihood_zone_baseline__livelihood_zone__code",
        "livelihood_zone_baseline__reference_year_end_date",
        "seasonal_activity__seasonal_activity_type__activity_category",
        "seasonal_activity__product__cpc",
        "seasonal_activity__seasonal_activity_type__ordering",
    ]
    ordering_fields = ordering


class CommunityCropProductionFilterSet(filters.FilterSet):
    class Meta:
        model = CommunityCropProduction
        fields = [
            "community",
            "crop",
            "crop_purpose",
            "season",
            "yield_with_inputs",
            "yield_without_inputs",
            "seed_requirement",
            "crop_unit_of_measure",
            "land_unit_of_measure",
        ]


class CommunityCropProductionViewSet(VisibleBaselineMixin, BaseModelViewSet):
    """
    API endpoint that allows community crop productions to be viewed or edited.
    """

    baseline_lookup = "community__livelihood_zone_baseline"

    permission_classes = [IsAuthenticated]
    queryset = CommunityCropProduction.objects.select_related(
        "community__livelihood_zone_baseline__livelihood_zone__country",
        "community__livelihood_zone_baseline__source_organization",
        "crop",
        "season",
        "crop_unit_of_measure",
        "land_unit_of_measure",
    )
    serializer_class = CommunityCropProductionSerializer
    filterset_class = CommunityCropProductionFilterSet
    search_fields = [
        "crop_purpose",
    ]


class CommunityLivestockFilterSet(filters.FilterSet):
    class Meta:
        model = CommunityLivestock
        fields = [
            "community",
            "livestock",
            "birth_interval",
            "wet_season_lactation_period",
            "wet_season_milk_production",
            "dry_season_lactation_period",
            "dry_season_milk_production",
            "age_at_sale",
            "additional_attributes",
        ]
        filter_overrides = {
            models.JSONField: {
                "filter_class": filters.CharFilter,
                "additional_attributes": lambda f: {"lookup_expr": "icontains"},
            },
        }


class CommunityLivestockViewSet(VisibleBaselineMixin, BaseModelViewSet):
    """
    API endpoint that allows wealth group attributes to be viewed or edited.
    """

    baseline_lookup = "community__livelihood_zone_baseline"

    permission_classes = [IsAuthenticated]
    queryset = CommunityLivestock.objects.select_related(
        "community__livelihood_zone_baseline__livelihood_zone__country",
        "community__livelihood_zone_baseline__source_organization",
        "livestock",
    )
    serializer_class = CommunityLivestockSerializer
    filterset_class = CommunityLivestockFilterSet


class MarketPriceFilterSet(filters.FilterSet):
    class Meta:
        model = MarketPrice
        fields = [
            "community",
            "product",
            "market",
            "description",
            "currency",
            "unit_of_measure",
            "low_price_start",
            "low_price_end",
            "low_price",
            "high_price_start",
            "high_price_end",
            "high_price",
        ]


class MarketPriceViewSet(VisibleBaselineMixin, BaseModelViewSet):
    """
    API endpoint that allows market prices to be viewed or edited.
    """

    baseline_lookup = "community__livelihood_zone_baseline"

    permission_classes = [IsAuthenticated]
    queryset = MarketPrice.objects.select_related(
        "community__livelihood_zone_baseline__livelihood_zone__country",
        "community__livelihood_zone_baseline__source_organization",
        "market",
        "product",
        "unit_of_measure",
    )
    serializer_class = MarketPriceSerializer
    filterset_class = MarketPriceFilterSet
    search_fields = [
        "description",
    ]


class SeasonalProductionPerformanceFilterSet(filters.FilterSet):
    class Meta:
        model = SeasonalProductionPerformance
        fields = [
            "community",
            "performance_year_start_date",
            "performance_year_end_date",
            "seasonal_performance",
        ]


class SeasonalProductionPerformanceViewSet(VisibleBaselineMixin, BaseModelViewSet):
    """
    API endpoint that allows seasonal production performance to be viewed or edited.
    """

    baseline_lookup = "community__livelihood_zone_baseline"

    permission_classes = [IsAuthenticated]
    queryset = SeasonalProductionPerformance.objects.select_related(
        "community__livelihood_zone_baseline__livelihood_zone__country",
        "community__livelihood_zone_baseline__source_organization",
    )
    serializer_class = SeasonalProductionPerformanceSerializer
    filterset_class = SeasonalProductionPerformanceFilterSet


class HazardFilterSet(filters.FilterSet):
    class Meta:
        model = Hazard
        fields = [
            "community",
            "chronic_or_periodic",
            "ranking",
            "hazard_category",
            "description",
        ]


class HazardViewSet(VisibleBaselineMixin, BaseModelViewSet):
    """
    API endpoint that allows hazards to be viewed or edited.
    """

    baseline_lookup = "community__livelihood_zone_baseline"

    permission_classes = [IsAuthenticated]
    queryset = Hazard.objects.select_related(
        "community__livelihood_zone_baseline__livelihood_zone__country",
        "community__livelihood_zone_baseline__source_organization",
        "hazard_category",
    )
    serializer_class = HazardSerializer
    filterset_class = HazardFilterSet
    search_fields = [
        "chronic_or_periodic",
        "description",
    ]


class EventFilterSet(filters.FilterSet):
    class Meta:
        model = Event
        fields = [
            "community",
            "event_year_start_date",
            "event_year_end_date",
            "description",
        ]


class EventViewSet(VisibleBaselineMixin, BaseModelViewSet):
    """
    API endpoint that allows events to be viewed or edited.
    """

    baseline_lookup = "community__livelihood_zone_baseline"

    permission_classes = [IsAuthenticated]
    queryset = Event.objects.select_related(
        "community__livelihood_zone_baseline__livelihood_zone__country",
        "community__livelihood_zone_baseline__source_organization",
    )
    serializer_class = EventSerializer
    filterset_class = EventFilterSet
    search_fields = [
        "description",
    ]


class ExpandabilityFactorFilterSet(filters.FilterSet):
    class Meta:
        model = ExpandabilityFactor
        fields = [
            "livelihood_strategy",
            "wealth_group",
            "percentage_produced",
            "percentage_sold",
            "percentage_other_uses",
            "percentage_consumed",
            "percentage_income",
            "percentage_expenditure",
            "remark",
        ]


class ExpandabilityFactorViewSet(VisibleBaselineMixin, BaseModelViewSet):
    """
    API endpoint that allows expandability factors to be viewed or edited.
    """

    baseline_lookup = "wealth_group__livelihood_zone_baseline"

    permission_classes = [IsAuthenticated]
    queryset = ExpandabilityFactor.objects.select_related(
        "livelihood_strategy__currency",
        "livelihood_strategy__product",
        "livelihood_strategy__season",
        "livelihood_strategy__unit_of_measure",
        "wealth_group__community",
        "wealth_group__community__livelihood_zone_baseline__livelihood_zone__country",
        "wealth_group__community__livelihood_zone_baseline__source_organization",
        "wealth_group__wealth_group_category",
    )
    serializer_class = ExpandabilityFactorSerializer
    filterset_class = ExpandabilityFactorFilterSet
    search_fields = [
        "remark",
    ]


class CopingStrategyFilterSet(filters.FilterSet):
    class Meta:
        model = CopingStrategy
        fields = [
            "community",
            "leaders",
            "wealth_group",
            "livelihood_strategy",
            "strategy",
            "by_value",
        ]


class CopingStrategyViewSet(VisibleBaselineMixin, BaseModelViewSet):
    """
    API endpoint that allows coping strategies to be viewed or edited.
    """

    baseline_lookup = "wealth_group__livelihood_zone_baseline"

    permission_classes = [IsAuthenticated]
    queryset = CopingStrategy.objects.select_related(
        "community__livelihood_zone_baseline__livelihood_zone__country",
        "community__livelihood_zone_baseline__livelihood_zone__country",
        "community__livelihood_zone_baseline__source_organization",
        "community__livelihood_zone_baseline__source_organization",
        "livelihood_strategy__currency",
        "livelihood_strategy__product",
        "livelihood_strategy__season",
        "livelihood_strategy__unit_of_measure",
        "wealth_group__wealth_group_category",
    )
    serializer_class = CopingStrategySerializer
    filterset_class = CopingStrategyFilterSet
    search_fields = [
        "leaders",
        "strategy",
    ]


class LivelihoodActivitySummaryViewSet(VisibleBaselineMixin, AggregatingViewSet):
    """
    Aggregated summary of LivelihoodActivity data for Baseline Wealth Groups.

    The viewset accepts additional `slice` parameters in addition to the regular filter parameters.  The regular
    filter parameters determine Livelihood Activities that are included in the data to be aggregated. The `slice`
    parameters are used to calculate the amount of overall income, expenditure, kcals_consumed and percentage_kcals
    that are derived from the slice.

    Each row in the results contains the total amount for each indicator (income, expenditure, kcals_consumed,
    percentage_kcals), the amount contributed by the slice, and the percentage of the total contributed by the slice.

    Each row contains the aggregated indicator values for a group based on a distinct set of metadata. The groups
    are defined using the `&fields` parameter. If you omit the fields parameter all fields are returned.

    Note that because the viewset aggregates across the requested fields, it is very easy to over count the values.
    It is important to understand exactly what data is being aggregated and ensure that appropriate filters have been
    applied. For example, if a Baseline contains data for both the Baseline and the Response scenario, and you don't
    specify a scenario filter, then the resulting indicator values will be the sum of the values for both scenarios.

    The slice parameters are:

      - slice_by_product (for multiple, repeat the parameter, eg, slice_by_product=R0&slice_by_product=B01). These
        match any CPC code that starts with the value. (The client needs to convert the selected product to CPC.)

      - slice_by_strategy_type - you can specify multiple, and you need to pass the code not the label (which could be
        translated). (These are case-insensitive but otherwise must be an exact match.)

    The slice selects Livelihood Activities that match both the Products and the Strategy Types. I.e. if you pass
    a slice_by_product for a Product that isn't relevant for the selected `slice_by_strategy_type` then no activities
    will be selected and the slice values will be zero.

    The aggregates produced are:

        income_sum_row
        expenditure_sum_row
        kcals_consumed_sum_row
        percentage_kcals_sum_row

    If a slice is specified, the following additional aggregates are produced:

        income_sum_slice
        income_sum_slice_percentage_of_row
        expenditure_sum_slice
        expenditure_sum_slice_percentage_of_row
        kcals_consumed_sum_slice
        kcals_consumed_sum_slice_percentage_of_row
        percentage_kcals_sum_slice
        percentage_kcals_sum_slice_percentage_of_row

    The slice_percentage_of_row fields represent the percentage of the total row value that is contributed by the
    slice.  Note that if the slice field (product or strategy type) is also included in the &fields parameter, then the
    slice_percentage_of_row values will either be 0 or 100%, depending on whether the value for that field in this
    row matches the slice.

    You can filter by any calculated slice or row aggregate by prefixing its name with `min_` or `max_`. For example:

        &min_income_sum_slice_percentage_of_row=52

    The viewset currently only supports a single slice at a time. For combining slices, run multiple searches, and
    compare them externally.

    Translated fields, eg, name, description, are rendered in the currently selected locale if possible. (Except
    Country, which has different translations following ISO.) This can be selected in the UI or set using
    `&language=pt`, for example, which overrides the UI selection.

    The product hierarchy can be retrieved from the classified product endpoint /api/classifiedproduct/.

    The ordering code is also shared with the normal LZB endpoint, which uses the standard &ordering= parameter. If
    none are specified, the results are sorted by the aggregations descending, ie, biggest percentage first.

    Example URL:

    http://localhost:8000/api/livelihoodactivitysummary/
        ?language=pt
        &country=KE
        &scenario=baseline
        &slice_by_product=R011
        &slice_by_strategy_type=CropProduction
        &fields=country,livelihood_zone_baseline_name,primary_livelihood_system,currency,reference_year_start_date,
            reference_year_end_date,valid_from_date,valid_to_date,population_source,population_estimate,
            wealth_group_category,product,product_common_name
        &min_income_sum_slice_percentage_of_row=52

    The strategy type codes are:
        MilkProduction
        ButterProduction
        MeatProduction
        LivestockSale
        CropProduction
        FoodPurchase
        PaymentInKind
        ReliefGiftOther
        Hunting
        Fishing
        WildFoodGathering
        OtherCashIncome
        OtherPurchase

    """

    queryset = (
        LivelihoodActivity.objects.filter(wealth_group__community__isnull=True)
        .select_related(
            "livelihood_zone_baseline__livelihood_zone__country",
            "livelihood_zone_baseline__source_organization",
            "livelihood_zone_baseline__primary_livelihood_system",
            "wealth_group__wealth_group_category",
            "livelihood_strategy__product",
            "livelihood_strategy__season",
        )
        .order_by(*LIVELIHOOD_ACTIVITY_ORDER_BY)
    )
    serializer_class = LivelihoodActivitySummarySerializer
    filterset_class = LivelihoodActivityFilterSet

    wealth_group_group_by_fields = {
        "wealth_group",
        "wealth_group_category",
        "wealth_group_category_name",
        "wealth_group_category_ordering",
        "percentage_of_households",
        "percentage_of_population",
        "average_household_size",
    }

    def get_aggregated_queryset(self, queryset: QuerySet) -> tuple[QuerySet, dict[str, Expression]]:
        """Use a CTE to weight per-wealth-group totals when a request rolls up wealth groups."""
        group_by_fields = super().get_group_by_fields(queryset)
        if self.wealth_group_group_by_fields.intersection(group_by_fields):
            return super().get_aggregated_queryset(queryset)

        # P-FHH is a subset of P, so it must not be included in rolled-up baseline summaries.
        queryset = queryset.exclude(wealth_group__wealth_group_category__code="P-FHH")
        return self._get_weighted_aggregated_queryset(queryset, group_by_fields)

    def _get_weighted_aggregated_queryset(
        self, queryset: QuerySet, group_by_fields: list[str]
    ) -> tuple[QuerySet, dict[str, Expression]]:
        """Aggregate activities per wealth group, then weight those totals in an outer CTE query."""
        serializer = self.get_serializer()

        # Activity filters can remove a wealth group's activities from an
        # individual strategy/product row. They must not remove that group
        # from the baseline population used as the weighting denominator.
        baseline_ids = queryset.order_by().values("livelihood_zone_baseline").distinct()
        baseline_wealth_groups = WealthGroup.objects.filter(
            livelihood_zone_baseline__in=Subquery(baseline_ids),
            community__isnull=True,
        ).exclude(wealth_group_category__code="P-FHH")
        if wealth_group_ids := self.request.query_params.getlist("wealth_group"):
            baseline_wealth_groups = baseline_wealth_groups.filter(pk__in=wealth_group_ids)
        elif wealth_group_category_ids := self.request.query_params.getlist("wealth_group_category"):
            baseline_wealth_groups = baseline_wealth_groups.filter(wealth_group_category__in=wealth_group_category_ids)
        baseline_weights = CTE(
            WealthGroupQuerySet.with_percentage_of_population(baseline_wealth_groups)
            .values("livelihood_zone_baseline")
            .annotate(
                _household_weight_total=Sum("percentage_of_households"),
                _population_weight_total=Sum("percentage_of_population"),
            ),
            name="baseline_weights",
        )

        # Create an inner aggregation by wealth group.
        inner_group_by_fields = list(dict.fromkeys([*group_by_fields, "wealth_group"]))
        row_aggregates = self.get_aggregates(AggregationScope.ROW)
        slice_aggregates = self.get_aggregates(AggregationScope.SLICE)
        inner_annotations = {
            # django-cte returns a relation rather than the original model. Retain one activity primary key per inner
            # group so the outer query can join back to the annotated activity queryset for response field grouping.
            "_activity_id": Min("pk"),
            # Each group share is constant across its activities. Preserve it once alongside the group totals.
            "_household_weight": Max("percentage_of_households", output_field=FloatField()),
            "_population_weight": Max("percentage_of_population", output_field=FloatField()),
            **row_aggregates,
            **slice_aggregates,
        }

        # Clear the endpoint's default ordering: PostgreSQL otherwise includes order columns in GROUP BY and can split
        # a wealth group's activities into multiple CTE rows.
        wealth_group_totals = CTE(
            queryset.order_by().values(*inner_group_by_fields).annotate(**inner_annotations),
            name="wealth_group_totals",
        )

        # Join each CTE group back to its representative activity. This preserves the original queryset annotations
        # and field names needed by dynamic `fields`, serializer output, calculated filters, and ordering.
        weighted_queryset = wealth_group_totals.join(
            queryset.order_by(),
            pk=wealth_group_totals.col._activity_id,
        )
        weighted_queryset = baseline_weights.join(
            weighted_queryset,
            livelihood_zone_baseline=baseline_weights.col.livelihood_zone_baseline,
        )
        weighted_queryset = weighted_queryset.values(*group_by_fields)
        weighted_aggregates = {}
        for field_name, aggregate in serializer.aggregates.items():
            row_field_name = serializer.get_aggregate_field_name(field_name, aggregate, AggregationScope.ROW)

            # Household-level values are weighted by household share. Percentage-of-kcal indicators represent people,
            # so they use the population share instead.
            weight_name = (
                "_population_weight"
                if field_name
                in {
                    "percentage_kcals",
                    "total_income_as_percentage_kcals",
                }
                else "_household_weight"
            )
            weight_total_name = f"{weight_name}_total"
            weighted_aggregates[row_field_name] = self._get_weighted_average(
                getattr(wealth_group_totals.col, row_field_name),
                getattr(wealth_group_totals.col, weight_name),
                getattr(baseline_weights.col, weight_total_name),
            )
            if slice_aggregates:
                slice_field_name = serializer.get_aggregate_field_name(field_name, aggregate, AggregationScope.SLICE)
                # Slice totals are zero for nonmatching wealth groups, but every wealth group's share contributes to
                # the denominator so the slice remains comparable with the total row aggregate.
                weighted_aggregates[slice_field_name] = self._get_weighted_average(
                    getattr(wealth_group_totals.col, slice_field_name),
                    getattr(wealth_group_totals.col, weight_name),
                    getattr(baseline_weights.col, weight_total_name),
                )

        weighted_queryset = weighted_queryset.annotate(**weighted_aggregates)
        if slice_aggregates:
            # Reuse the generic percentage calculation after the weighted row and slice totals have been produced.
            weighted_queryset = weighted_queryset.annotate(**self.get_percentage_expressions())
        return (
            with_cte(baseline_weights, wealth_group_totals, select=weighted_queryset),
            slice_aggregates,
        )

    @staticmethod
    def _get_weighted_average(value: Expression, weight: Expression, weight_total: Expression) -> Expression:
        """Return a zero-safe average of wealth-group totals weighted by a group-level share."""
        numerator = Sum(value * weight, default=0.0, output_field=FloatField())
        denominator = Max(weight_total, default=0.0, output_field=FloatField())
        return Coalesce(
            ExpressionWrapper(numerator / NullIf(denominator, 0.0), output_field=FloatField()),
            0.0,
            output_field=FloatField(),
        )

    def get_queryset_annotations(self) -> dict[str, F | Expression]:
        """
        AggregatingViewSet requires an annotation for every field in the Serializer that isn't a direct model field.
        """
        language_code = translation.get_language()
        percentage_of_population = WealthGroupQuerySet.with_percentage_of_population(
            WealthGroup.objects.filter(pk=OuterRef("wealth_group_id"))
        ).values("percentage_of_population")

        def translated_field(path):
            """Return a Coalesce expression for a translated field so that we return the English value
            if the translation for the current language is empty."""
            return Coalesce(
                NullIf(
                    F(f"{path}_{language_code}"),
                    Value(""),
                ),
                F(f"{path}_en"),
                output_field=TextField(),
            )

        def country_field():
            """Return an expression for the country name based on ISO name fields, using the
            localized ISO name (e.g. French or Portuguese) when available and falling back to
            the English ISO romanized name if the localized value is empty or not defined."""
            path = {
                "fr": "livelihood_zone_baseline__livelihood_zone__country__iso_fr_name",
                "pt": "livelihood_zone_baseline__livelihood_zone__country__iso_pt_name",
            }.get(language_code)
            if path:
                return Coalesce(
                    NullIf(
                        F(path),
                        Value(""),
                    ),
                    F("livelihood_zone_baseline__livelihood_zone__country__iso_en_ro_name"),
                )
            return F("livelihood_zone_baseline__livelihood_zone__country__iso_en_ro_name")

        return {
            "country": country_field(),
            "source_organization_name": F("livelihood_zone_baseline__source_organization__name"),
            "livelihood_zone": F("livelihood_zone_baseline__livelihood_zone__code"),
            "livelihood_zone_baseline_name": translated_field("livelihood_zone_baseline__name"),
            "reference_year_start_date": F("livelihood_zone_baseline__reference_year_start_date"),
            "reference_year_end_date": F("livelihood_zone_baseline__reference_year_end_date"),
            "valid_from_date": F("livelihood_zone_baseline__valid_from_date"),
            "valid_to_date": F("livelihood_zone_baseline__valid_to_date"),
            "primary_livelihood_system": F("livelihood_zone_baseline__primary_livelihood_system__code"),
            "livelihood_zone_baseline_description": translated_field("livelihood_zone_baseline__description"),
            "wealth_group_category": F("wealth_group__wealth_group_category__code"),
            "wealth_group_category_name": translated_field(
                "wealth_group__wealth_group_category__name",
            ),
            "wealth_group_category_short_name": translated_field(
                "wealth_group__wealth_group_category__short_name",
            ),
            "wealth_group_category_ordering": F("wealth_group__wealth_group_category__ordering"),
            "percentage_of_households": F("wealth_group__percentage_of_households"),
            "percentage_of_population": Subquery(percentage_of_population, output_field=models.FloatField()),
            "average_household_size": F("wealth_group__average_household_size"),
            "currency": F("livelihood_zone_baseline__currency__pk"),
            "population_source": F("livelihood_zone_baseline__population_source"),
            "population_estimate": F("livelihood_zone_baseline__population_estimate"),
            "product": F("livelihood_strategy__product__cpc"),
            "product_common_name": translated_field(
                "livelihood_strategy__product__common_name",
            ),
            "season_name": translated_field("livelihood_strategy__season__name"),
            "season_ordering": F("livelihood_strategy__season__order"),
            "season": F("livelihood_strategy__season__pk"),
            "additional_identifier": F("livelihood_strategy__additional_identifier"),
            "source_organization": F("livelihood_zone_baseline__source_organization__pk"),
            "iso3166a2": F("livelihood_zone_baseline__livelihood_zone__country__iso3166a2"),
        }


MODELS_TO_SEARCH = [
    {
        "app_name": "common",
        "model_name": "ClassifiedProduct",
        "filter": {"key": "product", "label": "Product", "category": "products"},
    },
    {
        "app_name": "metadata",
        "model_name": "LivelihoodSystem",
        "filter": {
            "key": "primary_livelihood_system",
            "label": "Primary Livelihood System",
            "category": "zone_types",
        },
    },
    {
        "app_name": "baseline",
        "model_name": "LivelihoodZone",
        "filter": {"key": "livelihood_zone", "label": "Livelihood zone", "category": "zones"},
    },
    {
        "app_name": "metadata",
        "model_name": "WealthCharacteristic",
        "filter": {"key": "wealth_characteristic", "label": "Items", "category": "items"},
    },
    {
        "app_name": "common",
        "model_name": "Country",
        "filter": {"key": "country", "label": "Country", "category": "countries"},
    },
]


class LivelihoodZoneBaselineFacetedSearchView(APIView):
    """
    Performs a faceted search to find Livelihood Zone Baselines using a specified search term.

    The search applies to multiple related models, filtering results based on the configured
    criteria for each model. For each matching result, it calculates the number of unique
    livelihood zones associated with the filter and includes relevant metadata in the response.
    """

    renderer_classes = [JSONRenderer]
    permission_classes = [AllowAny]

    def _get_baselines(self, baselines_qs):
        # returns a list of baseline dicts with id, name, livelihood_zone__code, reference_year_end_date.
        return [
            {
                "id": baseline.id,
                "name": baseline.name,
                "livelihood_zone__code": baseline.livelihood_zone.code,
                "reference_year_end_date": baseline.reference_year_end_date,
            }
            for baseline in baselines_qs.select_related("livelihood_zone").order_by(
                "livelihood_zone_id", "reference_year_end_date"
            )
        ]

    def _search_model(self, ModelClass, search_term):
        """
        Multi-word AND search against a model that uses SearchQueryMixin.
        """
        terms = (search_term or "").strip().split()
        if not terms:
            return ModelClass.objects.none()
        qs = ModelClass.objects.search(terms[0])
        for term in terms[1:]:
            qs = qs.search(term)
        return qs

    def _search_products(self, search_term):
        # Search products using icontains for broader matching than the default iexact search.
        terms = (search_term or "").strip().split()
        if not terms:
            return ClassifiedProduct.objects.none()
        qs = ClassifiedProduct.objects.all()
        for term in terms:
            q_object = Q()
            for field in [*translation_fields("description"), *translation_fields("common_name")]:
                q_object |= Q(**{f"{field}__icontains": term})
            q_object |= Q(cpc__istartswith=term)
            q_object |= Q(aliases__contains=[term.lower()])
            q_object |= Q(scientific_name__icontains=term)
            qs = qs.filter(q_object)
        return qs.distinct()

    def _search_zones(self, search_term):
        # Multi-word AND search for LivelihoodZone, extended to include country name so that
        # a term like "mali ml01" finds zones where "mali" matches the country and "ml01"
        # Zone codes are prefix-matched so that "ML05" also finds variants like "ML05-BAN"
        terms = (search_term or "").strip().split()
        if not terms:
            return LivelihoodZone.objects.none()
        qs = LivelihoodZone.objects.all()
        for term in terms:
            q_object = (
                Q(code__istartswith=term)
                | Q(alternate_code__istartswith=term)
                | Q(country__iso3166a2__iexact=term)
                | Q(country__iso3166a3__iexact=term)
                | Q(country__name__icontains=term)
                | Q(country__iso_en_name__icontains=term)
                | Q(country__iso_en_proper__icontains=term)
                | Q(country__iso_en_ro_name__icontains=term)
                | Q(country__iso_en_ro_proper__icontains=term)
                | Q(country__iso_fr_name__icontains=term)
                | Q(country__iso_fr_proper__icontains=term)
                | Q(country__iso_es_name__icontains=term)
            )
            for field in translation_fields("name"):
                q_object |= Q(**{f"{field}__icontains": term})
            for field in translation_fields("description"):
                q_object |= Q(**{f"{field}__icontains": term})
            qs = qs.filter(q_object)
        return qs.distinct()

    def _batch_baselines_for_results(self, model_name, search_results):
        """
        Return a mapping of search-result pk → list of LivelihoodZoneBaseline objects.
        """
        if model_name == "ClassifiedProduct":
            rows = list(
                LivelihoodStrategy.objects.filter(product__in=search_results)
                .values("product_id", "livelihood_zone_baseline_id")
                .distinct()
            )
            baseline_ids = {r["livelihood_zone_baseline_id"] for r in rows}
            baselines_by_id = {
                b.id: b
                for b in LivelihoodZoneBaseline.objects.for_user(self.request.user)
                .filter(id__in=baseline_ids)
                .select_related("livelihood_zone")
            }
            result = defaultdict(list)
            seen = defaultdict(set)
            for row in rows:
                pid, bid = row["product_id"], row["livelihood_zone_baseline_id"]
                if bid not in seen[pid] and bid in baselines_by_id:
                    seen[pid].add(bid)
                    result[pid].append(baselines_by_id[bid])
            return result

        if model_name == "LivelihoodSystem":
            result = defaultdict(list)
            for b in (
                LivelihoodZoneBaseline.objects.for_user(self.request.user)
                .filter(primary_livelihood_system__in=search_results)
                .select_related("livelihood_zone")
            ):
                result[b.primary_livelihood_system_id].append(b)
            return result

        if model_name == "LivelihoodZone":
            result = defaultdict(list)
            for b in (
                LivelihoodZoneBaseline.objects.for_user(self.request.user)
                .filter(livelihood_zone__in=search_results)
                .select_related("livelihood_zone")
            ):
                result[b.livelihood_zone_id].append(b)
            return result

        if model_name == "WealthCharacteristic":
            rows = list(
                WealthGroupCharacteristicValue.objects.filter(wealth_characteristic__in=search_results)
                .values("wealth_characteristic_id", "wealth_group__livelihood_zone_baseline_id")
                .distinct()
            )
            baseline_ids = {r["wealth_group__livelihood_zone_baseline_id"] for r in rows}
            baselines_by_id = {
                b.id: b
                for b in LivelihoodZoneBaseline.objects.for_user(self.request.user)
                .filter(id__in=baseline_ids)
                .select_related("livelihood_zone")
            }
            result = defaultdict(list)
            seen = defaultdict(set)
            for row in rows:
                cid, bid = row["wealth_characteristic_id"], row["wealth_group__livelihood_zone_baseline_id"]
                if bid not in seen[cid] and bid in baselines_by_id:
                    seen[cid].add(bid)
                    result[cid].append(baselines_by_id[bid])
            return result

        if model_name == "Country":
            result = defaultdict(list)
            for b in (
                LivelihoodZoneBaseline.objects.for_user(self.request.user)
                .filter(livelihood_zone__country__in=search_results)
                .select_related("livelihood_zone")
                .annotate(country_pk=F("livelihood_zone__country_id"))
            ):
                result[b.country_pk].append(b)
            return result

        return {}

    def _baseline_obj_to_dict(self, baseline):
        return {
            "id": baseline.id,
            "name": baseline.name,
            "livelihood_zone__code": baseline.livelihood_zone.code,
            "reference_year_end_date": baseline.reference_year_end_date,
        }

    @extend_schema(
        parameters=[
            OpenApiParameter(
                name=api_settings.SEARCH_PARAM,
                type=OpenApiTypes.STR,
                location=OpenApiParameter.QUERY,
                description="Search term matched against Livelihood Zones, Countries, Products, Livelihood "
                "Systems, Wealth Characteristics and Livelihood Strategy Types.",
            ),
            OpenApiParameter(
                name="language",
                type=OpenApiTypes.STR,
                location=OpenApiParameter.QUERY,
                description="Language code used to translate labels in the response, e.g. `pt`. Defaults to `en`.",
                default="en",
            ),
        ],
        responses=OpenApiResponse(
            response=OpenApiTypes.OBJECT,
            description="A dict keyed by filter category (e.g. `country`, `product`, `livelihood_strategy_types`). "
            "Each value is a list of matching filters, each containing `filter`, `filter_label`, `value_label`, "
            "`value`, `count` and the matching `livelihood_zone_baselines`.",
        ),
    )
    def get(self, request, format=None):
        """
        Return a faceted set of matching filters
        """
        results = {}
        search_term = request.query_params.get(settings.REST_FRAMEWORK["SEARCH_PARAM"], "")
        language = request.query_params.get("language", "en")

        if search_term:
            for model_entry in MODELS_TO_SEARCH:
                app_name = model_entry["app_name"]
                model_name = model_entry["model_name"]
                filter_key = model_entry["filter"]["key"]
                filter_label = model_entry["filter"]["label"]
                filter_category = model_entry["filter"]["category"]
                ModelClass = apps.get_model(app_name, model_name)
                if model_name == "ClassifiedProduct":
                    search_per_model = self._search_products(search_term)
                elif model_name == "LivelihoodZone":
                    search_per_model = self._search_zones(search_term)
                else:
                    search_per_model = self._search_model(ModelClass, search_term)
                results[filter_category] = []
                search_per_model = list(search_per_model)
                if not search_per_model:
                    continue
                # Fetch all baseline relationships in bulk
                pk_to_baselines = self._batch_baselines_for_results(model_name, search_per_model)

                with override(language):
                    for search_result in search_per_model:
                        baseline_objs = pk_to_baselines.get(search_result.pk, [])
                        if not baseline_objs:
                            continue
                        if model_name == "ClassifiedProduct":
                            value_label, value = search_result.common_name, search_result.pk
                        elif model_name == "LivelihoodSystem":
                            value_label, value = search_result.description, search_result.pk
                        elif model_name == "LivelihoodZone":
                            value_label, value = search_result.name, search_result.pk
                        elif model_name == "WealthCharacteristic":
                            value_label, value = search_result.description, search_result.pk
                        elif model_name == "Country":
                            value_label, value = search_result.iso_en_name, search_result.pk
                        baselines = [self._baseline_obj_to_dict(b) for b in baseline_objs]
                        results[filter_category].append(
                            {
                                "filter": filter_key,
                                "filter_label": filter_label,
                                "value_label": value_label,
                                "value": value,
                                "count": len(baselines),
                                "livelihood_zone_baselines": baselines,
                            }
                        )

            # Search livelihood strategy types (not a model query)
            results["livelihood_strategy_types"] = []
            search_lower = search_term.lower()
            # Collect English labels for term matching outside language context
            english_labels = {}
            with override("en"):
                for strategy_type in LivelihoodStrategyType:
                    english_labels[strategy_type.value] = str(strategy_type.label).lower()

            # Identify all matching strategy types and their translated labels in one pass
            matching_strategy_types = []
            with override(language):
                for strategy_type in LivelihoodStrategyType:
                    translated_label = str(strategy_type.label)
                    if (
                        search_lower in strategy_type.value.lower()
                        or search_lower in english_labels[strategy_type.value]
                        or search_lower in translated_label.lower()
                    ):
                        matching_strategy_types.append((strategy_type, translated_label))

            if matching_strategy_types:
                # Fetch all strategy→baseline links for all matching types in a single query
                matching_values = [st.value for st, _ in matching_strategy_types]
                rows = list(
                    LivelihoodStrategy.objects.filter(strategy_type__in=matching_values)
                    .values("strategy_type", "livelihood_zone_baseline_id")
                    .distinct()
                )
                baseline_ids = {r["livelihood_zone_baseline_id"] for r in rows}
                baselines_by_id = {
                    b.id: b
                    for b in LivelihoodZoneBaseline.objects.for_user(self.request.user)
                    .filter(id__in=baseline_ids)
                    .select_related("livelihood_zone")
                }
                type_to_baseline_ids = defaultdict(set)
                for row in rows:
                    type_to_baseline_ids[row["strategy_type"]].add(row["livelihood_zone_baseline_id"])

                with override(language):
                    for strategy_type, translated_label in matching_strategy_types:
                        baseline_objs = [
                            baselines_by_id[bid]
                            for bid in type_to_baseline_ids.get(strategy_type.value, set())
                            if bid in baselines_by_id
                        ]
                        if not baseline_objs:
                            continue
                        baselines = [self._baseline_obj_to_dict(b) for b in baseline_objs]
                        results["livelihood_strategy_types"].append(
                            {
                                "filter": "strategy_type",
                                "filter_label": "Livelihood Strategy Type",
                                "value_label": translated_label,
                                "value": strategy_type.value,
                                "count": len(baselines),
                                "livelihood_zone_baselines": baselines,
                            }
                        )

        return Response(results)
