import calendar
import datetime

from django.db.models import Case, F, FloatField, Sum, Value, When
from django.db.models.functions import Coalesce
from rest_framework import serializers
from rest_framework_gis.fields import GeometryField
from rest_framework_gis.serializers import GeoFeatureModelSerializer

from common.fields import translation_fields
from common.serializers import AggregatingSerializer
from metadata.models import LivelihoodStrategyType, WealthGroupCategory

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
    WildFoodGathering,
)


class SourceOrganizationSerializer(serializers.ModelSerializer):
    class Meta:
        model = SourceOrganization
        fields = [
            "id",
            "name",
            "full_name",
            "description",
        ]


class LivelihoodZoneSerializer(serializers.ModelSerializer):
    class Meta:
        model = LivelihoodZone
        fields = (
            "code",
            "alternate_code",
            "name",
            "description",
            "country",
            "country_name",
        )

    country_name = serializers.CharField(source="country.iso_en_ro_name", read_only=True)


class LivelihoodZoneBaselineSerializer(serializers.ModelSerializer):
    annual_kcals_cost = serializers.FloatField(read_only=True)
    baseline_average_household_size = serializers.FloatField(read_only=True)
    poor_average_household_size = serializers.FloatField(read_only=True)
    livelihood_zone_name = serializers.CharField(source="livelihood_zone.name", read_only=True)
    source_organization_name = serializers.CharField(source="source_organization.full_name", read_only=True)
    livelihood_zone_country = serializers.CharField(source="livelihood_zone.country.pk", read_only=True)
    livelihood_zone_country_name = serializers.CharField(source="livelihood_zone.country.name", read_only=True)
    bss_language = serializers.SerializerMethodField()

    def get_bss_language(self, obj):
        return obj.get_bss_language_display()

    class Meta:
        model = LivelihoodZoneBaseline
        fields = (
            "id",
            "name",
            "description",
            "source_organization",
            "source_organization_name",
            "livelihood_zone",
            "livelihood_zone_name",
            "livelihood_zone_country",
            "livelihood_zone_country_name",
            "primary_livelihood_system",
            "bss_language",
            "bss_content_hash",
            "bss_uploaded_datetime",
            "currency",
            *translation_fields("profile_report"),
            "reference_year_start_date",
            "reference_year_end_date",
            "valid_from_date",
            "valid_to_date",
            "population_source",
            "population_estimate",
            "baseline_average_household_size",
            "poor_average_household_size",
            "annual_kcals_cost",
        )


class LivelihoodZoneBaselineGeoSerializer(GeoFeatureModelSerializer):
    # Serve the simplified geography for display, falling back to the full geography (the `display_geography`
    # annotation from LivelihoodZoneBaselineViewSet.get_queryset), rounded to 5 decimal places (~1 m), which
    # roughly halves the size of the response.
    geography = GeometryField(source="display_geography", precision=5, read_only=True)
    annual_kcals_cost = serializers.FloatField(read_only=True)
    baseline_average_household_size = serializers.FloatField(read_only=True)
    poor_average_household_size = serializers.FloatField(read_only=True)
    livelihood_zone_name = serializers.CharField(source="livelihood_zone.name", read_only=True)
    source_organization_name = serializers.CharField(source="source_organization.full_name", read_only=True)
    livelihood_zone_country = serializers.CharField(source="livelihood_zone.country.pk", read_only=True)
    livelihood_zone_country_name = serializers.CharField(source="livelihood_zone.country.name", read_only=True)
    bss_language = serializers.SerializerMethodField()

    def get_bss_language(self, obj):
        return obj.get_bss_language_display()

    class Meta:
        model = LivelihoodZoneBaseline
        fields = (
            "id",
            "name",
            "description",
            "source_organization",
            "source_organization_name",
            "livelihood_zone",
            "livelihood_zone_name",
            "livelihood_zone_country",
            "livelihood_zone_country_name",
            "geography",
            "primary_livelihood_system",
            "bss_language",
            "bss_content_hash",
            "bss_uploaded_datetime",
            "currency",
            *translation_fields("profile_report"),
            "reference_year_start_date",
            "reference_year_end_date",
            "valid_from_date",
            "valid_to_date",
            "population_source",
            "population_estimate",
            "baseline_average_household_size",
            "poor_average_household_size",
            "annual_kcals_cost",
        )
        geo_field = "geography"
        auto_bbox = True


class LivelihoodProductCategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = LivelihoodProductCategory
        fields = [
            "id",
            "source_organization",
            "source_organization_name",
            "baseline_livelihood_activity",
            "livelihood_zone",
            "livelihood_zone_baseline_label",
            "livelihood_zone_name",
            "livelihood_zone_country",
            "livelihood_zone_country_name",
            "wealth_group_category",
            "wealth_group_category_name",
            "wealth_group_category_short_name",
            "strategy_type",
            "basket",
            "basket_name",
            "product",
            "product_common_name",
            "product_description",
            "season",
            "season_name",
            "additional_identifier",
            "livelihood_strategy",
            "percentage_allocation_to_basket",
            "activity_percentage_kcals",
            "activity_expenditure",
            "allocated_percentage_kcals",
            "allocated_expenditure",
            "allocated_expenditure_as_percentage_kcals",
            "basket_percentage_kcals",
        ]

    source_organization = serializers.CharField(
        source="baseline_livelihood_activity.livelihood_zone_baseline.source_organization.pk", read_only=True
    )
    livelihood_strategy = serializers.IntegerField(
        source="baseline_livelihood_activity.livelihood_strategy_id", read_only=True
    )
    # Annotations from LivelihoodProductCategoryQuerySet.with_basket_contribution()
    activity_percentage_kcals = serializers.FloatField(read_only=True, allow_null=True)
    activity_expenditure = serializers.FloatField(read_only=True, allow_null=True)
    allocated_percentage_kcals = serializers.FloatField(read_only=True, allow_null=True)
    allocated_expenditure = serializers.FloatField(read_only=True, allow_null=True)
    allocated_expenditure_as_percentage_kcals = serializers.FloatField(read_only=True, allow_null=True)
    basket_percentage_kcals = serializers.FloatField(read_only=True, allow_null=True)

    source_organization_name = serializers.CharField(
        source="baseline_livelihood_activity.livelihood_zone_baseline.source_organization.name", read_only=True
    )
    livelihood_zone_baseline_label = serializers.SerializerMethodField()

    def get_livelihood_zone_baseline_label(self, obj):
        return str(obj.baseline_livelihood_activity.livelihood_zone_baseline)

    product = serializers.SerializerMethodField()

    def get_product(self, obj):
        return str(obj.baseline_livelihood_activity.livelihood_strategy.product)

    product_description = serializers.CharField(
        source="baseline_livelihood_activity.livelihood_strategy.product.description", read_only=True
    )
    product_common_name = serializers.CharField(
        source="baseline_livelihood_activity.livelihood_strategy.product.common_name", read_only=True
    )
    livelihood_zone_name = serializers.CharField(
        source="baseline_livelihood_activity.livelihood_zone_baseline.livelihood_zone.name", read_only=True
    )
    livelihood_zone = serializers.CharField(
        source="baseline_livelihood_activity.livelihood_zone_baseline.livelihood_zone.pk", read_only=True
    )
    source_organization_name = serializers.CharField(
        source="baseline_livelihood_activity.livelihood_zone_baseline.source_organization.name", read_only=True
    )
    livelihood_zone_country = serializers.CharField(
        source="baseline_livelihood_activity.livelihood_zone_baseline.livelihood_zone.country.pk", read_only=True
    )
    livelihood_zone_country_name = serializers.CharField(
        source="baseline_livelihood_activity.livelihood_zone_baseline.livelihood_zone.country.name", read_only=True
    )
    wealth_group_category = serializers.CharField(
        source="baseline_livelihood_activity.wealth_group.wealth_group_category.pk", read_only=True
    )
    wealth_group_category_name = serializers.CharField(
        source="baseline_livelihood_activity.wealth_group.wealth_group_category.name", read_only=True
    )
    wealth_group_category_short_name = serializers.CharField(
        source="baseline_livelihood_activity.wealth_group.wealth_group_category.short_name", read_only=True
    )
    strategy_type = serializers.CharField(
        source="baseline_livelihood_activity.livelihood_strategy.strategy_type", read_only=True
    )
    season = serializers.CharField(source="baseline_livelihood_activity.livelihood_strategy.season.pk", read_only=True)
    season_name = serializers.CharField(
        source="baseline_livelihood_activity.livelihood_strategy.season.name", read_only=True
    )
    additional_identifier = serializers.CharField(
        source="baseline_livelihood_activity.livelihood_strategy.additional_identifier", read_only=True
    )
    basket_name = serializers.SerializerMethodField()

    def get_basket_name(self, obj):
        return obj.get_basket_display()


class ThresholdComponentSerializer(LivelihoodProductCategorySerializer):
    """
    Serializer for the components of the Survival and Livelihoods Protection Thresholds for a Wealth Group.

    Each component is a Livelihood Product Category and the Baseline Wealth Group whose Thresholds it contributes
    to. The `wealth_group` fields describe the Wealth Group for the Threshold, and the `source_wealth_group` fields
    describe the Wealth Group that the Livelihood Product Category is defined for. They are different when
    `is_inherited` is True, because the Wealth Group inherits the Livelihood Product Category from the Poor
    Wealth Group.

    Requires a queryset from `LivelihoodProductCategoryQuerySet.for_threshold_wealth_groups()`.
    """

    class Meta:
        model = LivelihoodProductCategory
        fields = [
            "livelihood_product_category",
            "source_organization",
            "source_organization_name",
            "livelihood_zone_baseline",
            "livelihood_zone_baseline_label",
            "livelihood_zone",
            "livelihood_zone_name",
            "livelihood_zone_country",
            "livelihood_zone_country_name",
            "wealth_group",
            "wealth_group_category",
            "wealth_group_category_name",
            "wealth_group_category_short_name",
            "source_wealth_group",
            "source_wealth_group_category",
            "source_wealth_group_category_name",
            "source_wealth_group_category_short_name",
            "is_inherited",
            "baseline_livelihood_activity",
            "livelihood_strategy",
            "strategy_type",
            "product",
            "product_common_name",
            "product_description",
            "season",
            "season_name",
            "additional_identifier",
            "basket",
            "basket_name",
            "percentage_allocation_to_basket",
            "activity_percentage_kcals",
            "activity_expenditure",
            "allocated_percentage_kcals",
            "allocated_expenditure",
            "allocated_expenditure_as_percentage_kcals",
            "basket_percentage_kcals",
        ]

    livelihood_product_category = serializers.IntegerField(source="pk", read_only=True)
    livelihood_zone_baseline = serializers.IntegerField(
        source="baseline_livelihood_activity.livelihood_zone_baseline_id", read_only=True
    )
    # The Wealth Group for the Threshold, from LivelihoodProductCategoryQuerySet.for_threshold_wealth_groups()
    wealth_group = serializers.IntegerField(source="threshold_wealth_group", read_only=True)
    wealth_group_category = serializers.CharField(source="threshold_wealth_group_category", read_only=True)
    wealth_group_category_name = serializers.SerializerMethodField()
    wealth_group_category_short_name = serializers.SerializerMethodField()
    # The Wealth Group that the Livelihood Product Category is defined for
    source_wealth_group = serializers.IntegerField(
        source="baseline_livelihood_activity.wealth_group_id", read_only=True
    )
    source_wealth_group_category = serializers.CharField(
        source="baseline_livelihood_activity.wealth_group.wealth_group_category.pk", read_only=True
    )
    source_wealth_group_category_name = serializers.CharField(
        source="baseline_livelihood_activity.wealth_group.wealth_group_category.name", read_only=True
    )
    source_wealth_group_category_short_name = serializers.CharField(
        source="baseline_livelihood_activity.wealth_group.wealth_group_category.short_name", read_only=True
    )
    is_inherited = serializers.BooleanField(read_only=True)

    def _get_wealth_group_category(self, obj) -> WealthGroupCategory | None:
        """
        Return the Wealth Group Category for the Threshold.

        The categories are cached on the serializer so that they are only fetched once for a list of objects.
        """
        if not hasattr(self, "_wealth_group_categories"):
            self._wealth_group_categories = {category.pk: category for category in WealthGroupCategory.objects.all()}
        return self._wealth_group_categories.get(obj.threshold_wealth_group_category)

    def get_wealth_group_category_name(self, obj) -> str | None:
        """
        Return the translated name of the Wealth Group Category for the Threshold.
        """
        wealth_group_category = self._get_wealth_group_category(obj)
        return wealth_group_category.name if wealth_group_category else None

    def get_wealth_group_category_short_name(self, obj) -> str | None:
        """
        Return the translated short name of the Wealth Group Category for the Threshold.
        """
        wealth_group_category = self._get_wealth_group_category(obj)
        return wealth_group_category.short_name if wealth_group_category else None


class CommunitySerializer(serializers.ModelSerializer):
    class Meta:
        model = Community
        fields = [
            "id",
            "code",
            "name",
            "full_name",
            "source_organization",
            "source_organization_name",
            "livelihood_zone_baseline",
            "livelihood_zone_baseline_label",
            "livelihood_zone",
            "livelihood_zone_name",
            "livelihood_zone_country_code",
            "livelihood_zone_country_name",
            "geography",
            "aliases",
        ]

    livelihood_zone_baseline_label = serializers.SerializerMethodField()

    def get_livelihood_zone_baseline_label(self, obj):
        return str(obj.livelihood_zone_baseline)

    livelihood_zone_name = serializers.CharField(
        source="livelihood_zone_baseline.livelihood_zone.name", read_only=True
    )
    livelihood_zone = serializers.CharField(source="livelihood_zone_baseline.livelihood_zone.pk", read_only=True)
    livelihood_zone_country_code = serializers.CharField(
        source="livelihood_zone_baseline.livelihood_zone.country.pk", read_only=True
    )
    livelihood_zone_country_name = serializers.CharField(
        source="livelihood_zone_baseline.livelihood_zone.country.name", read_only=True
    )
    source_organization = serializers.IntegerField(
        source="livelihood_zone_baseline.source_organization.pk", read_only=True
    )
    source_organization_name = serializers.CharField(
        source="livelihood_zone_baseline.source_organization.name", read_only=True
    )


class WealthGroupSerializer(serializers.ModelSerializer):
    class Meta:
        model = WealthGroup
        fields = [
            "id",
            "source_organization",
            "source_organization_name",
            "livelihood_zone_baseline",
            "livelihood_zone_baseline_label",
            "livelihood_zone",
            "livelihood_zone_name",
            "livelihood_zone_country_code",
            "livelihood_zone_country_name",
            "community",
            "community_name",
            "community_full_name",
            "wealth_group_category",
            "wealth_group_category_name",
            "wealth_group_category_short_name",
            "percentage_of_households",
            "average_household_size",
            "household_annual_kcals_cost",
            "survival_threshold_as_percentage_kcals",
            "survival_threshold_as_cash",
            "livelihoods_protection_threshold_as_percentage_kcals",
            "livelihoods_protection_threshold_as_cash",
        ]

    livelihood_zone_baseline_label = serializers.SerializerMethodField()

    def get_livelihood_zone_baseline_label(self, obj):
        return str(obj.livelihood_zone_baseline)

    livelihood_zone_name = serializers.CharField(
        source="livelihood_zone_baseline.livelihood_zone.name", read_only=True
    )
    livelihood_zone = serializers.CharField(source="livelihood_zone_baseline.livelihood_zone.pk", read_only=True)
    livelihood_zone_country_code = serializers.CharField(
        source="livelihood_zone_baseline.livelihood_zone.country.pk", read_only=True
    )
    livelihood_zone_country_name = serializers.CharField(
        source="livelihood_zone_baseline.livelihood_zone.country.name", read_only=True
    )
    community_name = serializers.CharField(source="community.name", read_only=True)
    community_full_name = serializers.CharField(source="community.full_name", read_only=True)
    source_organization = serializers.IntegerField(
        source="livelihood_zone_baseline.source_organization.pk", read_only=True
    )
    source_organization_name = serializers.CharField(
        source="livelihood_zone_baseline.source_organization.name", read_only=True
    )
    wealth_group_category_name = serializers.CharField(source="wealth_group_category.name", read_only=True)
    wealth_group_category_short_name = serializers.CharField(source="wealth_group_category.short_name", read_only=True)


class BaselineWealthGroupSerializer(WealthGroupSerializer):
    class Meta:
        model = BaselineWealthGroup
        fields = [
            f
            for f in WealthGroupSerializer.Meta.fields
            if f not in {"community", "community_name", "community_full_name"}
        ] + [
            "population_source",
            "percentage_of_population",
            "population_estimate",
        ]

    livelihood_zone_baseline_label = serializers.SerializerMethodField()

    def get_livelihood_zone_baseline_label(self, obj):
        return str(obj.livelihood_zone_baseline)

    livelihood_zone_name = serializers.CharField(
        source="livelihood_zone_baseline.livelihood_zone.name", read_only=True
    )
    livelihood_zone = serializers.CharField(source="livelihood_zone_baseline.livelihood_zone.pk", read_only=True)
    livelihood_zone_country_code = serializers.CharField(
        source="livelihood_zone_baseline.livelihood_zone.country.pk", read_only=True
    )
    livelihood_zone_country_name = serializers.CharField(
        source="livelihood_zone_baseline.livelihood_zone.country.name", read_only=True
    )
    source_organization = serializers.IntegerField(
        source="livelihood_zone_baseline.source_organization.pk", read_only=True
    )
    source_organization_name = serializers.CharField(
        source="livelihood_zone_baseline.source_organization.name", read_only=True
    )
    population_source = serializers.CharField(source="livelihood_zone_baseline.population_source", read_only=True)
    # `percentage_of_population` and `population_estimate` are annotated onto the queryset in
    # `BaselineWealthGroupViewSet.get_queryset()` because the calculation requires comparing every Baseline Wealth
    # Group for the same Livelihood Zone Baseline as each row, which would cause an N+1 query if done here instead.
    percentage_of_population = serializers.FloatField(read_only=True)
    population_estimate = serializers.IntegerField(read_only=True)


class CommunityWealthGroupSerializer(WealthGroupSerializer):
    class Meta:
        model = CommunityWealthGroup
        fields = WealthGroupSerializer.Meta.fields


class WealthGroupCharacteristicValueSerializer(serializers.ModelSerializer):
    class Meta:
        model = WealthGroupCharacteristicValue
        fields = [
            "id",
            "wealth_group",
            "wealth_group_label",
            "source_organization",
            "source_organization_name",
            "livelihood_zone_baseline",
            "livelihood_zone_baseline_label",
            "livelihood_zone",
            "livelihood_zone_name",
            "livelihood_zone_country_code",
            "livelihood_zone_country_name",
            "community",
            "community_name",
            "community_full_name",
            "wealth_group_category",
            "wealth_group_category_name",
            "wealth_group_category_short_name",
            "wealth_group_category_description",
            "wealth_group_category_ordering",
            "wealth_characteristic",
            "wealth_characteristic_name",
            "wealth_characteristic_description",
            "wealth_characteristic_ordering",
            "variable_type",
            "characteristic_group",
            "characteristic_group_ordering",
            "product",
            "product_common_name",
            "unit_of_measure",
            "unit_of_measure_description",
            "value",
            "min_value",
            "max_value",
        ]

    livelihood_zone_baseline_label = serializers.SerializerMethodField()

    def get_livelihood_zone_baseline_label(self, obj):
        return (
            str(obj.wealth_group.community.livelihood_zone_baseline)
            if obj.wealth_group.community
            else str(obj.wealth_group.livelihood_zone_baseline)
        )

    wealth_group_label = serializers.SerializerMethodField()

    def get_wealth_group_label(self, obj):
        return str(obj.wealth_group)

    wealth_group_category = serializers.CharField(source="wealth_group.wealth_group_category.pk", read_only=True)
    wealth_group_category_name = serializers.CharField(
        source="wealth_group.wealth_group_category.name", read_only=True
    )
    wealth_group_category_short_name = serializers.CharField(
        source="wealth_group.wealth_group_category.short_name", read_only=True
    )
    wealth_group_category_description = serializers.CharField(
        source="wealth_group.wealth_group_category.description", read_only=True
    )
    wealth_group_category_ordering = serializers.IntegerField(
        source="wealth_group.wealth_group_category.ordering", read_only=True
    )
    wealth_characteristic_name = serializers.CharField(source="wealth_characteristic.name", read_only=True)
    wealth_characteristic_description = serializers.CharField(
        source="wealth_characteristic.description", read_only=True
    )
    wealth_characteristic_ordering = serializers.IntegerField(source="wealth_characteristic.ordering", read_only=True)
    variable_type = serializers.CharField(source="wealth_characteristic.variable_type", read_only=True)
    livelihood_zone_baseline = serializers.IntegerField(
        source="wealth_group.community.livelihood_zone_baseline.pk", read_only=True
    )
    livelihood_zone_name = serializers.CharField(
        source="wealth_group.community.livelihood_zone_baseline.livelihood_zone.name", read_only=True
    )
    livelihood_zone = serializers.CharField(
        source="wealth_group.community.livelihood_zone_baseline.livelihood_zone.pk", read_only=True
    )
    livelihood_zone_country_code = serializers.CharField(
        source="wealth_group.community.livelihood_zone_baseline.livelihood_zone.country.pk", read_only=True
    )
    livelihood_zone_country_name = serializers.CharField(
        source="wealth_group.community.livelihood_zone_baseline.livelihood_zone.country.name", read_only=True
    )
    community = serializers.IntegerField(source="wealth_group.community.pk", read_only=True)
    community_name = serializers.CharField(source="wealth_group.community.name", read_only=True)
    community_full_name = serializers.CharField(source="wealth_group.community.full_name", read_only=True)
    source_organization = serializers.IntegerField(
        source="wealth_group.community.livelihood_zone_baseline.source_organization.pk", read_only=True
    )
    source_organization_name = serializers.CharField(
        source="wealth_group.community.livelihood_zone_baseline.source_organization.name", read_only=True
    )
    characteristic_group = serializers.SerializerMethodField()
    characteristic_group_ordering = serializers.IntegerField(
        source="wealth_characteristic.characteristic_group.ordering", read_only=True
    )

    def get_characteristic_group(self, obj):
        """
        Override the default characteristic_group for Livestock.

        Allows use of the same label, e.g. 'Number owned' for both Livestock and other wealth characteristics.
        """
        if obj.product and obj.product.cpc.startswith("L02"):
            return "Livestock"
        return (
            obj.wealth_characteristic.characteristic_group.code
            if obj.wealth_characteristic.characteristic_group
            else None
        )

    product_common_name = serializers.CharField(source="product.common_name", read_only=True, allow_null=True)
    unit_of_measure_description = serializers.CharField(
        source="unit_of_measure.description", read_only=True, allow_null=True
    )


class BaselineWealthGroupCharacteristicValueSerializer(serializers.ModelSerializer):

    class Meta:
        model = BaselineWealthGroupCharacteristicValue
        fields = [
            "id",
            "wealth_group",
            "wealth_group_label",
            "source_organization",
            "source_organization_name",
            "livelihood_zone_baseline",
            "livelihood_zone_baseline_label",
            "livelihood_zone",
            "livelihood_zone_name",
            "livelihood_zone_country_code",
            "livelihood_zone_country_name",
            "wealth_group_category",
            "wealth_group_category_name",
            "wealth_group_category_short_name",
            "wealth_group_category_description",
            "wealth_group_category_ordering",
            "wealth_characteristic",
            "wealth_characteristic_name",
            "wealth_characteristic_description",
            "wealth_characteristic_ordering",
            "variable_type",
            "characteristic_group",
            "characteristic_group_ordering",
            "product",
            "product_common_name",
            "unit_of_measure",
            "unit_of_measure_description",
            "value",
            "min_value",
            "max_value",
        ]

    livelihood_zone_baseline_label = serializers.SerializerMethodField()

    def get_livelihood_zone_baseline_label(self, obj):
        return (
            str(obj.wealth_group.livelihood_zone_baseline)
            if obj.wealth_group.community
            else str(obj.wealth_group.livelihood_zone_baseline)
        )

    wealth_group_label = serializers.SerializerMethodField()

    def get_wealth_group_label(self, obj):
        return str(obj.wealth_group)

    wealth_group_category = serializers.CharField(source="wealth_group.wealth_group_category.pk", read_only=True)
    wealth_group_category_name = serializers.CharField(
        source="wealth_group.wealth_group_category.name", read_only=True
    )
    wealth_group_category_short_name = serializers.CharField(
        source="wealth_group.wealth_group_category.short_name", read_only=True
    )
    wealth_group_category_description = serializers.CharField(
        source="wealth_group.wealth_group_category.description", read_only=True
    )
    wealth_group_category_ordering = serializers.IntegerField(
        source="wealth_group.wealth_group_category.ordering", read_only=True
    )
    wealth_characteristic_name = serializers.CharField(source="wealth_characteristic.name", read_only=True)
    wealth_characteristic_description = serializers.CharField(
        source="wealth_characteristic.description", read_only=True
    )
    wealth_characteristic_ordering = serializers.IntegerField(source="wealth_characteristic.ordering", read_only=True)
    variable_type = serializers.CharField(source="wealth_characteristic.variable_type", read_only=True)
    livelihood_zone_baseline = serializers.IntegerField(
        source="wealth_group.livelihood_zone_baseline.pk", read_only=True
    )
    livelihood_zone_name = serializers.CharField(
        source="wealth_group.livelihood_zone_baseline.livelihood_zone.name", read_only=True
    )
    livelihood_zone = serializers.CharField(
        source="wealth_group.livelihood_zone_baseline.livelihood_zone.pk", read_only=True
    )
    livelihood_zone_country_code = serializers.CharField(
        source="wealth_group.livelihood_zone_baseline.livelihood_zone.country.pk", read_only=True
    )
    livelihood_zone_country_name = serializers.CharField(
        source="wealth_group.livelihood_zone_baseline.livelihood_zone.country.name", read_only=True
    )
    source_organization = serializers.IntegerField(
        source="wealth_group.livelihood_zone_baseline.source_organization.pk", read_only=True
    )
    source_organization_name = serializers.CharField(
        source="wealth_group.livelihood_zone_baseline.source_organization.name", read_only=True
    )
    characteristic_group = serializers.SerializerMethodField()
    characteristic_group_ordering = serializers.IntegerField(
        source="wealth_characteristic.characteristic_group.ordering", read_only=True
    )

    def get_characteristic_group(self, obj):
        """
        Override the default characteristic_group for Livestock.

        Allows use of the same label, e.g. 'Number owned' for both Livestock and other wealth characteristics.
        """
        if obj.product and obj.product.cpc.startswith("L02"):
            return "Livestock"
        return (
            obj.wealth_characteristic.characteristic_group.code
            if obj.wealth_characteristic.characteristic_group
            else None
        )

    product_common_name = serializers.CharField(source="product.common_name", read_only=True, allow_null=True)
    unit_of_measure_description = serializers.CharField(
        source="unit_of_measure.description", read_only=True, allow_null=True
    )


class CommunityWealthGroupCharacteristicValueSerializer(WealthGroupCharacteristicValueSerializer):
    class Meta:
        model = CommunityWealthGroupCharacteristicValue
        fields = WealthGroupCharacteristicValueSerializer.Meta.fields


class LivelihoodStrategySerializer(serializers.ModelSerializer):
    class Meta:
        model = LivelihoodStrategy
        fields = [
            "id",
            "source_organization",
            "source_organization_name",
            "livelihood_zone_baseline",
            "livelihood_zone_baseline_label",
            "livelihood_zone",
            "livelihood_zone_name",
            "livelihood_zone_country",
            "livelihood_zone_country_name",
            "strategy_type",
            "strategy_type_label",
            "season",
            "season_name",
            "season_description",
            "season_type",
            "season_type_label",
            "product",
            "product_common_name",
            "product_description",
            "unit_of_measure",
            "unit_of_measure_description",
            "currency",
            "additional_identifier",
        ]

    livelihood_zone_name = serializers.CharField(
        source="livelihood_zone_baseline.livelihood_zone.name", read_only=True
    )
    livelihood_zone = serializers.CharField(source="livelihood_zone_baseline.livelihood_zone.pk", read_only=True)
    livelihood_zone_country = serializers.CharField(
        source="livelihood_zone_baseline.livelihood_zone.country.pk", read_only=True
    )
    livelihood_zone_country_name = serializers.CharField(
        source="livelihood_zone_baseline.livelihood_zone.country.name", read_only=True
    )
    source_organization = serializers.IntegerField(
        source="livelihood_zone_baseline.source_organization.pk", read_only=True
    )
    source_organization_name = serializers.CharField(
        source="livelihood_zone_baseline.source_organization.name", read_only=True
    )
    unit_of_measure_description = serializers.CharField(source="unit_of_measure.description", read_only=True)
    product_common_name = serializers.CharField(source="product.common_name", read_only=True)
    product_description = serializers.CharField(source="product.description", read_only=True)
    season_name = serializers.CharField(source="season.name", read_only=True)
    season_description = serializers.CharField(source="season.description", read_only=True)
    season_type = serializers.CharField(source="season.season_type", read_only=True)
    season_type_label = serializers.SerializerMethodField()

    def get_season_type_label(self, obj):
        return obj.season.get_season_type_display() if obj.season else ""

    strategy_type_label = serializers.SerializerMethodField()

    def get_strategy_type_label(self, obj):
        return obj.get_strategy_type_display()

    livelihood_zone_baseline_label = serializers.SerializerMethodField()

    def get_livelihood_zone_baseline_label(self, obj):
        return str(obj.livelihood_zone_baseline)


class KeyParameterSerializer(serializers.ModelSerializer):
    class Meta:
        model = KeyParameter
        fields = [
            "id",
            "livelihood_strategy",
            "source_organization",
            "source_organization_name",
            "livelihood_zone_baseline",
            "livelihood_zone_baseline_label",
            "livelihood_zone",
            "livelihood_zone_name",
            "livelihood_zone_country",
            "livelihood_zone_country_name",
            "strategy_type",
            "strategy_type_label",
            "season",
            "season_name",
            "season_description",
            "season_type",
            "season_type_label",
            "product",
            "product_common_name",
            "product_description",
            "unit_of_measure",
            "unit_of_measure_description",
            "currency",
            "additional_identifier",
            "monitor_quantity",
            "monitor_price",
        ]

    livelihood_strategy = serializers.PrimaryKeyRelatedField(
        queryset=LivelihoodStrategy.objects.all(),
        style={"base_template": "input.html"},
    )
    livelihood_zone_baseline = serializers.IntegerField(
        source="livelihood_strategy.livelihood_zone_baseline.pk", read_only=True
    )
    livelihood_zone_baseline_label = serializers.SerializerMethodField()
    livelihood_zone_name = serializers.CharField(
        source="livelihood_strategy.livelihood_zone_baseline.livelihood_zone.name", read_only=True
    )
    livelihood_zone = serializers.CharField(
        source="livelihood_strategy.livelihood_zone_baseline.livelihood_zone.pk", read_only=True
    )
    livelihood_zone_country = serializers.CharField(
        source="livelihood_strategy.livelihood_zone_baseline.livelihood_zone.country.pk", read_only=True
    )
    livelihood_zone_country_name = serializers.CharField(
        source="livelihood_strategy.livelihood_zone_baseline.livelihood_zone.country.name", read_only=True
    )
    source_organization = serializers.IntegerField(
        source="livelihood_strategy.livelihood_zone_baseline.source_organization.pk", read_only=True
    )
    source_organization_name = serializers.CharField(
        source="livelihood_strategy.livelihood_zone_baseline.source_organization.name", read_only=True
    )
    season = serializers.IntegerField(source="livelihood_strategy.season.pk", read_only=True, allow_null=True)
    unit_of_measure_description = serializers.CharField(
        source="livelihood_strategy.unit_of_measure.description", read_only=True
    )
    unit_of_measure = serializers.CharField(
        source="livelihood_strategy.unit_of_measure.pk", read_only=True, allow_null=True
    )
    product = serializers.CharField(source="livelihood_strategy.product.pk", read_only=True, allow_null=True)
    product_common_name = serializers.CharField(source="livelihood_strategy.product.common_name", read_only=True)
    product_description = serializers.CharField(source="livelihood_strategy.product.description", read_only=True)
    currency = serializers.CharField(source="livelihood_strategy.currency.pk", read_only=True)
    additional_identifier = serializers.CharField(source="livelihood_strategy.additional_identifier", read_only=True)
    season_name = serializers.CharField(source="livelihood_strategy.season.name", read_only=True)
    season_description = serializers.CharField(source="livelihood_strategy.season.description", read_only=True)
    season_type = serializers.CharField(source="livelihood_strategy.season.season_type", read_only=True)
    season_type_label = serializers.SerializerMethodField()
    strategy_type = serializers.CharField(source="livelihood_strategy.strategy_type", read_only=True)
    strategy_type_label = serializers.SerializerMethodField()

    def get_season_type_label(self, obj):
        return obj.livelihood_strategy.season.get_season_type_display() if obj.livelihood_strategy.season else ""

    def get_strategy_type_label(self, obj):
        return obj.livelihood_strategy.get_strategy_type_display()

    def get_livelihood_zone_baseline_label(self, obj):
        return str(obj.livelihood_strategy.livelihood_zone_baseline)


class LivelihoodActivitySerializer(serializers.ModelSerializer):
    class Meta:
        model = LivelihoodActivity
        fields = [
            "id",
            # LivelihoodStrategy
            "livelihood_strategy",
            "source_organization",
            "source_organization_name",
            "livelihood_zone_baseline",
            "livelihood_zone_baseline_label",
            "livelihood_zone",
            "livelihood_zone_name",
            "livelihood_zone_country",
            "livelihood_zone_country_name",
            "strategy_type",
            "strategy_type_label",
            "season",
            "season_name",
            "season_description",
            "season_type",
            "season_type_label",
            "product",
            "product_common_name",
            "product_description",
            "unit_of_measure",
            "unit_of_measure_description",
            "currency",
            "additional_identifier",
            # End LivelihoodStrategy
            "household_labor_provider",
            "household_labor_provider_label",
            "scenario",
            "scenario_label",
            "extra",
            # WealthGroup
            "wealth_group",
            "wealth_group_label",
            "community",
            "community_name",
            "community_full_name",
            "wealth_group_category",
            "wealth_group_category_name",
            "wealth_group_category_short_name",
            "wealth_group_category_description",
            "wealth_group_percentage_of_households",
            "wealth_group_average_household_size",
            # End WealthGroup
            "quantity_produced",
            "quantity_sold",
            "quantity_other_uses",
            "quantity_consumed",
            "price",
            "income",
            "expenditure",
            "kcals_consumed",
            "percentage_kcals",
            "total_income_as_percentage_kcals",
            "total_income_as_cash",
        ]

    livelihood_zone_name = serializers.CharField(
        source="livelihood_zone_baseline.livelihood_zone.name", read_only=True
    )
    livelihood_zone = serializers.CharField(source="livelihood_zone_baseline.livelihood_zone.pk", read_only=True)
    livelihood_zone_country = serializers.CharField(
        source="livelihood_zone_baseline.livelihood_zone.country.pk", read_only=True
    )
    livelihood_zone_country_name = serializers.CharField(
        source="livelihood_zone_baseline.livelihood_zone.country.name", read_only=True
    )
    source_organization = serializers.IntegerField(
        source="livelihood_zone_baseline.source_organization.pk", read_only=True
    )
    source_organization_name = serializers.CharField(
        source="livelihood_zone_baseline.source_organization.name", read_only=True
    )
    livelihood_zone_baseline_label = serializers.SerializerMethodField()

    def get_livelihood_zone_baseline_label(self, obj):
        return str(obj.livelihood_zone_baseline)

    additional_identifier = serializers.CharField(source="livelihood_strategy.additional_identifier", read_only=True)
    currency = serializers.CharField(source="livelihood_strategy.currency.pk", read_only=True)
    community = serializers.IntegerField(source="wealth_group.community.pk", read_only=True)
    community_name = serializers.CharField(source="wealth_group.community.name", read_only=True)
    community_full_name = serializers.CharField(source="wealth_group.community.full_name", read_only=True)
    unit_of_measure = serializers.CharField(source="livelihood_strategy.unit_of_measure.pk", read_only=True)
    unit_of_measure_description = serializers.CharField(
        source="livelihood_strategy.unit_of_measure.description", read_only=True
    )
    product = serializers.CharField(source="livelihood_strategy.product.pk", read_only=True)
    product_common_name = serializers.CharField(source="livelihood_strategy.product.common_name", read_only=True)
    product_description = serializers.CharField(source="livelihood_strategy.product.description", read_only=True)
    season = serializers.IntegerField(source="livelihood_strategy.season.pk", read_only=True)
    season_name = serializers.CharField(source="livelihood_strategy.season.name", read_only=True)
    season_description = serializers.CharField(source="livelihood_strategy.season.description", read_only=True)
    season_type = serializers.CharField(source="livelihood_strategy.season.season_type", read_only=True)
    season_type_label = serializers.SerializerMethodField()
    wealth_group_percentage_of_households = serializers.FloatField(
        source="wealth_group.percentage_of_households", read_only=True
    )
    wealth_group_average_household_size = serializers.FloatField(
        source="wealth_group.average_household_size", read_only=True
    )
    wealth_group_category = serializers.CharField(source="wealth_group.wealth_group_category.pk", read_only=True)
    wealth_group_category_name = serializers.CharField(
        source="wealth_group.wealth_group_category.name", read_only=True
    )
    wealth_group_category_short_name = serializers.CharField(
        source="wealth_group.wealth_group_category.short_name", read_only=True
    )
    wealth_group_category_description = serializers.CharField(
        source="wealth_group.wealth_group_category.description", read_only=True
    )

    def get_season_type_label(self, obj):
        return obj.livelihood_strategy.season.get_season_type_display() if obj.livelihood_strategy.season else ""

    strategy_type_label = serializers.SerializerMethodField()

    def get_strategy_type_label(self, obj):
        return obj.livelihood_strategy.get_strategy_type_display()

    household_labor_provider_label = serializers.SerializerMethodField()

    def get_household_labor_provider_label(self, obj):
        return obj.get_household_labor_provider_display()

    scenario_label = serializers.SerializerMethodField()

    def get_scenario_label(self, obj):
        return obj.get_scenario_display()

    wealth_group_label = serializers.SerializerMethodField()

    def get_wealth_group_label(self, obj):
        return str(obj.wealth_group)


class BaselineLivelihoodActivitySerializer(LivelihoodActivitySerializer):
    class Meta:
        model = BaselineLivelihoodActivity
        fields = [
            f
            for f in LivelihoodActivitySerializer.Meta.fields
            if f not in ["community", "community_name", "community_full_name"]
        ]


class ResponseLivelihoodActivitySerializer(LivelihoodActivitySerializer):
    class Meta:
        model = ResponseLivelihoodActivity
        fields = BaselineLivelihoodActivitySerializer.Meta.fields


class MilkProductionSerializer(LivelihoodActivitySerializer):
    class Meta:
        model = MilkProduction
        fields = LivelihoodActivitySerializer.Meta.fields + [
            "milking_animals",
            "lactation_days",
            "daily_production",
            "type_of_milk_sold_or_other_uses",
        ]


class ButterProductionSerializer(LivelihoodActivitySerializer):
    class Meta:
        model = ButterProduction
        fields = LivelihoodActivitySerializer.Meta.fields


class MeatProductionSerializer(LivelihoodActivitySerializer):
    class Meta:
        model = MeatProduction
        fields = LivelihoodActivitySerializer.Meta.fields + [
            "animals_slaughtered",
            "carcass_weight",
        ]


class LivestockSaleSerializer(LivelihoodActivitySerializer):
    class Meta:
        model = LivestockSale
        fields = LivelihoodActivitySerializer.Meta.fields


class OtherLivestockProductionSerializer(LivelihoodActivitySerializer):
    class Meta:
        model = OtherLivestockProduction
        fields = LivelihoodActivitySerializer.Meta.fields


class CropProductionSerializer(LivelihoodActivitySerializer):
    class Meta:
        model = CropProduction
        fields = LivelihoodActivitySerializer.Meta.fields


class FoodPurchaseSerializer(LivelihoodActivitySerializer):
    class Meta:
        model = FoodPurchase
        fields = LivelihoodActivitySerializer.Meta.fields + [
            "unit_multiple",
            "times_per_month",
            "months_per_year",
            "times_per_year",
        ]


class PaymentInKindSerializer(LivelihoodActivitySerializer):
    class Meta:
        model = PaymentInKind
        fields = LivelihoodActivitySerializer.Meta.fields + [
            "payment_product",
            "payment_product_common_name",
            "payment_product_description",
            "payment_per_time",
            "people_per_household",
            "times_per_month",
            "months_per_year",
        ]

    payment_product_common_name = serializers.SerializerMethodField()
    payment_product_description = serializers.SerializerMethodField()

    def get_payment_product_common_name(self, obj):
        return obj.payment_product.common_name if obj.payment_product else None

    def get_payment_product_description(self, obj):
        return obj.payment_product.description_en if obj.payment_product else None


class ReliefGiftOtherSerializer(LivelihoodActivitySerializer):
    class Meta:
        model = ReliefGiftOther
        fields = LivelihoodActivitySerializer.Meta.fields + [
            "unit_multiple",
            "months_per_year",
            "times_per_month",
            "times_per_year",
        ]


class HuntingSerializer(LivelihoodActivitySerializer):
    class Meta:
        model = Hunting
        fields = LivelihoodActivitySerializer.Meta.fields


class FishingSerializer(LivelihoodActivitySerializer):
    class Meta:
        model = Fishing
        fields = LivelihoodActivitySerializer.Meta.fields


class WildFoodGatheringSerializer(LivelihoodActivitySerializer):
    class Meta:
        model = WildFoodGathering
        fields = LivelihoodActivitySerializer.Meta.fields


class OtherCashIncomeSerializer(LivelihoodActivitySerializer):
    class Meta:
        model = OtherCashIncome
        fields = LivelihoodActivitySerializer.Meta.fields + [
            "payment_per_time",
            "people_per_household",
            "times_per_month",
            "months_per_year",
            "times_per_year",
        ]


class OtherPurchaseSerializer(LivelihoodActivitySerializer):
    class Meta:
        model = OtherPurchase
        fields = LivelihoodActivitySerializer.Meta.fields + [
            "unit_multiple",
            "times_per_month",
            "months_per_year",
        ]


class SeasonalActivitySerializer(serializers.ModelSerializer):
    class Meta:
        model = SeasonalActivity
        fields = [
            "id",
            "source_organization",
            "source_organization_name",
            "livelihood_zone_baseline",
            "livelihood_zone_baseline_label",
            "livelihood_zone",
            "livelihood_zone_name",
            "livelihood_zone_country",
            "livelihood_zone_country_name",
            "seasonal_activity_type",
            "seasonal_activity_type_name",
            "seasonal_activity_type_description",
            "seasonal_activity_type_ordering",
            "seasonal_activity_type_color",
            "activity_category",
            "activity_category_label",
            "activity_category_ordering",
            "product",
            "product_common_name",
            "product_description",
            "additional_identifier",
            "is_key",
        ]

    livelihood_zone_name = serializers.CharField(
        source="livelihood_zone_baseline.livelihood_zone.name", read_only=True
    )
    livelihood_zone = serializers.CharField(source="livelihood_zone_baseline.livelihood_zone.pk", read_only=True)
    livelihood_zone_country = serializers.CharField(
        source="livelihood_zone_baseline.livelihood_zone.country.pk", read_only=True
    )
    livelihood_zone_country_name = serializers.CharField(
        source="livelihood_zone_baseline.livelihood_zone.country.name", read_only=True
    )
    product_common_name = serializers.CharField(source="product.common_name", read_only=True)
    product_description = serializers.CharField(source="product.description", read_only=True)
    seasonal_activity_type_name = serializers.CharField(source="seasonal_activity_type.name", read_only=True)
    seasonal_activity_type_description = serializers.CharField(
        source="seasonal_activity_type.description", read_only=True
    )
    seasonal_activity_type_ordering = serializers.IntegerField(
        source="seasonal_activity_type.ordering", read_only=True
    )
    seasonal_activity_type_color = serializers.CharField(source="seasonal_activity_type.color", read_only=True)
    activity_category = serializers.CharField(source="seasonal_activity_type.activity_category", read_only=True)
    activity_category_label = serializers.SerializerMethodField()
    activity_category_ordering = serializers.IntegerField(
        source="seasonal_activity_type.activity_category_ordering", read_only=True
    )
    additional_identifier = serializers.CharField(read_only=True)
    is_key = serializers.BooleanField(default=None, required=False)

    def get_activity_category_label(self, obj):
        return obj.seasonal_activity_type.get_activity_category_display()

    source_organization = serializers.IntegerField(
        source="livelihood_zone_baseline.source_organization.pk", read_only=True
    )
    source_organization_name = serializers.CharField(
        source="livelihood_zone_baseline.source_organization.name", read_only=True
    )
    livelihood_zone_baseline_label = serializers.SerializerMethodField()

    def get_livelihood_zone_baseline_label(self, obj):
        return str(obj.livelihood_zone_baseline)


class SeasonalActivityOccurrenceSerializer(serializers.ModelSerializer):
    class Meta:
        model = SeasonalActivityOccurrence
        fields = [
            "id",
            "source_organization",
            "source_organization_name",
            "livelihood_zone_baseline",
            "livelihood_zone_baseline_label",
            "livelihood_zone",
            "livelihood_zone_name",
            "livelihood_zone_country",
            "livelihood_zone_country_name",
            # SeasonalActivity
            "seasonal_activity",
            "seasonal_activity_type",
            "seasonal_activity_type_name",
            "seasonal_activity_type_description",
            "seasonal_activity_type_ordering",
            "seasonal_activity_type_color",
            "activity_category",
            "activity_category_label",
            "activity_category_ordering",
            "product",
            "product_common_name",
            "product_description",
            "additional_identifier",
            "seasonal_activity_label",
            "is_key",
            # End SeasonalActivity
            "community",
            "community_name",
            "community_full_name",
            "start",
            "end",
            "start_date",
            "end_date",
        ]

    livelihood_zone_name = serializers.CharField(
        source="livelihood_zone_baseline.livelihood_zone.name", read_only=True
    )
    livelihood_zone = serializers.CharField(source="livelihood_zone_baseline.livelihood_zone.pk", read_only=True)
    livelihood_zone_country = serializers.CharField(
        source="livelihood_zone_baseline.livelihood_zone.country.pk", read_only=True
    )
    livelihood_zone_country_name = serializers.CharField(
        source="livelihood_zone_baseline.livelihood_zone.country.name", read_only=True
    )
    # Community.__str__() dereferences community.livelihood_zone_baseline.livelihood_zone, so without
    # select_related the browsable API's write-form dropdown does 2 extra queries per Community choice rendered.
    community = serializers.PrimaryKeyRelatedField(
        queryset=Community.objects.select_related("livelihood_zone_baseline__livelihood_zone").defer(
            "geography", "livelihood_zone_baseline__geography"
        )
    )
    community_name = serializers.SerializerMethodField()
    community_full_name = serializers.SerializerMethodField()
    source_organization = serializers.IntegerField(
        source="livelihood_zone_baseline.source_organization.pk", read_only=True
    )
    source_organization_name = serializers.CharField(
        source="livelihood_zone_baseline.source_organization.name", read_only=True
    )
    livelihood_zone_baseline_label = serializers.SerializerMethodField()

    def get_livelihood_zone_baseline_label(self, obj):
        return str(obj.livelihood_zone_baseline)

    def get_community_name(self, obj):
        return obj.community.name if obj.community else None

    def get_community_full_name(self, obj):
        return obj.community.full_name if obj.community else None

    product = serializers.CharField(source="seasonal_activity.product.pk", read_only=True)
    product_common_name = serializers.CharField(source="seasonal_activity.product.common_name", read_only=True)
    product_description = serializers.CharField(source="seasonal_activity.product.description", read_only=True)
    additional_identifier = serializers.CharField(source="seasonal_activity.additional_identifier", read_only=True)
    is_key = serializers.BooleanField(source="seasonal_activity.is_key", read_only=True)
    seasonal_activity_type = serializers.CharField(
        source="seasonal_activity.seasonal_activity_type.pk", read_only=True
    )
    seasonal_activity_type_name = serializers.CharField(
        source="seasonal_activity.seasonal_activity_type.name", read_only=True
    )
    seasonal_activity_type_description = serializers.CharField(
        source="seasonal_activity.seasonal_activity_type.description", read_only=True
    )
    seasonal_activity_type_ordering = serializers.IntegerField(
        source="seasonal_activity.seasonal_activity_type.ordering", read_only=True
    )
    seasonal_activity_type_color = serializers.CharField(
        source="seasonal_activity.seasonal_activity_type.color", read_only=True
    )
    activity_category = serializers.CharField(
        source="seasonal_activity.seasonal_activity_type.activity_category", read_only=True
    )
    activity_category_label = serializers.SerializerMethodField()
    activity_category_ordering = serializers.IntegerField(
        source="seasonal_activity.seasonal_activity_type.activity_category_ordering", read_only=True
    )
    start_date = serializers.SerializerMethodField()
    end_date = serializers.SerializerMethodField()
    seasonal_activity_label = serializers.SerializerMethodField()

    def get_activity_category_label(self, obj):
        return obj.seasonal_activity.seasonal_activity_type.get_activity_category_display()

    def get_start_date(self, obj):
        """Compute start_date based on the reference year."""
        if obj.start is None:
            return None
        start_yday = obj.livelihood_zone_baseline.reference_year_start_date.timetuple().tm_yday
        year = obj.livelihood_zone_baseline.reference_year_start_date.year
        # Normalize for a non-leap year
        if start_yday > 59 and calendar.isleap(year):
            start_yday -= 1
        if obj.start < start_yday:
            year += 1
        start_date = datetime.date(year, 1, 1) + datetime.timedelta(days=obj.start - 1)
        return start_date.strftime("%Y-%m-%d")

    def get_end_date(self, obj):
        """Compute end_date based on the reference year."""
        if obj.end is None:
            return None
        start_yday = obj.livelihood_zone_baseline.reference_year_start_date.timetuple().tm_yday
        year = obj.livelihood_zone_baseline.reference_year_start_date.year
        # Normalize for a non-leap year
        if start_yday > 59 and calendar.isleap(year):
            start_yday -= 1
        if obj.end < start_yday:
            year += 1
        end_date = datetime.date(year, 1, 1) + datetime.timedelta(days=obj.end - 1)
        return end_date.strftime("%Y-%m-%d")

    def get_seasonal_activity_label(self, obj):
        """Generate activity_label based on additional_identifier and product."""
        additional_identifier = obj.seasonal_activity.additional_identifier
        product = obj.seasonal_activity.product

        if additional_identifier and product:
            return f"{additional_identifier.capitalize()}:{product.common_name.capitalize()}"
        if additional_identifier:
            return additional_identifier.capitalize()
        if product:
            return product.common_name.capitalize()


class BaselineSeasonalActivityOccurrenceSerializer(SeasonalActivityOccurrenceSerializer):
    class Meta:
        model = BaselineSeasonalActivityOccurrence
        fields = [
            f
            for f in SeasonalActivityOccurrenceSerializer.Meta.fields
            if f not in ["community", "community_name", "community_full_name"]
        ]


class CommunityCropProductionSerializer(serializers.ModelSerializer):
    class Meta:
        model = CommunityCropProduction
        fields = [
            "id",
            "source_organization",
            "source_organization_name",
            "livelihood_zone_baseline",
            "livelihood_zone_baseline_label",
            "livelihood_zone",
            "livelihood_zone_name",
            "livelihood_zone_country",
            "livelihood_zone_country_name",
            "community",
            "community_name",
            "crop",
            "crop_common_name",
            "crop_description",
            "crop_purpose",
            "crop_purpose_label",
            "season",
            "season_name",
            "season_description",
            "season_type",
            "season_type_label",
            "yield_with_inputs",
            "yield_without_inputs",
            "seed_requirement",
            "crop_unit_of_measure",
            "crop_unit_of_measure_description",
            "land_unit_of_measure",
            "land_unit_of_measure_description",
        ]

    crop_common_name = serializers.CharField(source="crop.common_name", read_only=True)
    crop_description = serializers.CharField(source="crop.description", read_only=True)
    community_name = serializers.CharField(source="community.name", read_only=True)
    crop_unit_of_measure_description = serializers.CharField(source="crop_unit_of_measure.description", read_only=True)
    land_unit_of_measure_description = serializers.CharField(source="land_unit_of_measure.description", read_only=True)
    season_name = serializers.CharField(source="season.name", read_only=True)
    season_description = serializers.CharField(source="season.description", read_only=True)
    season_type = serializers.CharField(source="season.season_type", read_only=True)
    season_type_label = serializers.SerializerMethodField()

    def get_season_type_label(self, obj):
        return obj.season.get_season_type_display() if obj.season else ""

    crop_purpose_label = serializers.SerializerMethodField()

    def get_crop_purpose_label(self, obj):
        return obj.get_crop_purpose_display()

    livelihood_zone_baseline = serializers.IntegerField(source="community.livelihood_zone_baseline.pk", read_only=True)
    livelihood_zone_name = serializers.CharField(
        source="community.livelihood_zone_baseline.livelihood_zone.name", read_only=True
    )
    livelihood_zone = serializers.CharField(
        source="community.livelihood_zone_baseline.livelihood_zone.pk", read_only=True
    )
    livelihood_zone_country = serializers.CharField(
        source="community.livelihood_zone_baseline.livelihood_zone.country.pk", read_only=True
    )
    livelihood_zone_country_name = serializers.CharField(
        source="community.livelihood_zone_baseline.livelihood_zone.country.name", read_only=True
    )
    source_organization = serializers.IntegerField(
        source="community.livelihood_zone_baseline.source_organization.pk", read_only=True
    )
    source_organization_name = serializers.CharField(
        source="community.livelihood_zone_baseline.source_organization.name", read_only=True
    )
    livelihood_zone_baseline_label = serializers.SerializerMethodField()

    def get_livelihood_zone_baseline_label(self, obj):
        return str(obj.community.livelihood_zone_baseline)


class CommunityLivestockSerializer(serializers.ModelSerializer):
    class Meta:
        model = CommunityLivestock
        fields = [
            "id",
            "source_organization",
            "source_organization_name",
            "livelihood_zone_baseline",
            "livelihood_zone_baseline_label",
            "livelihood_zone",
            "livelihood_zone_name",
            "livelihood_zone_country",
            "livelihood_zone_country_name",
            "community",
            "community_name",
            "livestock",
            "livestock_common_name",
            "livestock_description",
            "birth_interval",
            "wet_season_lactation_period",
            "wet_season_milk_production",
            "dry_season_lactation_period",
            "dry_season_milk_production",
            "age_at_sale",
            "additional_attributes",
        ]

    livelihood_zone_baseline = serializers.IntegerField(source="community.livelihood_zone_baseline.pk", read_only=True)
    livelihood_zone_name = serializers.CharField(
        source="community.livelihood_zone_baseline.livelihood_zone.name", read_only=True
    )
    livelihood_zone = serializers.CharField(
        source="community.livelihood_zone_baseline.livelihood_zone.pk", read_only=True
    )
    livelihood_zone_country = serializers.CharField(
        source="community.livelihood_zone_baseline.livelihood_zone.country.pk", read_only=True
    )
    livelihood_zone_country_name = serializers.CharField(
        source="community.livelihood_zone_baseline.livelihood_zone.country.name", read_only=True
    )
    community_name = serializers.CharField(source="community.name", read_only=True)
    source_organization = serializers.IntegerField(
        source="community.livelihood_zone_baseline.source_organization.pk", read_only=True
    )
    source_organization_name = serializers.CharField(
        source="community.livelihood_zone_baseline.source_organization.name", read_only=True
    )
    livelihood_zone_baseline_label = serializers.SerializerMethodField()

    def get_livelihood_zone_baseline_label(self, obj):
        return str(obj.community.livelihood_zone_baseline)

    livestock_common_name = serializers.CharField(source="livestock.common_name", read_only=True)
    livestock_description = serializers.CharField(source="livestock.description", read_only=True)


class MarketPriceSerializer(serializers.ModelSerializer):
    class Meta:
        model = MarketPrice
        fields = [
            "id",
            "source_organization",
            "source_organization_name",
            "livelihood_zone_baseline",
            "livelihood_zone_baseline_label",
            "livelihood_zone",
            "livelihood_zone_name",
            "livelihood_zone_country",
            "livelihood_zone_country_name",
            "community",
            "community_name",
            "market",
            "market_name",
            "market_description",
            "product",
            "product_common_name",
            "product_description",
            "unit_of_measure",
            "unit_of_measure_description",
            "currency",
            "description",
            "low_price_start",
            "low_price_end",
            "low_price",
            "high_price_start",
            "high_price_end",
            "high_price",
        ]

    market_name = serializers.CharField(source="market.name", read_only=True)
    market_description = serializers.CharField(source="market.description", read_only=True)
    product = serializers.CharField(source="product.pk", read_only=True)
    product_common_name = serializers.CharField(source="product.common_name", read_only=True)
    product_description = serializers.CharField(source="product.description", read_only=True)
    unit_of_measure_description = serializers.CharField(source="unit_of_measure.description", read_only=True)
    livelihood_zone_baseline = serializers.IntegerField(source="community.livelihood_zone_baseline.pk", read_only=True)
    livelihood_zone_name = serializers.CharField(
        source="community.livelihood_zone_baseline.livelihood_zone.name", read_only=True
    )
    livelihood_zone = serializers.CharField(
        source="community.livelihood_zone_baseline.livelihood_zone.pk", read_only=True
    )
    livelihood_zone_country = serializers.CharField(
        source="community.livelihood_zone_baseline.livelihood_zone.country.pk", read_only=True
    )
    livelihood_zone_country_name = serializers.CharField(
        source="community.livelihood_zone_baseline.livelihood_zone.country.name", read_only=True
    )
    community_name = serializers.CharField(source="community.name", read_only=True)
    source_organization = serializers.IntegerField(
        source="community.livelihood_zone_baseline.source_organization.pk", read_only=True
    )
    source_organization_name = serializers.CharField(
        source="community.livelihood_zone_baseline.source_organization.name", read_only=True
    )
    livelihood_zone_baseline_label = serializers.SerializerMethodField()

    def get_livelihood_zone_baseline_label(self, obj):
        return str(obj.community.livelihood_zone_baseline)


class SeasonalProductionPerformanceSerializer(serializers.ModelSerializer):
    class Meta:
        model = SeasonalProductionPerformance
        fields = [
            "id",
            "source_organization",
            "source_organization_name",
            "livelihood_zone_baseline",
            "livelihood_zone_baseline_label",
            "livelihood_zone",
            "livelihood_zone_name",
            "livelihood_zone_country",
            "livelihood_zone_country_name",
            "community",
            "community_name",
            "performance_year_start_date",
            "performance_year_end_date",
            "seasonal_performance",
            "seasonal_performance_label",
        ]

    livelihood_zone_baseline = serializers.IntegerField(source="community.livelihood_zone_baseline.pk", read_only=True)
    livelihood_zone_name = serializers.CharField(
        source="community.livelihood_zone_baseline.livelihood_zone.name", read_only=True
    )
    livelihood_zone = serializers.CharField(
        source="community.livelihood_zone_baseline.livelihood_zone.pk", read_only=True
    )
    livelihood_zone_country = serializers.CharField(
        source="community.livelihood_zone_baseline.livelihood_zone.country.pk", read_only=True
    )
    livelihood_zone_country_name = serializers.CharField(
        source="community.livelihood_zone_baseline.livelihood_zone.country.name", read_only=True
    )
    community_name = serializers.CharField(source="community.name", read_only=True)
    source_organization = serializers.IntegerField(
        source="community.livelihood_zone_baseline.source_organization.pk", read_only=True
    )
    source_organization_name = serializers.CharField(
        source="community.livelihood_zone_baseline.source_organization.name", read_only=True
    )
    livelihood_zone_baseline_label = serializers.SerializerMethodField()

    def get_livelihood_zone_baseline_label(self, obj):
        return str(obj.community.livelihood_zone_baseline)

    seasonal_performance_label = serializers.SerializerMethodField()

    def get_seasonal_performance_label(self, obj):
        return obj.get_seasonal_performance_display()


class HazardSerializer(serializers.ModelSerializer):
    class Meta:
        model = Hazard
        fields = [
            "id",
            "source_organization",
            "source_organization_name",
            "livelihood_zone_baseline",
            "livelihood_zone_baseline_label",
            "livelihood_zone",
            "livelihood_zone_name",
            "livelihood_zone_country",
            "livelihood_zone_country_name",
            "community",
            "community_name",
            "chronic_or_periodic",
            "chronic_or_periodic_label",
            "ranking",
            "ranking_label",
            "hazard_category",
            "hazard_category_name",
            "hazard_category_description",
            "description",
        ]

    livelihood_zone_baseline = serializers.IntegerField(source="community.livelihood_zone_baseline.pk", read_only=True)
    hazard_category_name = serializers.CharField(source="hazard_category.name", read_only=True)
    hazard_category_description = serializers.CharField(source="hazard_category.description", read_only=True)
    livelihood_zone_name = serializers.CharField(
        source="community.livelihood_zone_baseline.livelihood_zone.name", read_only=True
    )
    livelihood_zone = serializers.CharField(
        source="community.livelihood_zone_baseline.livelihood_zone.pk", read_only=True
    )
    livelihood_zone_country = serializers.CharField(
        source="community.livelihood_zone_baseline.livelihood_zone.country.pk", read_only=True
    )
    livelihood_zone_country_name = serializers.CharField(
        source="community.livelihood_zone_baseline.livelihood_zone.country.name", read_only=True
    )
    community_name = serializers.CharField(source="community.name", read_only=True)
    source_organization = serializers.IntegerField(
        source="community.livelihood_zone_baseline.source_organization.pk", read_only=True
    )
    source_organization_name = serializers.CharField(
        source="community.livelihood_zone_baseline.source_organization.name", read_only=True
    )
    livelihood_zone_baseline_label = serializers.SerializerMethodField()

    def get_livelihood_zone_baseline_label(self, obj):
        return str(obj.community.livelihood_zone_baseline)

    chronic_or_periodic_label = serializers.SerializerMethodField()

    def get_chronic_or_periodic_label(self, obj):
        return obj.get_chronic_or_periodic_display()

    ranking_label = serializers.SerializerMethodField()

    def get_ranking_label(self, obj):
        return obj.get_ranking_display()


class EventSerializer(serializers.ModelSerializer):
    class Meta:
        model = Event
        fields = [
            "id",
            "source_organization",
            "source_organization_name",
            "livelihood_zone",
            "livelihood_zone_name",
            "livelihood_zone_country",
            "livelihood_zone_country_name",
            "livelihood_zone_baseline",
            "livelihood_zone_baseline_label",
            "community",
            "community_name",
            "event_year_start_date",
            "event_year_end_date",
            "description",
        ]

    livelihood_zone_baseline = serializers.IntegerField(source="community.livelihood_zone_baseline.pk", read_only=True)
    livelihood_zone_name = serializers.CharField(
        source="community.livelihood_zone_baseline.livelihood_zone.name", read_only=True
    )
    livelihood_zone = serializers.CharField(
        source="community.livelihood_zone_baseline.livelihood_zone.pk", read_only=True
    )
    livelihood_zone_country = serializers.CharField(
        source="community.livelihood_zone_baseline.livelihood_zone.country.pk", read_only=True
    )
    livelihood_zone_country_name = serializers.CharField(
        source="community.livelihood_zone_baseline.livelihood_zone.country.name", read_only=True
    )
    community_name = serializers.CharField(source="community.name", read_only=True)
    source_organization = serializers.IntegerField(
        source="community.livelihood_zone_baseline.source_organization.pk", read_only=True
    )
    source_organization_name = serializers.CharField(
        source="community.livelihood_zone_baseline.source_organization.name", read_only=True
    )
    livelihood_zone_baseline_label = serializers.SerializerMethodField()

    def get_livelihood_zone_baseline_label(self, obj):
        return str(obj.community.livelihood_zone_baseline)


class ExpandabilityFactorSerializer(serializers.ModelSerializer):
    class Meta:
        model = ExpandabilityFactor
        fields = [
            "id",
            "source_organization",
            "source_organization_name",
            "livelihood_zone_baseline",
            "livelihood_zone_baseline_label",
            "livelihood_zone_name",
            "livelihood_zone",
            "livelihood_zone_country",
            "livelihood_zone_country_name",
            "community",
            "community_name",
            # LivelihoodStrategy
            "livelihood_strategy",
            "strategy_type",
            "strategy_type_label",
            "season",
            "season_name",
            "season_description",
            "season_type",
            "season_type_label",
            "product",
            "product_common_name",
            "product_description",
            "unit_of_measure",
            "unit_of_measure_description",
            "currency",
            "additional_identifier",
            # End LivelihoodStrategy
            # WealthGroup
            "wealth_group",
            "wealth_group_label",
            "wealth_group_category",
            "wealth_group_category_name",
            "wealth_group_category_short_name",
            "wealth_group_category_description",
            "wealth_group_percentage_of_households",
            "wealth_group_average_household_size",
            # End WealthGroup
            "percentage_produced",
            "percentage_sold",
            "percentage_other_uses",
            "percentage_consumed",
            "percentage_income",
            "percentage_expenditure",
            "remark",
        ]

    livelihood_zone_name = serializers.CharField(
        source="wealth_group.community.livelihood_zone_baseline.livelihood_zone.name", read_only=True
    )
    livelihood_zone = serializers.CharField(
        source="wealth_group.community.livelihood_zone_baseline.livelihood_zone.pk", read_only=True
    )
    livelihood_zone_country = serializers.CharField(
        source="wealth_group.community.livelihood_zone_baseline.livelihood_zone.country.pk", read_only=True
    )
    livelihood_zone_country_name = serializers.CharField(
        source="wealth_group.community.livelihood_zone_baseline.livelihood_zone.country.name", read_only=True
    )
    source_organization = serializers.IntegerField(
        source="wealth_group.community.livelihood_zone_baseline.source_organization.pk", read_only=True
    )
    source_organization_name = serializers.CharField(
        source="wealth_group.community.livelihood_zone_baseline.source_organization.name", read_only=True
    )

    livelihood_zone_baseline = serializers.IntegerField(
        source="wealth_group.community.livelihood_zone_baseline.pk", read_only=True
    )
    livelihood_zone_baseline_label = serializers.SerializerMethodField()

    def get_livelihood_zone_baseline_label(self, obj):
        return str(obj.wealth_group.community.livelihood_zone_baseline)

    additional_identifier = serializers.CharField(source="livelihood_strategy.additional_identifier", read_only=True)
    currency = serializers.CharField(source="livelihood_strategy.currency.pk", read_only=True)
    community = serializers.IntegerField(source="wealth_group.community.pk", read_only=True)
    community_name = serializers.CharField(source="wealth_group.community.name", read_only=True)
    unit_of_measure = serializers.CharField(source="livelihood_strategy.unit_of_measure.pk", read_only=True)
    unit_of_measure_description = serializers.CharField(
        source="livelihood_strategy.unit_of_measure.description", read_only=True
    )
    product = serializers.CharField(source="livelihood_strategy.product.pk", read_only=True)
    product_common_name = serializers.CharField(source="livelihood_strategy.product.common_name", read_only=True)
    product_description = serializers.CharField(source="livelihood_strategy.product.description", read_only=True)
    season = serializers.IntegerField(source="livelihood_strategy.season.pk", read_only=True)
    season_name = serializers.CharField(source="livelihood_strategy.season.name", read_only=True)
    season_description = serializers.CharField(source="livelihood_strategy.season.description", read_only=True)
    season_type = serializers.CharField(source="livelihood_strategy.season.season_type", read_only=True)
    season_type_label = serializers.SerializerMethodField()
    wealth_group_percentage_of_households = serializers.FloatField(
        source="wealth_group.percentage_of_households", read_only=True
    )
    wealth_group_average_household_size = serializers.FloatField(
        source="wealth_group.average_household_size", read_only=True
    )
    wealth_group_category = serializers.CharField(source="wealth_group.wealth_group_category.pk", read_only=True)
    wealth_group_category_name = serializers.CharField(
        source="wealth_group.wealth_group_category.name", read_only=True
    )
    wealth_group_category_short_name = serializers.CharField(
        source="wealth_group.wealth_group_category.short_name", read_only=True
    )
    wealth_group_category_description = serializers.CharField(
        source="wealth_group.wealth_group_category.description", read_only=True
    )

    def get_season_type_label(self, obj):
        return obj.livelihood_strategy.season.get_season_type_display() if obj.livelihood_strategy.season else ""

    strategy_type = serializers.CharField(source="livelihood_strategy.strategy_type", read_only=True)
    strategy_type_label = serializers.SerializerMethodField()

    def get_strategy_type_label(self, obj):
        return obj.livelihood_strategy.get_strategy_type_display()

    wealth_group_label = serializers.SerializerMethodField()

    def get_wealth_group_label(self, obj):
        return str(obj.wealth_group)


class CopingStrategySerializer(serializers.ModelSerializer):
    class Meta:
        model = CopingStrategy
        fields = [
            "id",
            "community",
            "community_name",
            "leaders",
            # WealthGroup
            "wealth_group",
            "wealth_group_label",
            "wealth_group_category",
            "wealth_group_category_name",
            "wealth_group_category_short_name",
            "wealth_group_category_description",
            "wealth_group_percentage_of_households",
            "wealth_group_average_household_size",
            # End WealthGroup
            # LivelihoodStrategy
            "livelihood_strategy",
            "source_organization",
            "source_organization_name",
            "livelihood_zone_baseline",
            "livelihood_zone_baseline_label",
            "livelihood_zone",
            "livelihood_zone_name",
            "livelihood_zone_country",
            "livelihood_zone_country_name",
            "strategy_type",
            "strategy_type_label",
            "season",
            "season_name",
            "season_description",
            "season_type",
            "season_type_label",
            "product",
            "product_common_name",
            "product_description",
            "unit_of_measure",
            "unit_of_measure_description",
            "currency",
            "additional_identifier",
            # End LivelihoodStrategy
            "strategy",
            "strategy_label",
            "by_value",
        ]

    livelihood_zone_baseline = serializers.IntegerField(source="community.livelihood_zone_baseline.pk", read_only=True)
    livelihood_zone_name = serializers.CharField(
        source="community.livelihood_zone_baseline.livelihood_zone.name", read_only=True
    )
    livelihood_zone = serializers.CharField(
        source="community.livelihood_zone_baseline.livelihood_zone.pk", read_only=True
    )
    livelihood_zone_country = serializers.CharField(
        source="community.livelihood_zone_baseline.livelihood_zone.country.pk", read_only=True
    )
    livelihood_zone_country_name = serializers.CharField(
        source="community.livelihood_zone_baseline.livelihood_zone.country.name", read_only=True
    )
    source_organization = serializers.IntegerField(
        source="community.livelihood_zone_baseline.source_organization.pk", read_only=True
    )
    source_organization_name = serializers.CharField(
        source="community.livelihood_zone_baseline.source_organization.name", read_only=True
    )
    livelihood_zone_baseline_label = serializers.SerializerMethodField()

    def get_livelihood_zone_baseline_label(self, obj):
        return str(obj.community.livelihood_zone_baseline)

    additional_identifier = serializers.CharField(source="livelihood_strategy.additional_identifier", read_only=True)
    currency = serializers.CharField(source="livelihood_strategy.currency.pk", read_only=True)
    unit_of_measure = serializers.CharField(source="livelihood_strategy.unit_of_measure.pk", read_only=True)
    unit_of_measure_description = serializers.CharField(
        source="livelihood_strategy.unit_of_measure.description", read_only=True
    )
    product = serializers.CharField(source="livelihood_strategy.product.pk", read_only=True)
    product_common_name = serializers.CharField(source="livelihood_strategy.product.common_name", read_only=True)
    product_description = serializers.CharField(source="livelihood_strategy.product.description", read_only=True)
    season = serializers.IntegerField(source="livelihood_strategy.season.pk", read_only=True)
    season_name = serializers.CharField(source="livelihood_strategy.season.name", read_only=True)
    season_description = serializers.CharField(source="livelihood_strategy.season.description", read_only=True)
    season_type = serializers.CharField(source="livelihood_strategy.season.season_type", read_only=True)
    season_type_label = serializers.SerializerMethodField()
    wealth_group_percentage_of_households = serializers.FloatField(
        source="wealth_group.percentage_of_households", read_only=True
    )
    wealth_group_average_household_size = serializers.FloatField(
        source="wealth_group.average_household_size", read_only=True
    )
    wealth_group_category = serializers.CharField(source="wealth_group.wealth_group_category.pk", read_only=True)
    wealth_group_category_name = serializers.CharField(
        source="wealth_group.wealth_group_category.name", read_only=True
    )
    wealth_group_category_short_name = serializers.CharField(
        source="wealth_group.wealth_group_category.short_name", read_only=True
    )
    wealth_group_category_description = serializers.CharField(
        source="wealth_group.wealth_group_category.description", read_only=True
    )

    def get_season_type_label(self, obj):
        return obj.livelihood_strategy.season.get_season_type_display() if obj.livelihood_strategy.season else ""

    strategy_type = serializers.CharField(source="livelihood_strategy.strategy_type", read_only=True)
    strategy_type_label = serializers.SerializerMethodField()

    def get_strategy_type_label(self, obj):
        return obj.livelihood_strategy.get_strategy_type_display()

    community_name = serializers.CharField(source="community.name", read_only=True)
    strategy_label = serializers.SerializerMethodField()

    def get_strategy_label(self, obj):
        return obj.get_strategy_display()

    wealth_group_label = serializers.SerializerMethodField()

    def get_wealth_group_label(self, obj):
        return str(obj.wealth_group)


class LivelihoodActivitySummarySerializer(AggregatingSerializer):
    """
    Aggregated summary of LivelihoodActivity data for Baseline Wealth Groups.
    """

    class Meta:
        model = LivelihoodActivity
        fields = (
            "country",  # Country name
            "source_organization_name",
            "livelihood_zone",  # E.g. ML01, etc.
            "livelihood_zone_baseline_name",
            "reference_year_start_date",
            "reference_year_end_date",
            "valid_from_date",
            "valid_to_date",  # to display "is latest" / "is historic" in the UI for each ref yr
            "primary_livelihood_system",
            "livelihood_zone_baseline_description",
            "wealth_group_category",  # E.g. VP, P, M, B/O
            "wealth_group_category_name",
            "wealth_group_category_short_name",
            "wealth_group_category_ordering",
            "percentage_of_households",
            "percentage_of_population",
            "average_household_size",
            "currency",
            "population_source",
            "population_estimate",
            "product",  # cpc code for the Product
            "product_common_name",
            "season_name",
            "season_ordering",
            "additional_identifier",
            "strategy_type",  # CropProduction, etc.
            "scenario",  # baseline or response
            "id",  # Primary key of the LivelihoodActivity
            "season",  # Primary key of the Season
            "livelihood_strategy",  # Primary key of the LivelihoodStrategy
            "wealth_group",  # Primary key of the WealthGroup
            "livelihood_zone_baseline",  # Primary key of the LivelihoodZoneBaseline
            "source_organization",  # Primary key of the SourceOrganization
            "iso3166a2",  # Primary key of the Country, e.g. KE
        )

    aggregates = {
        "kcals_consumed": Sum,
        "income": Sum,
        "expenditure": Sum,
        "percentage_kcals": Sum,
        "total_income_as_percentage_kcals": Sum(
            (
                # Calories from Food Purchase aren't included in total income.
                # Cash Income is included and is counted as the percentage of
                # the cost of 100% kcals that it could buy. If we also
                # included the Food Purchase kcals we would be double-counting.
                Case(
                    When(strategy_type=Value(LivelihoodStrategyType.FOOD_PURCHASE), then=0.0),
                    default=Coalesce(F("percentage_kcals"), 0.0),
                )
                + (
                    Coalesce(F("income"), 0.0)
                    / (
                        F("wealth_group__average_household_size")
                        * F("wealth_group__livelihood_zone_baseline___annual_kcals_cost")
                    )
                )
            ),
            output_field=FloatField(),
        ),
        "total_income_as_cash": Sum(
            (
                (
                    # Calories from Food Purchase aren't included in total income.
                    # Cash Income is included and is counted as the percentage of
                    # the cost of 100% kcals that it could buy. If we also
                    # included the Food Purchase kcals we would be double-counting.
                    Case(
                        When(strategy_type=Value(LivelihoodStrategyType.FOOD_PURCHASE), then=0.0),
                        default=Coalesce(F("percentage_kcals"), 0.0),
                    )
                    * F("wealth_group__average_household_size")
                    * F("wealth_group__livelihood_zone_baseline___annual_kcals_cost")
                )
                + Coalesce(F("income"), 0.0)
            ),
            output_field=FloatField(),
        ),
    }

    slice_fields = {
        "product": "livelihood_strategy__product__cpc__istartswith",
        "strategy_type": "strategy_type__iexact",
    }
