import os

from django.conf import settings
from django.conf.urls.i18n import i18n_patterns
from django.contrib import admin
from django.templatetags.static import static as template_static
from django.urls import include, path, re_path
from django.views.decorators.cache import cache_page
from django.views.decorators.http import etag
from django.views.generic.base import RedirectView, TemplateView
from django.views.i18n import JavaScriptCatalog
from drf_spectacular.views import (
    SpectacularAPIView,
    SpectacularRedocView,
    SpectacularSwaggerView,
)
from rest_framework import routers

from baseline.autocomplete import (
    CommunityAutocomplete,
    LivelihoodStrategyAutocomplete,
    LivelihoodZoneAutocomplete,
    LivelihoodZoneBaselineAutocomplete,
    WealthGroupAutocomplete,
)
from baseline.views import serve_database_file
from baseline.viewsets import (
    BaselineLivelihoodActivityViewSet,
    BaselineSeasonalActivityOccurrenceViewSet,
    BaselineWealthGroupCharacteristicValueViewSet,
    BaselineWealthGroupViewSet,
    ButterProductionViewSet,
    CommunityCropProductionViewSet,
    CommunityLivestockViewSet,
    CommunityViewSet,
    CommunityWealthGroupCharacteristicValueViewSet,
    CommunityWealthGroupViewSet,
    CopingStrategyViewSet,
    CropProductionViewSet,
    EventViewSet,
    ExpandabilityFactorViewSet,
    FishingViewSet,
    FoodPurchaseViewSet,
    HazardViewSet,
    HuntingViewSet,
    KeyParameterViewSet,
    LivelihoodActivitySummaryViewSet,
    LivelihoodActivityViewSet,
    LivelihoodProductCategoryViewSet,
    LivelihoodStrategyViewSet,
    LivelihoodZoneBaselineFacetedSearchView,
    LivelihoodZoneBaselineViewSet,
    LivelihoodZoneViewSet,
    LivestockSaleViewSet,
    MarketPriceViewSet,
    MeatProductionViewSet,
    MilkProductionViewSet,
    OtherCashIncomeViewSet,
    OtherLivestockProductionViewSet,
    OtherPurchaseViewSet,
    PaymentInKindViewSet,
    ReliefGiftOtherViewSet,
    ResponseLivelihoodActivityViewSet,
    SeasonalActivityOccurrenceViewSet,
    SeasonalActivityViewSet,
    SeasonalProductionPerformanceViewSet,
    SourceOrganizationViewSet,
    ThresholdComponentViewSet,
    WealthGroupCharacteristicValueViewSet,
    WealthGroupViewSet,
    WildFoodGatheringViewSet,
)
from common.views import AssetDownloadView, BaselineExplorerProxyView, DagsterProxyView
from common.viewsets import (
    ClassifiedProductViewSet,
    CountryViewSet,
    CurrencyViewSet,
    UnitOfMeasureViewSet,
    UserProfileViewSet,
    UserViewSet,
)
from metadata.viewsets import (
    HazardCategoryViewSet,
    LivelihoodSystemViewSet,
    SeasonalActivityTypeViewSet,
    SeasonViewSet,
    WealthCharacteristicViewSet,
    WealthGroupCategoryViewSet,
)


class APIHomeView(routers.APIRootView):
    """
    Root view for the REST API, listing the available endpoints.
    """

    name = "API Home"
    description = (
        "This REST API can be used to access data stored in the Livelihoods Explorer Database, "
        "according to the user’s permissions."
    )


router = routers.DefaultRouter()
router.APIRootView = APIHomeView

# Common
router.register(r"country", CountryViewSet)
router.register(r"currency", CurrencyViewSet)
router.register(r"unitofmeasure", UnitOfMeasureViewSet)
router.register(r"classifiedproduct", ClassifiedProductViewSet)
router.register(r"user", UserViewSet)
router.register(r"userprofile", UserProfileViewSet)

# Metadata
router.register(r"livelihoodsystem", LivelihoodSystemViewSet)
router.register(r"wealthcharacteristic", WealthCharacteristicViewSet)
router.register(r"wealthgroupcategory", WealthGroupCategoryViewSet)
router.register(r"seasonalactivitytype", SeasonalActivityTypeViewSet)
router.register(r"hazardcategory", HazardCategoryViewSet)
router.register(r"season", SeasonViewSet)

# Baseline
router.register(r"sourceorganization", SourceOrganizationViewSet)
router.register(r"livelihoodzone", LivelihoodZoneViewSet)
router.register(r"livelihoodzonebaseline", LivelihoodZoneBaselineViewSet)
router.register(r"livelihoodactivitysummary", LivelihoodActivitySummaryViewSet, "livelihoodactivitysummary")
router.register(r"livelihoodproductcategory", LivelihoodProductCategoryViewSet)
router.register(r"thresholdcomponent", ThresholdComponentViewSet, "thresholdcomponent")
router.register(r"community", CommunityViewSet)
router.register(r"wealthgroup", WealthGroupViewSet)
router.register(r"baselinewealthgroup", BaselineWealthGroupViewSet)
router.register(r"communitywealthgroup", CommunityWealthGroupViewSet)
router.register(r"wealthgroupcharacteristicvalue", WealthGroupCharacteristicValueViewSet)
router.register(
    r"baselinewealthgroupcharacteristicvalue",
    BaselineWealthGroupCharacteristicValueViewSet,
    "baselinewealthgroupcharacteristicvalue",
)
router.register(
    r"communitywealthgroupcharacteristicvalue",
    CommunityWealthGroupCharacteristicValueViewSet,
    "communitywealthgroupcharacteristicvalue",
)
router.register(r"livelihoodstrategy", LivelihoodStrategyViewSet)
router.register(r"keyparameter", KeyParameterViewSet)
router.register(r"livelihoodactivity", LivelihoodActivityViewSet)
router.register(r"baselinelivelihoodactivity", BaselineLivelihoodActivityViewSet)
router.register(r"responselivelihoodactivity", ResponseLivelihoodActivityViewSet)
router.register(r"milkproduction", MilkProductionViewSet)
router.register(r"butterproduction", ButterProductionViewSet)
router.register(r"meatproduction", MeatProductionViewSet)
router.register(r"livestocksale", LivestockSaleViewSet)
router.register(r"otherlivestockproduction", OtherLivestockProductionViewSet)
router.register(r"cropproduction", CropProductionViewSet)
router.register(r"foodpurchase", FoodPurchaseViewSet)
router.register(r"paymentinkind", PaymentInKindViewSet)
router.register(r"relief", ReliefGiftOtherViewSet)
router.register(r"fishing", FishingViewSet)
router.register(r"hunting", HuntingViewSet)
router.register(r"wildfoodgathering", WildFoodGatheringViewSet)
router.register(r"othercashincome", OtherCashIncomeViewSet)
router.register(r"otherpurchase", OtherPurchaseViewSet)
router.register(r"seasonalactivity", SeasonalActivityViewSet)
router.register(r"seasonalactivityoccurrence", SeasonalActivityOccurrenceViewSet)
router.register(
    r"baselineseasonalactivityoccurrence",
    BaselineSeasonalActivityOccurrenceViewSet,
    "baselineseasonalactivityoccurrence",
)
router.register(r"communitycropproduction", CommunityCropProductionViewSet)
router.register(r"communitylivestock", CommunityLivestockViewSet)
router.register(r"marketprice", MarketPriceViewSet)
router.register(r"seasonalproductionperformance", SeasonalProductionPerformanceViewSet)
router.register(r"hazard", HazardViewSet)
router.register(r"event", EventViewSet)
router.register(r"expandabilityfactor", ExpandabilityFactorViewSet)
router.register(r"copingstrategy", CopingStrategyViewSet)


class FaviconView(RedirectView):
    """
    Serve favicon.ico at the site root.
    Some tooling requests /favicon.ico directly at the root path rather than reading the <link> tag.
    """

    permanent = False

    def get_redirect_url(self, *args, **kwargs):
        return template_static(path=settings.HEA_FAVICON_PATH)


urlpatterns = [
    ########## LOCALE INDEPENDENT PATHS go here. ##########
    path("favicon.ico", FaviconView.as_view(), name="favicon"),
    path(
        "robots.txt",
        TemplateView.as_view(template_name="robots.txt", content_type="text/plain"),
        name="robots",
    ),
    path("autocomplete/wealthgroup/", WealthGroupAutocomplete.as_view(), name="wealthgroup-autocomplete"),
    path("autocomplete/community/", CommunityAutocomplete.as_view(), name="community-autocomplete"),
    path("autocomplete/livelihoodzone/", LivelihoodZoneAutocomplete.as_view(), name="livelihoodzone-autocomplete"),
    path(
        "autocomplete/livelihoodzonebaseline/",
        LivelihoodZoneBaselineAutocomplete.as_view(),
        name="livelihoodzonebaseline-autocomplete",
    ),
    path(
        "autocomplete/livelihoodstrategy/",
        LivelihoodStrategyAutocomplete.as_view(),
        name="livelihoodstrategy-autocomplete",
    ),
    # Database Files, served only to users who may see the file's baseline. Replaces binary_database_files.urls,
    # keeping its URL name, which DATABASE_FILES_URL_METHOD uses to build the file URLs.
    re_path(r"^files/(?P<name>.+)$", serve_database_file, name="database_file"),
    # API
    path("api/", include(router.urls)),
    path("api-auth/", include("rest_framework.urls", namespace="rest_framework")),
    # OpenAPI 3.0 schema
    path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
    # Self-hosted API UI:
    path("api/schema/swagger-ui/", SpectacularSwaggerView.as_view(url_name="schema"), name="swagger-ui"),
    path("api/schema/redoc/", SpectacularRedocView.as_view(url_name="schema"), name="redoc"),
    # Provides il8n/set_language to change Django language:
    path("i18n/", include("django.conf.urls.i18n")),
]

urlpatterns += [
    path(
        "api/livelihoodzonebaselinefacetedsearch/",
        LivelihoodZoneBaselineFacetedSearchView.as_view(),
        name="livelihood-zone-baseline-faceted-search",
    ),
    re_path(os.environ.get("DAGSTER_WEBSERVER_PREFIX", "pipelines") + r"/(?P<path>.*)", DagsterProxyView.as_view()),
    path("assetdownload/<str:asset_name>/", AssetDownloadView.as_view(), name="asset_download"),
    path(
        "assetdownload/<str:asset_name>/<str:partition_name>/",
        AssetDownloadView.as_view(),
        name="asset_download_partitioned",
    ),
    # Baseline Explorer React GUI using Django rev proxy to serve a cloudfront distro
    path("explorer/<path:path>", BaselineExplorerProxyView.as_view(), name="baseline_explorer"),
    # The URL pattern below does not capture any path parameter from the URL. But django-revproxy views
    # require a path argument. We manually pass a default: {"path": ""}.
    path("explorer/", BaselineExplorerProxyView.as_view(), {"path": ""}, name="baseline_explorer"),
]


# Django's solution for translating JavaScript apps
# Provides gettext translation functionality for Javascript clients (and ngettext, pgettext, iterpolate, etc.)
# See: https://docs.djangoproject.com/en/4.2/topics/i18n/translation/#using-the-javascript-translation-catalog
javascript_catalog_view = JavaScriptCatalog.as_view()
if not settings.DEBUG:
    # In production, wrap the catalog view in conditional get and cache_page decorators
    # cache_page needs to be the outer decorator because it sets the cache-control header,
    # which is required on the 304 response from the etag decorator.
    # This order is only valid because the cache_page key_prefix and the ETag both come from APP_VERSION, so the cached
    # response always matches the current ETag. cache_page returns a cached response before the etag decorator checks
    # it, so if the ETag could change without the cache key changing, stale responses would be served. For views where
    # they don't match, put cache_control() above condition() instead, as LivelihoodZoneBaselineViewSet.list() does.
    javascript_catalog_view = cache_page(
        60 * 60 * 24 * 30, cache="default", key_prefix=f"jsi18n-{settings.APP_VERSION}"
    )(etag(lambda request, *args, **kwargs: settings.APP_VERSION)(javascript_catalog_view))

urlpatterns += i18n_patterns(
    ########## LOCALE DEPENDENT PATHS go here. ##########
    path("viz/", include("viz.urls")),
    path(
        "jsi18n/",
        javascript_catalog_view,
        name="javascript-catalog",
    ),
    path("admin/doc/", include("django.contrib.admindocs.urls")),
    path("admin/", admin.site.urls),
)

if settings.DEBUG and "debug_toolbar" in settings.INSTALLED_APPS:
    urlpatterns += [path("__debug__/", include("debug_toolbar.urls"))]
