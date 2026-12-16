"""
Models for managing HEA Baseline Surveys
"""

import datetime
import math
import numbers

from binary_database_files.models import File
from django.conf import settings
from django.contrib.auth.models import Group
from django.contrib.gis.db import models
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.serializers.json import DjangoJSONEncoder
from django.core.validators import MaxValueValidator, MinValueValidator, RegexValidator
from django.db.models import (
    Case,
    Count,
    Exists,
    ExpressionWrapper,
    F,
    Func,
    OuterRef,
    Q,
    Subquery,
    Sum,
    Value,
    When,
)
from django.db.models.functions import Coalesce, Lower, NullIf
from django.utils.functional import cached_property
from django.utils.translation import gettext_lazy as _
from model_utils.managers import InheritanceManager

import common.models as common_models
from common.fields import TranslatedField
from common.models import (
    ClassifiedProduct,
    Country,
    Currency,
    SearchQueryMixin,
    UnitOfMeasure,
    UnitOfMeasureConversion,
)
from common.utils import get_month_from_day_number
from metadata.models import (
    HazardCategory,
    LivelihoodActivityScenario,
    LivelihoodStrategyType,
    LivelihoodSystem,
    Market,
    Season,
    SeasonalActivityType,
    WealthCharacteristic,
    WealthGroupCategory,
)

# Sentinel for `cache.get(key, default)` so that a cached `None`/`0` result can be told apart from a cache miss.
_CACHE_MISS = object()


class AnnualKcalsCost(Func):
    """
    Calculate the annual cost per person of 100% of recommended kcals.

    This is required to calculate the combined food and income as kcals.

    It is defined as the cost of providing 100% of required kcals for the P
    Wealth Group divided by the average_household_size. The cost is
    calculated as the cost of Basket 2 (Other food survival) plus the cost
    of providing the remainder of kcals by purchasing the main staple. All
    costs are in the currency for the BSS.

    This calculation is based on the formulae in the Graphs worksheet.

    It is implemented as a SQL function so that it is available to the
    LivelihoodActivitySummaryViewSet.
    """

    function = "get_annual_kcals_cost"
    output_field = models.FloatField()


class SourceOrganizationManager(common_models.IdentifierManager):
    def get_by_natural_key(self, name):
        return self.get(name=name)


class SourceOrganization(common_models.Model):
    """
    An Organization that provides HEA Baselines.
    """

    name = common_models.NameField(max_length=200, unique=True)
    full_name = common_models.NameField(verbose_name=_("full name"), max_length=300, unique=True)
    description = common_models.DescriptionField()
    preview_groups = models.ManyToManyField(
        Group,
        blank=True,
        related_name="preview_source_organizations",
        verbose_name=_("Preview Groups"),
        help_text=_("Groups that can see this organization's baselines before their publication date"),
    )

    objects = SourceOrganizationManager()

    def natural_key(self):
        return (self.name,)

    class Meta:
        verbose_name = _("Source Organization")
        verbose_name_plural = _("Source Organizations")

    class ExtraMeta:
        identifier = ["name"]


class LivelihoodZoneQuerySet(SearchQueryMixin, models.QuerySet):
    """
    Searchable LivelihoodZones
    """

    def get_search_filter(self, search_term):
        return (
            Q(code__iexact=search_term)
            | Q(alternate_code__iexact=search_term)
            | Q(name_en__icontains=search_term)
            | Q(name_pt__icontains=search_term)
            | Q(name_es__icontains=search_term)
            | Q(name_fr__icontains=search_term)
            | Q(name_ar__icontains=search_term)
            | Q(description_en__icontains=search_term)
            | Q(description_pt__icontains=search_term)
            | Q(description_es__icontains=search_term)
            | Q(description_fr__icontains=search_term)
            | Q(description_ar__icontains=search_term)
        )


class LivelihoodZone(common_models.Model):
    """
    A geographical area within a Country in which people share broadly the same
    patterns of access to food and income, and have the same access to markets.

    Over time the livelihoods in the geographical area may change between one
    Baseline and the next, but if the group of people are the same then the
    Livelihood Zone is the same and both Baselines belong to the same
    Livelihood Zone.

    On the other hand, if the group of people between two Baselines are not the
    same, then they are for different Livelihood Zones and those Livelihood
    Zones must have different codes. For some historic Baselines, e.g. in
    Nigeria, the  same code may have been used for different locations and
    populations at different times. In that situation, the code should be
    revised when it is loaded into the database to include the reference year,
    so that we can distinguish, for example, between NG01-2012 and NG01-2017.
    """

    RESERVED_CODE_CHARACTER = "~"

    code = models.CharField(
        max_length=25,
        primary_key=True,
        validators=[
            RegexValidator(
                regex=RESERVED_CODE_CHARACTER,
                inverse_match=True,
                message=_("~ is a reserved character and cannot be used in a code. Use - instead, e.g. MG16-2025."),
            )
        ],
        verbose_name=_("code"),
        help_text=_("Primary identifier for the Livelihood Zone"),
    )
    alternate_code = models.CharField(
        max_length=25,
        blank=True,
        verbose_name=_("alternate code"),
        help_text=_(
            "Alternate identifier for the Livelihood Zone, typically a meaningful code based on the name of the Zone."
        ),  # NOQA: E501
    )
    name = TranslatedField(common_models.NameField(max_length=200))
    description = TranslatedField(common_models.DescriptionField())
    country = models.ForeignKey(Country, verbose_name=_("Country"), db_column="country_code", on_delete=models.PROTECT)
    objects = common_models.IdentifierManager.from_queryset(LivelihoodZoneQuerySet)()

    class Meta:
        verbose_name = _("Livelihood Zone")
        verbose_name_plural = _("Livelihood Zones")
        constraints = [
            # Create a case-insensitive unique constraint on the code
            models.UniqueConstraint(
                Lower("code"),
                name="baseline_livelihoodzone_code_lower_uniq",
            ),
            # Create a case-insensitive unique constraint on the country and the alternate code
            models.UniqueConstraint(
                "country",
                Lower("alternate_code"),
                condition=Q(alternate_code__isnull=False) & ~Q(alternate_code=""),
                name="baseline_livelihoodzone_country_alternate_code_lower_uniq",
            ),
            # Create a case-insensitive unique constraint on the name
            models.UniqueConstraint(
                Lower("name_en"),
                name="baseline_livelihoodzone_name_en_lower_uniq",
            ),
            models.UniqueConstraint(
                Lower("name_ar"),
                name="baseline_livelihoodzone_name_ar_lower_uniq",
                condition=~Q(name_ar=""),
            ),
            models.UniqueConstraint(
                Lower("name_es"),
                name="baseline_livelihoodzone_name_es_lower_uniq",
                condition=~Q(name_es=""),
            ),
            models.UniqueConstraint(
                Lower("name_fr"),
                name="baseline_livelihoodzone_name_fr_lower_uniq",
                condition=~Q(name_fr=""),
            ),
            models.UniqueConstraint(
                Lower("name_pt"),
                name="baseline_livelihoodzone_name_pt_lower_uniq",
                condition=~Q(name_pt=""),
            ),
        ]

    class ExtraMeta:
        identifier = ["code"]


# Grants access to all unpublished baselines, see LivelihoodZoneBaselineQuerySet.for_user
VIEW_UNPUBLISHED_PERMISSION = "baseline.view_unpublished_livelihoodzonebaseline"


class LivelihoodZoneBaselineQuerySet(models.QuerySet):
    """
    QuerySet for LivelihoodZoneBaseline that provides temporal filtering methods.
    """

    def published(self):
        """
        Return the baselines that have been published, i.e. that have a publication date of today or earlier.
        """
        return self.filter(publication_date__lte=datetime.datetime.now(datetime.timezone.utc).date())

    def for_user(self, user):
        """
        Return only the baselines this user may see.

        That is the published ones, plus unpublished ones granted globally by the
        `baseline.view_unpublished_livelihoodzonebaseline` permission, or through a preview group for the baseline
        or for its source organization.
        """
        if user.has_perm(VIEW_UNPUBLISHED_PERMISSION):
            return self
        visible = Q(publication_date__lte=datetime.datetime.now(datetime.timezone.utc).date())
        if user.is_authenticated:
            visible |= Q(preview_groups__user=user) | Q(source_organization__preview_groups__user=user)
        # The subquery avoids the duplicate rows that filtering on the many-to-many relationships would create
        return self.filter(pk__in=self.model.objects.filter(visible).values("pk"))

    def has_unpublished_for_user(self, user) -> bool:
        """
        Return True if this user can see any baseline that has not been published yet.

        When it returns False, the user sees the same baselines as an anonymous user, so their API responses can be
        cached and shared.
        """
        published = self.published().values("pk")
        return self.for_user(user).exclude(pk__in=published).exists()

    def with_baseline_average_household_size(self):
        """
        Annotate the average household size for the Baseline.

        Calculated as the mean of the average_household_size for the Baseline Wealth Groups,
        weighted by the percentage_of_households for each Baseline Wealth Group.
        """
        # Exclude P-FHH households from the baseline wealth groups because they are a subset of the P wealth group.
        baseline_wealth_groups = WealthGroup.objects.filter(
            livelihood_zone_baseline=OuterRef("pk"),
            community__isnull=True,
            percentage_of_households__isnull=False,
            percentage_of_households__gt=0,
            average_household_size__isnull=False,
        ).exclude(wealth_group_category__code="P-FHH")
        return self.annotate(
            baseline_average_household_size=Subquery(
                baseline_wealth_groups.values("livelihood_zone_baseline")
                .annotate(
                    weighted_average_household_size=Sum(F("percentage_of_households") * F("average_household_size"))
                    / Sum("percentage_of_households")
                )
                .values("weighted_average_household_size"),
                output_field=models.FloatField(),
            )
        )

    def with_poor_average_household_size(self):
        """
        Annotate the average household size for the Poor Baseline Wealth Group.

        Used by `LivelihoodZoneBaseline.poor_average_household_size` to avoid an
        additional query per instance when fetching multiple Baselines.
        """
        poor_wealth_groups = BaselineWealthGroup.objects.filter(
            livelihood_zone_baseline=OuterRef("pk"),
            wealth_group_category__code=WealthGroupCategory.POOR,
        )
        return self.annotate(
            _poor_average_household_size=Subquery(
                poor_wealth_groups.values("average_household_size")[:1],
                output_field=models.FloatField(),
            )
        )

    def with_bss_file_metadata(self):
        """
        Annotate BSS metadata from the corresponding database file.
        """
        bss_files = File.objects.filter(name=OuterRef("bss"))
        return self.annotate(
            _bss_file_content_hash=Subquery(bss_files.values("_content_hash")[:1], output_field=models.CharField()),
            _bss_file_created_datetime=Subquery(
                bss_files.values("created_datetime")[:1], output_field=models.DateTimeField()
            ),
            _bss_file_size=Subquery(bss_files.values("size")[:1], output_field=models.PositiveIntegerField()),
        )

    def filter_current(self, as_of_date=None):
        """
        Return a queryset filtered to the baselines that are valid as of the date specified.
        """
        if not as_of_date:
            as_of_date = datetime.date.today()
        return self.filter(
            (Q(valid_from_date__lte=as_of_date) | Q(valid_from_date__isnull=True))
            & (Q(valid_to_date__gte=as_of_date) | Q(valid_to_date__isnull=True))
        )

    def current_all(self, as_of_date=None):
        """
        Return all the baselines that are valid as of the date specified.
        """
        return self.filter_current(as_of_date).all()


class LivelihoodZoneBaselineManager(common_models.IdentifierManager.from_queryset(LivelihoodZoneBaselineQuerySet)):
    def get_by_natural_key(self, code: str, reference_year_end_date: str):
        return self.get(livelihood_zone__code=code, reference_year_end_date=reference_year_end_date)


class LivelihoodZoneBaseline(common_models.Model):
    """
    An HEA Baseline for a Livelihood Zone in a given reference year.

    Each LivelihoodZoneVersion contains the uploaded BSS that was used to
    create it.

    The reference year is a consumption year, the beginning and the end of the
    year depends on the livelihood zone. For non-Urban Livelihood Zones it is
    aligned with the Seasons.

    For agricultural and agropastoral Livelihood Zones, the reference year
    begins with the first month of the harvest and runs until the end of the
    lean season. For example, this is from October 2022 to September 2023 for
    the Sahel countries.

    For pastoralist Livelihood Zones, the reference year begins with the month
    in which the livestock have enough fodder (providing good milk yield) and
    runs until the end of lean season for livestock. Example from July 2022 to
    June 2023 for the Sahel countries.
    """

    class Language(models.TextChoices):
        # Choices are rendered to migrations, so we cannot base them dynamically on settings.LANGUAGES
        EN = "en", _("English")
        FR = "fr", _("French")
        ES = "es", _("Spanish")
        PT = "pt", _("Portuguese")
        AR = "ar", _("Arabic")

    name = TranslatedField(common_models.NameField(max_length=200))
    description = TranslatedField(common_models.DescriptionField())
    livelihood_zone = models.ForeignKey(
        LivelihoodZone, db_column="livelihood_zone_code", on_delete=models.RESTRICT, verbose_name=_("Livelihood Zone")
    )
    geography = models.MultiPolygonField(geography=True, dim=2, blank=True, null=True, verbose_name=_("geography"))
    simplified_geography = models.MultiPolygonField(
        geography=True,
        dim=2,
        blank=True,
        null=True,
        editable=False,
        verbose_name=_("simplified geography"),
        help_text=_(
            "A display-only copy of the geography with fewer vertices, simplified together with the neighbouring "
            "Livelihood Zone Baselines so that shared borders still match. Populated by the "
            "simplify_geographies management command."
        ),
    )

    primary_livelihood_system = models.ForeignKey(
        LivelihoodSystem,
        db_column="livelihood_system_code",
        on_delete=models.RESTRICT,
        verbose_name=_("Primary Livelihood System"),
    )
    source_organization = models.ForeignKey(
        SourceOrganization, on_delete=models.RESTRICT, verbose_name=_("Source Organization")
    )
    bss = models.FileField(upload_to="livelihoodzonebaseline/bss", verbose_name=_("BSS Excel file"))
    bss_language = models.CharField(
        choices=Language.choices, blank=True, null=True, max_length=10, verbose_name=_("BSS Language")
    )
    profile_report = TranslatedField(
        models.FileField(
            upload_to="livelihoodzonebaseline/profile_report",
            blank=True,
            null=True,
            verbose_name=_("Profile Report PDF file"),
        )
    )

    @cached_property
    def _bss_database_file(self):
        """
        Return the database file containing the BSS.
        """
        if not self.bss:
            return None
        try:
            return File.objects.only("size", "created_datetime", "_content_hash").get(name=self.bss.name)
        except File.DoesNotExist:
            return None

    @cached_property
    def bss_content_hash(self):
        """
        Return the persisted SHA-512 hash of the BSS content.
        """
        if hasattr(self, "_bss_file_content_hash"):
            return self._bss_file_content_hash
        return self._bss_database_file.content_hash if self._bss_database_file else None

    @cached_property
    def bss_uploaded_datetime(self):
        """
        Return the BSS database upload time rounded to the nearest second.
        """
        if hasattr(self, "_bss_file_created_datetime"):
            if not self._bss_file_created_datetime:
                return None
            return (self._bss_file_created_datetime + datetime.timedelta(microseconds=500_000)).replace(microsecond=0)
        if not self._bss_database_file:
            return None
        return (self._bss_database_file.created_datetime + datetime.timedelta(microseconds=500_000)).replace(
            microsecond=0
        )

    @cached_property
    def bss_size(self):
        """
        Return the size of the BSS in bytes.
        """
        if hasattr(self, "_bss_file_size"):
            return self._bss_file_size
        return self._bss_database_file.size if self._bss_database_file else None

    reference_year_start_date = models.DateField(
        verbose_name=_("Reference Year Start Date"),
        help_text=_("The first day of the month of the start month in the reference year"),
    )
    reference_year_end_date = models.DateField(
        verbose_name=_("Reference Year End Date"),
        help_text=_("The last day of the month of the end month in the reference year"),
    )
    valid_from_date = models.DateField(
        null=True,
        blank=True,
        verbose_name=_("Valid From Date"),
        help_text=_("The first day of the month that this baseline is valid from"),
    )
    valid_to_date = models.DateField(
        null=True,
        blank=True,
        verbose_name=_("Valid To Date"),
        help_text=_("The last day of the month that this baseline is valid until"),
    )
    data_collection_start_date = models.DateField(
        null=True,
        blank=True,
        verbose_name=_("Data Collection Start Date"),
        help_text=_("The first day of data collection period"),
    )
    data_collection_end_date = models.DateField(
        null=True,
        blank=True,
        verbose_name=_("Data Collection End Date"),
        help_text=_("The last day of the data collection period"),
    )
    publication_date = models.DateField(
        null=True,
        blank=True,
        verbose_name=_("Publication Date"),
        help_text=_("The day that the baseline was published"),
    )
    preview_groups = models.ManyToManyField(
        Group,
        blank=True,
        related_name="preview_livelihood_zone_baselines",
        verbose_name=_("Preview Groups"),
        help_text=_("Groups that can see this baseline before its publication date"),
    )
    # Although different organizations may choose to use alternate sources of
    # population data when conducting outcome analysis, it is common for the
    # organization that conducts the baseline survey to provide a population
    # estimate for the livelihood zone at the time of the baseline.
    # Organizations using other sources for the current estimated population
    # may prefer to use the estimate of the population from that source for the
    # reference year rather than the value stored in the here.
    population_source = models.CharField(
        max_length=120,
        blank=True,
        verbose_name=_("Population Source"),
        help_text=_("The data source for the Population Estimate, e.g. National Bureau of Statistics"),
    )
    population_estimate = models.PositiveIntegerField(
        blank=True,
        null=True,
        verbose_name=_("Population Estimate"),
        help_text=_("The estimated population of the Livelihood Zone during the reference year"),
    )
    currency = models.ForeignKey(
        Currency,
        db_column="currency_code",
        on_delete=models.PROTECT,
        verbose_name=_("Currency"),
        help_text=_("Default currency for income or expenditure from Livelihood Activities within this Baseline."),
    )
    # Derived field - always set by calculate_fields()
    _annual_kcals_cost = models.FloatField(
        blank=True,
        null=True,
        verbose_name=_("Annual kcals cost"),
        help_text=_("Annual cost per person of 100% of recommended kcals in the baseline currency."),
    )
    objects = LivelihoodZoneBaselineManager()

    def _get_annual_kcals_cost_sql(self):
        """
        Calculate the annual cost per person of 100% of recommended kcals.

        This method uses a stored SQL function and is used for troubleshooting.
        """
        if not self.pk:
            return None
        return (
            type(self)
            .objects.filter(pk=self.pk)
            .annotate(
                annual_kcals_cost=AnnualKcalsCost(
                    F("id"),
                    Value(WealthGroupCategory.POOR),
                )
            )
            .values_list("annual_kcals_cost", flat=True)
            .get()
        )

    def _get_poor_main_staple_category(self):
        """
        Get the main staple food Product Category for the Poor Wealth Group for this Livelihood Zone Baseline.
        """
        poor_main_staple = LivelihoodProductCategory.objects.filter(
            basket=LivelihoodProductCategory.ProductBasket.MAIN_STAPLE,
            baseline_livelihood_activity__wealth_group__livelihood_zone_baseline=self,
            baseline_livelihood_activity__wealth_group__wealth_group_category__code=WealthGroupCategory.POOR,
        ).select_related(
            "baseline_livelihood_activity__livelihood_strategy__product", "baseline_livelihood_activity__wealth_group"
        )
        if len(poor_main_staple) == 0:
            # No main staple defined
            return None
        elif len(poor_main_staple) > 1:
            raise ValueError(
                "Livelihood Zone Baseline %s contains more than one Main Staple: %s"
                % (
                    str(self),
                    ", ".join(x.baseline_livelihood_activity.livelihood_strategy.product_id for x in poor_main_staple),
                )
            )
        return poor_main_staple[0]

    @cached_property
    def poor_main_staple(self):
        poor_main_staple_category = self._get_poor_main_staple_category()
        if poor_main_staple_category is None:
            return None
        return poor_main_staple_category.baseline_livelihood_activity.livelihood_strategy.product

    def _get_poor_survival_non_food_summary(self):
        """
        Get the Survival Non-Food Basket for the Poor Wealth Group for this Livelihood Zone Baseline.
        """
        poor_survival_non_food = (
            LivelihoodProductCategory.objects.filter(
                basket=LivelihoodProductCategory.ProductBasket.SURVIVAL_NON_FOOD,
                baseline_livelihood_activity__wealth_group__livelihood_zone_baseline=self,
                baseline_livelihood_activity__wealth_group__wealth_group_category__code=WealthGroupCategory.POOR,
            )
            .with_allocation()
            .values(
                "baseline_livelihood_activity__wealth_group__id",
                "baseline_livelihood_activity__wealth_group__average_household_size",
            )
            .annotate(total_expenditure=Sum("allocated_expenditure"))
        )
        if not poor_survival_non_food:
            return None
        if len(poor_survival_non_food) > 1:
            raise ValueError(f"Found multiple Poor Wealth Groups with Livelihood Product Categories for {self}")
        return poor_survival_non_food[0]

    @cached_property
    def poor_survival_non_food_expenditure(self):
        poor_survival_non_food_summary = self._get_poor_survival_non_food_summary()
        if poor_survival_non_food_summary is None:
            return None
        return poor_survival_non_food_summary["total_expenditure"] or 0

    @cached_property
    def poor_average_household_size(self):
        """
        Return the average household size for the Poor Baseline Wealth Group.

        Uses the value annotated by `with_poor_average_household_size()` if
        present, otherwise queries the Poor Baseline Wealth Group directly.
        """
        if hasattr(self, "_poor_average_household_size"):
            return self._poor_average_household_size
        if not self.pk:
            return None
        return (
            BaselineWealthGroup.objects.filter(
                livelihood_zone_baseline=self,
                wealth_group_category__code=WealthGroupCategory.POOR,
            )
            .values_list("average_household_size", flat=True)
            .first()
        )

    def _get_annual_kcals_cost(self):
        """
        Calculate the annual cost per person of 100% of recommended kcals.

        This is required to calculate the combined food and income as kcals.

        It is defined as the cost of providing 100% of required kcals for the P
        Wealth Group divided by the average_household_size. The cost is
        calculated as the cost of Basket 2 (Other food survival) plus the cost
        of providing the remainder of kcals by purchasing the main staple. All
        costs are in the currency for the BSS.

        This calculation is based on the formulae in the Graphs worksheet.
        """
        if not self.pk:
            return None

        poor_main_staple_category = self._get_poor_main_staple_category()
        if poor_main_staple_category is None:
            return None

        poor_average_household_size = (
            poor_main_staple_category.baseline_livelihood_activity.wealth_group.average_household_size
        )
        if not poor_average_household_size:
            # Cannot calculate without household size
            return None

        if poor_main_staple_category.baseline_livelihood_activity.price is None:
            # Cannot calculate without the main staple price, e.g. if the Poor Livelihood Activity is empty in the BSS
            return None

        poor_survival_other_food = (
            LivelihoodProductCategory.objects.filter(
                basket=LivelihoodProductCategory.ProductBasket.SURVIVAL_OTHER_FOOD,
                baseline_livelihood_activity__wealth_group__livelihood_zone_baseline=self,
                baseline_livelihood_activity__wealth_group__wealth_group_category__code=WealthGroupCategory.POOR,
            )
            .with_allocation()
            .aggregate(
                total_percentage_kcals=Sum("allocated_percentage_kcals"),
                total_expenditure=Sum("allocated_expenditure"),
            )
        )
        # Use the kcals_per_unit from the BSS if there is one, otherwise the standard value for the product,
        # consistent with the get_annual_kcals_cost() database function
        main_staple_kcals_per_unit = (
            poor_main_staple_category.baseline_livelihood_activity.extra.get("product__kcals_per_unit")
            or poor_main_staple_category.baseline_livelihood_activity.livelihood_strategy.product.kcals_per_unit
        )
        if not main_staple_kcals_per_unit:
            # Cannot calculate without the main staple kcals_per_unit
            return None
        main_staple_percentage_kcals_required = 1 - (poor_survival_other_food["total_percentage_kcals"] or 0)
        main_staple_cost = (
            2100  # kcals per person per day
            * 365  # days per year
            * poor_average_household_size
            * main_staple_percentage_kcals_required
            / main_staple_kcals_per_unit
            * poor_main_staple_category.baseline_livelihood_activity.price
        )
        total_cost = main_staple_cost + (poor_survival_other_food["total_expenditure"] or 0)
        total_food_cost_per_person = total_cost / poor_average_household_size
        return total_food_cost_per_person

    @property
    def annual_kcals_cost(self):
        return self._annual_kcals_cost

    @classmethod
    def from_db(cls, db, field_names, values):
        """
        Load an instance and remember the geography it was loaded with.

        `save()` compares against this to detect a changed geography. It is unset when the geography was deferred.
        """
        instance = super().from_db(db, field_names, values)
        if "geography" in instance.__dict__:
            instance._loaded_geography = instance.geography
        return instance

    def calculate_fields(self):
        self._annual_kcals_cost = self._get_annual_kcals_cost()

    def save(self, *args, **kwargs):
        self.calculate_fields()
        self.full_clean(
            exclude=[field.name for field in self._meta.fields if isinstance(field, models.ForeignKey)],
            validate_unique=False,
        )

        # Make sure that _annual_kcals_cost is included in the update_fields if the update_fields argument is provided.
        update_fields = kwargs.get("update_fields")
        if update_fields is not None:
            kwargs["update_fields"] = set(update_fields) | {"_annual_kcals_cost"}

        # The simplified geography is derived from the geography, so clear it when the geography changes, otherwise
        # the GeoJSON API keeps serving the old boundary. The API then serves the full geography until the
        # simplify_geographies command runs again. A geography that was assigned without being loaded first is
        # treated as changed.
        if (
            not self._state.adding
            and "geography" in self.__dict__
            and (update_fields is None or "geography" in update_fields)
            and self.geography != getattr(self, "_loaded_geography", object())
        ):
            self.simplified_geography = None
            if update_fields is not None:
                kwargs["update_fields"] |= {"simplified_geography"}

        super().save(*args, **kwargs)
        if "geography" in self.__dict__:
            self._loaded_geography = self.geography
        self.clear_threshold_cache()

    def clear_threshold_cache(self):
        """
        Clear the cached Thresholds for the Wealth Groups in this Baseline.

        The Thresholds depend on the `annual_kcals_cost` and the Livelihood Product Categories
        for the Baseline, so they must be recalculated whenever the `annual_kcals_cost` is.
        """
        cache.delete_many(
            [
                key
                for wealth_group_id in self.wealth_groups.values_list("pk", flat=True)
                for key in WealthGroup.get_threshold_cache_keys(wealth_group_id)
            ]
        )

    def natural_key(self):
        try:
            return (self.livelihood_zone_id, self.reference_year_end_date.isoformat())
        except Exception:
            print(self.__dict__)
            raise

    class Meta:
        verbose_name = _("Livelihood Zone Baseline")
        verbose_name_plural = _("Livelihood Zone Baselines")
        permissions = [
            (
                "view_unpublished_livelihoodzonebaseline",
                _("Can view unpublished Livelihood Zone Baselines and their related data"),
            ),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=("livelihood_zone", "reference_year_end_date"),
                name="baseline_livelihoodzonebaseline_livelihood_zone_reference_year_end_date_uniq",
            ),
            # Create a case-insensitive unique constraint on the name
            models.UniqueConstraint(
                Lower("name_en"),
                "reference_year_end_date",
                name="baseline_livelihoodzonebaseline_name_en_lower_uniq",
            ),
            models.UniqueConstraint(
                Lower("name_ar"),
                "reference_year_end_date",
                name="baseline_livelihoodzonebaseline_name_ar_lower_uniq",
                condition=~Q(name_ar=""),
            ),
            models.UniqueConstraint(
                Lower("name_es"),
                "reference_year_end_date",
                name="baseline_livelihoodzonebaseline_name_es_lower_uniq",
                condition=~Q(name_es=""),
            ),
            models.UniqueConstraint(
                Lower("name_fr"),
                "reference_year_end_date",
                name="baseline_livelihoodzonebaseline_name_fr_lower_uniq",
                condition=~Q(name_fr=""),
            ),
            models.UniqueConstraint(
                Lower("name_pt"),
                "reference_year_end_date",
                name="baseline_livelihoodzonebaseline_name_pt_lower_uniq",
                condition=~Q(name_pt=""),
            ),
        ]


class LivelihoodZoneBaselineCorrectionManager(common_models.IdentifierManager):
    def get_by_natural_key(self, code: str, reference_year_end_date: str, worksheet_name: str, cell_range):
        return self.get(
            livelihood_zone_baseline__livelihood_zone__code=code,
            livelihood_zone_baseline__reference_year_end_date=reference_year_end_date,
            worksheet_name=worksheet_name,
            cell_range=cell_range,
        )


class LivelihoodZoneBaselineCorrection(common_models.Model):
    """
    A correction to the BSS of a Livelihood Zone Baseline.

    Each correction stores information about the changed data, including the worksheet name, cell range, previous and
    new values, the date of correction, the author of the correction, and a comment explaining the change.
    """

    class WorksheetName(models.TextChoices):
        WB = "WB", _("WB")
        DATA = "Data", _("Data")
        DATA2 = "Data2", _("Data2")
        DATA3 = "Data3", _("Data3")
        SUMM = "Summ", _("Summ")
        TIMELINE = "Timeline", _("Timeline")
        SEAS_CAL = "Seas Cal", _("Seas Cal")
        EXP_FACTORS = "Exp factors", _("Exp factors")
        GRAPHS = "Graphs", _("Graphs")

    livelihood_zone_baseline = models.ForeignKey(
        LivelihoodZoneBaseline,
        on_delete=models.CASCADE,
        related_name="corrections",
        verbose_name=_("Livelihood Zone Baseline"),
    )
    worksheet_name = models.CharField(max_length=20, choices=WorksheetName.choices, verbose_name=_("Worksheet name"))
    cell_range = models.CharField(max_length=20, verbose_name=_("Cell range"))
    previous_value = models.JSONField(
        blank=True, encoder=DjangoJSONEncoder, verbose_name=_("Previous value before correction")
    )
    value = models.JSONField(blank=True, encoder=DjangoJSONEncoder, verbose_name=_("Corrected value"))
    correction_date = models.DateTimeField(auto_now_add=True, verbose_name=_("Correction date"))
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, verbose_name=_("Correction author"))
    comment = models.TextField(
        max_length=255,
        verbose_name=_("Correction comments"),
        help_text=_("Required comment about the correction suggested"),
    )
    objects = LivelihoodZoneBaselineCorrectionManager()

    def natural_key(self):
        return (
            self.livelihood_zone_baseline.livelihood_zone_id,
            self.livelihood_zone_baseline.reference_year_end_date.isoformat(),
            self.worksheet_name,
            self.cell_range,
        )

    class Meta:
        verbose_name = _("Livelihood Zone Baseline Correction")
        verbose_name_plural = _("Livelihood Zone Baseline Corrections")
        constraints = [
            models.UniqueConstraint(
                fields=("livelihood_zone_baseline", "worksheet_name", "cell_range"),
                name="baseline_livelihoodzonebaselinecorrection_uniq",
            ),
        ]


class CommunityManager(common_models.IdentifierManager):
    def get_by_natural_key(self, code: str, reference_year_end_date: str, full_name: str):
        try:
            return self.get(
                livelihood_zone_baseline__livelihood_zone__code=code,
                livelihood_zone_baseline__reference_year_end_date=reference_year_end_date,
                full_name=full_name,
            )
        except Community.DoesNotExist:
            # Also try matching just the Community name instead of the full_name
            return self.get(
                livelihood_zone_baseline__livelihood_zone__code=code,
                livelihood_zone_baseline__reference_year_end_date=reference_year_end_date,
                name=full_name,
            )


class Community(common_models.Model):
    """
    A representative location within the Livelihood Zone whose population was
    surveyed to produce the Baseline.

    In a rural Livelihood Zone this is typically a Village. In an urban
    Livelihood Zone for a Francophone Country it might be a quartier within an
    arrondissement.
    """

    code = models.CharField(
        max_length=25,
        blank=True,
        null=True,
        verbose_name=_("Code"),
        help_text=_("A short identifier for the Community"),
    )
    name = common_models.NameField()
    full_name = common_models.NameField(
        max_length=200,
        verbose_name=_("Full Name"),
        help_text=_("The full name of the Community, including the parent administrative units."),
    )
    livelihood_zone_baseline = models.ForeignKey(
        LivelihoodZoneBaseline,
        on_delete=models.CASCADE,
        related_name="communities",
        verbose_name=_("Livelihood Zone Baseline"),
    )
    geography = models.GeometryField(geography=True, dim=2, blank=True, null=True, verbose_name=_("geography"))
    # Typicallly a number, but sometimes a code, e.g. SO03_NWA_26Nov15
    # See https://docs.google.com/spreadsheets/d/1wuXjjmQXW9qG5AV8MRKHVadrFUhleUGN/
    # If present, this can be used to validate the data reported for the Wealth Group (Form 4) interviews.
    interview_number = models.CharField(
        max_length=30,
        blank=True,
        null=True,
        verbose_name=_("Interview Number"),
        help_text=_("The interview number or interview code assigned to the Community"),
    )
    community_interview_date = models.DateField(
        blank=True,
        null=True,
        verbose_name=_("Community Interview Date"),
        help_text=_("The date that the Community Interview (Form 3) was conducted."),
    )
    wealth_group_interview_date = models.DateField(
        blank=True,
        null=True,
        verbose_name=_("Wealth Group Interview Date"),
        help_text=_("The date that the Wealth Group Interviews (Form 4) were conducted."),
    )
    aliases = models.JSONField(
        blank=True,
        null=True,
        verbose_name=_("aliases"),
        help_text=_("A list of alternate names for the community name for differently spelled values."),
    )
    objects = CommunityManager()

    def natural_key(self):
        return (
            self.livelihood_zone_baseline.livelihood_zone.code,
            self.livelihood_zone_baseline.reference_year_end_date.isoformat(),
            self.full_name,
        )

    class Meta:
        verbose_name = _("Community")
        verbose_name_plural = _("Communities")
        constraints = [
            # Create a case-insensitive unique constraint on the baseline and the full name.
            models.UniqueConstraint(
                "livelihood_zone_baseline",
                Lower("full_name"),
                name="baseline_community_livelihood_zone_baseline_full_name_lower_uniq",
            ),
            # Create a unique constraint on id and livelihood_zone_baseline, so that we can use it as a target for a
            # composite foreign key from Seasonal Activity, which in turn allows us to ensure that the Community
            # and the Baseline Seasonal Activity for a Seasonal Activity both have the same Livelihood Baseline.
            # We also use it as a target from WealthGroup when the Community is specified.
            models.UniqueConstraint(
                fields=["id", "livelihood_zone_baseline"],
                name="baseline_community_id_livelihood_zone_baseline_uniq",
            ),
        ]


class WealthGroupQuerySet(models.QuerySet):
    """
    QuerySet methods for WealthGroup.
    """

    def with_percentage_of_population(self):
        """
        Annotate each wealth group with its share of the baseline population.

        This copies the approach from the '% Population' section in the 'P' worksheet in the LIAS, weighting
        `percentage_of_households` by `average_household_size` because household size can vary by Wealth Group.
        """

        baseline_average_household_size = (
            LivelihoodZoneBaseline.objects.with_baseline_average_household_size()
            .filter(pk=OuterRef("livelihood_zone_baseline"))
            .values("baseline_average_household_size")
        )
        # The percentage of population is the percentage of households multiplied by the ratio of the
        # average household size for this Wealth Group relative to the weighted average household size across
        # all Baseline Wealth Groups for the Livelihood Zone Baseline.
        return self.annotate(
            percentage_of_population=ExpressionWrapper(
                F("percentage_of_households")
                * F("average_household_size")
                / Subquery(baseline_average_household_size, output_field=models.FloatField()),
                output_field=models.FloatField(),
            )
        )


class WealthGroupManager(common_models.IdentifierManager.from_queryset(WealthGroupQuerySet)):
    def get_by_natural_key(self, code: str, reference_year_end_date: str, wealth_group_category: str, full_name: str):
        if full_name:
            try:
                return self.get(
                    livelihood_zone_baseline__livelihood_zone__code=code,
                    livelihood_zone_baseline__reference_year_end_date=reference_year_end_date,
                    wealth_group_category__code=wealth_group_category,
                    community__full_name=full_name,
                )
            except WealthGroup.DoesNotExist:
                # Also try matching just the Community name instead of the full_name
                return self.get(
                    livelihood_zone_baseline__livelihood_zone__code=code,
                    livelihood_zone_baseline__reference_year_end_date=reference_year_end_date,
                    wealth_group_category__code=wealth_group_category,
                    community__name=full_name,
                )
        else:
            return self.get(
                livelihood_zone_baseline__livelihood_zone__code=code,
                livelihood_zone_baseline__reference_year_end_date=reference_year_end_date,
                wealth_group_category__code=wealth_group_category,
                community__isnull=True,
            )


class WealthGroup(common_models.Model):
    """
    Households within a Livelihood Zone with similar capacity to exploit the available food and income options.

    Typically, rural Livelihood Zones contain Very Poor, Poor, Medium and
    Better Off Wealth Groups.

    Note that although most Wealth Groups are based on income and assets,
    i.e. wealth, that is not always the case. For example female-headed
    households may be a surveyed Wealth Group.

    Implicit in the BSS 'WB' worksheet in Column B and the 'Data' worksheet in
    Row 3.
    """

    livelihood_zone_baseline = models.ForeignKey(
        LivelihoodZoneBaseline,
        on_delete=models.CASCADE,
        related_name="wealth_groups",
        verbose_name=_("Livelihood Zone Baseline"),
    )
    # If Community is specified then the Wealth Group represents the households
    # within that Community in the specified Wealth Group Category. If the Community
    # is null, then the Wealth Group represents the households with that
    # Wealth Group Category for the whole Livelihood Zone Baseline.
    community = models.ForeignKey(
        Community, blank=True, null=True, on_delete=models.CASCADE, verbose_name=_("Community")
    )
    wealth_group_category = models.ForeignKey(
        WealthGroupCategory,
        related_name="wealth_groups",
        db_column="wealth_group_category_code",
        on_delete=models.CASCADE,
        verbose_name=_("Wealth Group Category"),
        help_text=_("Wealth Group Category, e.g. Poor or Better Off"),
    )
    percentage_of_households = models.FloatField(
        blank=True,
        null=True,
        validators=[MinValueValidator(0)],
        verbose_name=_("Percentage of households"),
        help_text=_("Percentage of households in the Community or Livelihood Zone that are in this Wealth Group"),
    )
    average_household_size = models.FloatField(
        blank=True,
        null=True,
        validators=[common_models.validate_positive],
        verbose_name=_("Average household size"),
        help_text=_("Average number of people per household in this Wealth Group"),
    )

    @cached_property
    def household_annual_kcals_cost(self):
        annual_kcals_cost = self.livelihood_zone_baseline.annual_kcals_cost
        if annual_kcals_cost and self.average_household_size:
            return annual_kcals_cost * self.average_household_size

    @staticmethod
    def get_threshold_cache_keys(wealth_group_id: int) -> tuple[str, str]:
        """
        Return the cache keys for the Survival and Livelihoods Protection Thresholds for a Wealth Group.
        """
        return (
            f"wealth_group~{wealth_group_id}~survival_kcals",
            f"wealth_group~{wealth_group_id}~livelihoods_protection_kcals",
        )

    def _get_survival_threshold_as_percentage_kcals(self):
        """
        Calculate the Survival Threshold for the Wealth Group as a percentage of required household kcals.

        The Survival Threshold is the minimum level of food and income required
        for a household to meet basic food needs necessary for survival, without
        considering broader livelihood sustainability.

        It includes:
          * 100% of minimum energy (calorie) requirements for the household
          * the cost of essential non-food items required to support survival, such as:
              - Water for human consumption and basic hygiene
              - Fuel for cooking
              - Basic food preparation items (e.g., salt)

        The Survival Non-Food items are identified in Basket 3 of the Livelihood Product
        Categories for the Baseline.

        This basket is defined for the Poor Wealth Group, and other values use
        the same expenditure, scaled according to average household size.

        The Threshold is the sum of the `basket_percentage_kcals` for Baskets 1, 2 and 3, i.e. the Main Staple and
        Other food survival make up 100% of kcals, plus the Non-food survival expenditure converted to kcals. See
        `LivelihoodProductCategoryQuerySet.with_basket_contribution()`.
        """
        if (
            not self.livelihood_zone_baseline.annual_kcals_cost
            or not self.livelihood_zone_baseline.poor_average_household_size
        ):
            return None
        survival = (
            LivelihoodProductCategory.objects.for_wealth_group(self)
            .filter(
                basket__in=[
                    LivelihoodProductCategory.ProductBasket.MAIN_STAPLE,
                    LivelihoodProductCategory.ProductBasket.SURVIVAL_OTHER_FOOD,
                    LivelihoodProductCategory.ProductBasket.SURVIVAL_NON_FOOD,
                ]
            )
            .with_basket_contribution()
            .aggregate(
                total=Sum("basket_percentage_kcals"),
                non_food_count=Count("pk", filter=Q(basket=LivelihoodProductCategory.ProductBasket.SURVIVAL_NON_FOOD)),
            )
        )
        # The Survival Threshold can't be calculated if the Non-food survival basket hasn't been defined
        if not survival["non_food_count"]:
            return None
        return survival["total"]

    @cached_property
    def survival_threshold_as_percentage_kcals(self):
        key = self.get_threshold_cache_keys(self.pk)[0]
        # `None` is a valid result, so use a sentinel to distinguish "not cached" from "cached as None/0",
        # otherwise those results are never actually cached and get recalculated on every access.
        survival_threshold_as_percentage_kcals = cache.get(key, _CACHE_MISS)
        if survival_threshold_as_percentage_kcals is _CACHE_MISS:
            survival_threshold_as_percentage_kcals = self._get_survival_threshold_as_percentage_kcals()
            cache.set(key, survival_threshold_as_percentage_kcals, 60 * 60 * 24)
        return survival_threshold_as_percentage_kcals

    @cached_property
    def survival_threshold_as_cash(self):
        annual_kcals_cost = self.livelihood_zone_baseline.annual_kcals_cost
        if annual_kcals_cost and self.survival_threshold_as_percentage_kcals and self.average_household_size:
            return self.survival_threshold_as_percentage_kcals * self.average_household_size * annual_kcals_cost

    def _get_livelihoods_protection_threshold_as_percentage_kcals(self):
        """
        Calculate the Livelihoods Protection Threshold for the Wealth Group as a percentage of required household kcals.

        The Livelihoods Protection Threshold is the minimum level of food and income required
        for a household to meet basic food needs necessary for survival, and also to protect
        livelihoods and avoid negative coping strategies that will prevent the household from
        recovering after a shock.

        Examples of negative coping strategies include selling land or tools or so many animals
        that the herd size cannot recover.

        It includes:

          * The Survival Threshold, plus
          * The cost of maintaining basic livelihood assets and functions, such as:
              - Agricultural inputs (seeds, fertilizer, tools)
              - Livestock maintenance (feed, veterinary care)
              - Essential household expenditures:
              - Basic clothing
              - Soap and hygiene items
              - Education costs (e.g., school fees)
              - Basic healthcare

        The Livelihood Protection items are identified in Basket 4 of the Livelihood
        Product Categories for the Baseline. This Basket can contain some food items,
        but any kcals they contribute are excluded from the Livelihoods Protection Threshold.

        For Basket 4, some Livelihood Product Categories are defined separately for each
        Wealth Group because the `percentage_allocation_to_basket` varies by Wealth Group.
        For example, livestock expenditures such as drugs for animals vary according to
        the number of animals owned by the household.

        Other Livelihood Product Categories are defined only for the Poor Wealth Group,
        and the `percentage_allocaton_to_basket` and the `expenditure` (scaled by household size)
        is inherited for other Wealth Groups. For example, if Tea/Coffee/Cola is in the
        Livelihoods Protection Basket then the amount is inherited from the Poor wealth group,
        rather than based on typical consumption for the Wealth Group in the Reference Year.

        The Threshold is the Survival Threshold plus the sum of the `basket_percentage_kcals` for Basket 4. See
        `LivelihoodProductCategoryQuerySet.with_basket_contribution()` and `for_wealth_group()`.
        """
        if (
            not self.livelihood_zone_baseline.annual_kcals_cost
            or not self.survival_threshold_as_percentage_kcals
            or not self.average_household_size
        ):
            return None
        livelihoods_protection = (
            LivelihoodProductCategory.objects.for_wealth_group(self)
            .filter(basket=LivelihoodProductCategory.ProductBasket.LIVELIHOODS_PROTECTION)
            .with_basket_contribution()
            .aggregate(total=Sum("basket_percentage_kcals"))
        )
        return self.survival_threshold_as_percentage_kcals + (livelihoods_protection["total"] or 0)

    @cached_property
    def livelihoods_protection_threshold_as_percentage_kcals(self):
        key = self.get_threshold_cache_keys(self.pk)[1]
        # `None` is a valid result, so use a sentinel to distinguish "not cached" from "cached as None/0",
        # otherwise those results are never actually cached and get recalculated on every access.
        livelihoods_protection_threshold_as_percentage_kcals = cache.get(key, _CACHE_MISS)
        if livelihoods_protection_threshold_as_percentage_kcals is _CACHE_MISS:
            livelihoods_protection_threshold_as_percentage_kcals = (
                self._get_livelihoods_protection_threshold_as_percentage_kcals()
            )
            cache.set(key, livelihoods_protection_threshold_as_percentage_kcals, 60 * 60 * 24)
        return livelihoods_protection_threshold_as_percentage_kcals

    @cached_property
    def livelihoods_protection_threshold_as_cash(self):
        annual_kcals_cost = self.livelihood_zone_baseline.annual_kcals_cost
        if (
            annual_kcals_cost
            and self.livelihoods_protection_threshold_as_percentage_kcals
            and self.average_household_size
        ):
            return (
                self.livelihoods_protection_threshold_as_percentage_kcals
                * self.average_household_size
                * annual_kcals_cost
            )

    objects = WealthGroupManager()

    def calculate_fields(self):
        if self.community:
            self.livelihood_zone_baseline = self.community.livelihood_zone_baseline

    def save(self, *args, **kwargs):
        self.calculate_fields()
        # No need to enforce foreign keys or uniqueness because database constraints will do it anyway
        self.full_clean(
            exclude=[field.name for field in self._meta.fields if isinstance(field, models.ForeignKey)],
            validate_unique=False,
        )
        super().save(*args, **kwargs)

    def __str__(self):
        return (
            f"{str(self.community)} {str(self.wealth_group_category)}"
            if self.community
            else f"{str(self.livelihood_zone_baseline)} {str(self.wealth_group_category)}"
        )

    def natural_key(self):
        return (
            self.livelihood_zone_baseline.livelihood_zone_id,
            self.livelihood_zone_baseline.reference_year_end_date.isoformat(),
            self.wealth_group_category_id,
            self.community.full_name if self.community else "",
        )

    class Meta:
        verbose_name = _("Wealth Group")
        verbose_name_plural = _("Wealth Groups")
        ordering = [
            "livelihood_zone_baseline__livelihood_zone__code",
            "livelihood_zone_baseline__reference_year_end_date",
            "wealth_group_category__ordering",
            "community__name",
        ]
        indexes = [
            models.Index(
                fields=["livelihood_zone_baseline", "wealth_group_category"],
                name="wg_wealth_category_idx",
            ),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=("livelihood_zone_baseline", "wealth_group_category", "community"),
                name="baseline_wealthgroup_livelihood_zone_baseline_wealth_group_category_community_uniq",
            ),
            # Create a unique constraint on id and livelihood_zone_baseline, so that we can use it as a target for a
            # composite foreign key from Livelhood Activity, which in turn allows us to ensure that the Wealth Group
            # and the Livelihood Strategy for a Livelihood Activity both have the same Livelihood Baseline.
            models.UniqueConstraint(
                fields=["id", "livelihood_zone_baseline"],
                name="baseline_wealthgroup_id_livelihood_zone_baseline_uniq",
            ),
        ]


class BaselineWealthGroupManager(InheritanceManager):
    def get_queryset(self):
        return super().get_queryset().filter(community__isnull=True).select_subclasses()


class BaselineWealthGroup(WealthGroup):
    """
    Households within a Livelihood Zone with similar capacity to exploit the available food and income options.
    """

    objects = BaselineWealthGroupManager()

    def clean(self):
        if self.community:
            raise ValidationError(_("A Baseline Wealth Group cannot have a Community"))
        super().clean()

    class Meta:
        verbose_name = _("Baseline Wealth Group")
        verbose_name_plural = _("Baseline Wealth Groups")
        proxy = True


class CommunityWealthGroupManager(InheritanceManager):
    def get_queryset(self):
        return super().get_queryset().exclude(community__isnull=True).select_subclasses()


class CommunityWealthGroup(WealthGroup):
    """
    Households within a Community with similar capacity to exploit the available food and income options.
    """

    objects = CommunityWealthGroupManager()

    def clean(self):
        if not self.community:
            raise ValidationError(_("A Community Wealth Group must have a Community"))
        super().clean()

    class Meta:
        verbose_name = _("Community Wealth Group")
        verbose_name_plural = _("Community Wealth Groups")
        proxy = True


class WealthGroupCharacteristicValueManager(common_models.IdentifierManager):
    def get_by_natural_key(
        self,
        code: str,
        reference_year_end_date: str,
        wealth_group_category: str,
        wealth_characteristic: str,
        reference_type: str = "baseline_summary",
        product: str = "",
        full_name: str = "",
    ):
        criteria = {
            "wealth_characteristic__code": wealth_characteristic,
            "reference_type": reference_type,
            "wealth_group__livelihood_zone_baseline__livelihood_zone__code": code,
            "wealth_group__livelihood_zone_baseline__reference_year_end_date": reference_year_end_date,
            "wealth_group__wealth_group_category__code": wealth_group_category,
        }
        if product:
            criteria["product__cpc"] = product
        else:
            criteria["product__isnull"] = True
        if not full_name:
            criteria["wealth_group__community__isnull"] = True
            return self.get(**criteria)
        else:
            try:
                criteria["wealth_group__community__full_name"] = full_name
                return self.get(**criteria)
            except WealthGroupCharacteristicValue.DoesNotExist:
                # Also try matching just the Community name instead of the full_name
                del criteria["wealth_group__community__full_name"]
                criteria["wealth_group__community__name"] = full_name
                return self.get(**criteria)


class WealthGroupCharacteristicValue(common_models.Model):
    """
    An attribute of a Wealth Group such as the number of school-age children.

    Stored on the BSS 'WB' worksheet, which contains many values for each Wealth Characteristic.

    The first set of columns contain values from the Community Interviews (Form 3).
    The second set of columns contain values from the Wealth Group Interviews in each Community (Form 4).
    The third set of columns contain the summary value and range that is considered representative for the Baseline,
    and is derived from the Community and Wealth Group Interviews as part of the baseline process.

    A Wealth Group Characteristic Value for a Baseline Wealth Group is always a Summary,
    but a Characteristic Value for a Community Wealth Group could be either from a
    Community Interview (Form 3) or a Wealth Group Interview (Form 4) with members
    of that specific Wealth Group.

    A Wealth Group Characteristic Value may have a Product and/or a Unit of Measure. For example, Wealth
    Characteristics related to the numbers or livestock owned will have a Product indicating the type of livestock.
    """

    # Note that the current model doesn't support data collected from a Wealth Group (Form 4) interview about a
    # different Wealth Group. The Form 4 breakdown of percentage of households in each Wealth Category Type that
    # was provided by a Wealth Group includes estimates of the percentage of households in the other Wealth Groups.
    # This is the only data in the BSS that cannot be loaded as a result of the current structure. We could support
    # this data by storing both the assessed_wealth_group_category and the interviewee_wealth_group_category. However,
    # Save the Children have confirmed that the Form 4 breakdown of percentage of households in each Wealth Category
    # Type is generally considered unreliable, and that there is a principle that Wealth Groups are not reliable
    # reporters of data about Wealth Groups other than their own.

    class CharacteristicReference(models.TextChoices):
        COMMUNITY = "community_interview", _("Community Interview (Form 3)")
        WEALTH_GROUP = "wealth_group_interview", _("Wealth Group Interview (Form 4)")
        SUMMARY = "baseline_summary", _("Baseline Summary")

    wealth_group = models.ForeignKey(WealthGroup, on_delete=models.CASCADE, verbose_name=_("Wealth Group"))
    wealth_characteristic = models.ForeignKey(
        WealthCharacteristic,
        db_column="wealth_characteristic_code",
        on_delete=models.RESTRICT,
        verbose_name=_("Wealth Characteristic"),
    )
    reference_type = models.CharField(
        max_length=30,
        choices=CharacteristicReference.choices,
        db_index=True,
        verbose_name=_("Reference Type"),
        help_text=_(
            "The reference type of this Wealth Group Characteristic Value, such as a Community Interview (Form 3), "
            "Wealth Group Interview (Form 4) or the Baseline Summary"
        ),
    )
    product = models.ForeignKey(
        ClassifiedProduct,
        db_column="product_code",
        blank=True,
        null=True,
        on_delete=models.RESTRICT,
        verbose_name=_("Product"),
        help_text=_("Product, e.g. Cattle"),
        related_name="wealth_group_characteristic_values",
    )
    unit_of_measure = models.ForeignKey(
        UnitOfMeasure,
        db_column="unit_code",
        blank=True,
        null=True,
        on_delete=models.RESTRICT,
        verbose_name=_("Unit of Measure"),
        related_name="wealth_group_characteristic_values",
    )

    # Examples of the characteristics we need to support:
    # "has_motorcycle" (boolean)
    # "type_water" (one from well, faucet, river, etc.)
    # "main_cash_crops" (many from ClassifiedProduct, e.g. maize,coffee)
    # "land_area" (1 decimal point numeric value, maybe with a unit of measure, e.g. 10.3 acres)
    value = models.JSONField(
        verbose_name=_("value"), help_text=_("A single property value, eg, a float, str or list, not a dict of props.")
    )
    # The Summary value for a Baseline Wealth Group also contains a min and max value for the Wealth Characteristic
    # E..g. See CD09_Final 'WB':$AS:$AT
    min_value = models.JSONField(
        verbose_name=_("min_value"),
        blank=True,
        null=True,
        help_text=_("The minimum value of the possible range for this value."),
    )
    max_value = models.JSONField(
        verbose_name=_("max_value"),
        blank=True,
        null=True,
        help_text=_("The maximum value of the possible range for this value."),
    )

    objects = WealthGroupCharacteristicValueManager()

    def clean(self):
        # Validate `reference_type`
        if self.reference_type == self.CharacteristicReference.SUMMARY:
            if self.wealth_group.community:
                raise ValidationError(
                    _(
                        "A Wealth Group Characteristic Value from a Baseline Summary must be for a Baseline Wealth Group"  # NOQA: E501
                    )
                )
        elif not self.wealth_group.community:
            raise ValidationError(
                _("A Wealth Group Characteristic Value from a %(ref)s must be for a Community Wealth Group")
                % {"ref": self.CharacteristicReference(self.reference_type).label}
            )
        # Validate `product`
        if self.wealth_characteristic.has_product:
            if not self.product:
                raise ValidationError(
                    _("A Wealth Group Characteristic Value for %(charac)s must have a product")
                    % {"charac": self.wealth_characteristic}
                )
        elif self.product:
            raise ValidationError(
                _("A Wealth Group Characteristic Value for %(charac)s must not have a product")
                % {"charac": self.wealth_characteristic}
            )
        # Validate `unit_of_measure`
        if self.wealth_characteristic.has_unit_of_measure:
            if not self.unit_of_measure:
                raise ValidationError(
                    _("A Wealth Group Characteristic Value for %(charac)s must have a unit of measure")
                    % {"charac": self.wealth_characteristic}
                )
        elif self.unit_of_measure:
            raise ValidationError(
                _("A Wealth Group Characteristic Value for %(charac)s must not have a unit of measure")
                % {"charac": self.CharacteristicReference(self.reference_type).label}
            )
        # Validate `value` is between min_value and max_value, if either are numerics (strings eg "1" not validated)
        if (
            isinstance(self.min_value, numbers.Number)
            and isinstance(self.value, numbers.Number)
            and self.min_value > self.value
        ):
            raise ValidationError(_("Value must be higher than min_value."))
        if (
            isinstance(self.max_value, numbers.Number)
            and isinstance(self.value, numbers.Number)
            and self.max_value < self.value
        ):
            raise ValidationError(_("Value must be lower than max_value."))
        super().clean()

    def save(self, *args, **kwargs):
        # No need to enforce foreign keys or uniqueness because database constraints will do it anyway
        self.full_clean(
            exclude=[field.name for field in self._meta.fields if isinstance(field, models.ForeignKey)],
            validate_unique=False,
        )
        super().save(*args, **kwargs)

    def natural_key(self):
        return (
            self.wealth_group.livelihood_zone_baseline.livelihood_zone_id,
            self.wealth_group.livelihood_zone_baseline.reference_year_end_date.isoformat(),
            self.wealth_group.wealth_group_category_id,
            self.wealth_characteristic_id,
            self.reference_type,
            self.product_id if self.product_id else "",
            self.wealth_group.community.full_name if self.wealth_group.community else "",
        )

    class Meta:
        verbose_name = _("Wealth Characteristic Value")
        verbose_name_plural = _("Wealth Characteristic Values")
        constraints = [
            # Create a unique constraint on wealth_group, wealth_characteristic, product and reference_type.
            # We can only have one value from each reference_type (Form 3, Form 4, Summary) for each Wealth Group
            # for each Characteristic (including the Product if appropriate).
            models.UniqueConstraint(
                fields=["wealth_group", "wealth_characteristic", "reference_type", "product"],
                name="baseline_wealthgroupcharacteristicvalue_group_characteristic_reference_type_product_uniq",
            ),
        ]


class BaselineWealthGroupCharacteristicValueManager(InheritanceManager):
    def get_queryset(self):
        return super().get_queryset().filter(wealth_group__community__isnull=True).select_subclasses()


class BaselineWealthGroupCharacteristicValue(WealthGroupCharacteristicValue):
    """
    An attribute of a Baseline Wealth Group such as the number of school-age children.
    """

    objects = BaselineWealthGroupCharacteristicValueManager()

    def clean(self):
        if self.wealth_group.community:
            raise ValidationError(
                _("A Baseline Wealth Group Characteristic Value cannot be for a Community Wealth Group")
            )
        super().clean()

    class Meta:
        verbose_name = _("Baseline Wealth Group Characteristic Value")
        verbose_name_plural = _("Baseline Wealth Group Characteristic Values")
        proxy = True


class CommunityWealthGroupCharacteristicValueManager(InheritanceManager):
    def get_queryset(self):
        return super().get_queryset().exclude(wealth_group__community__isnull=True).select_subclasses()


class CommunityWealthGroupCharacteristicValue(WealthGroupCharacteristicValue):
    """
    An attribute of a Community Wealth Group such as the number of school-age children.
    """

    objects = CommunityWealthGroupCharacteristicValueManager()

    def clean(self):
        if not self.wealth_group.community:
            raise ValidationError(
                _("A Community Wealth Group Characteristic Value must be for a Community Wealth Group")
            )
        super().clean()

    class Meta:
        verbose_name = _("Community Wealth Group Characteristic Value")
        verbose_name_plural = _("Community Wealth Group Characteristic Values")
        proxy = True


class LivelihoodStrategyManager(common_models.IdentifierManager):
    def get_by_natural_key(
        self,
        code: str,
        reference_year_end_date: str,
        strategy_type: str,
        product: str = "",
        season: str = "",
        additional_identifier: str = "",
    ):
        criteria = {
            "livelihood_zone_baseline__livelihood_zone__code": code,
            "livelihood_zone_baseline__reference_year_end_date": reference_year_end_date,
            "strategy_type": strategy_type,
            "additional_identifier": additional_identifier,
        }
        if product:
            criteria["product__cpc"] = product
        else:
            criteria["product__isnull"] = True
        if season:
            criteria["season__name_en"] = season
            criteria["season__country"] = F("livelihood_zone_baseline__livelihood_zone__country")
        else:
            criteria["season__isnull"] = True

        return self.get(**criteria)


class LivelihoodStrategy(common_models.Model):
    """
    An activity undertaken by households in a Livelihood Zone that produces food or income or requires expenditure.

    A Livelihood Strategy is not necessarily used by all Wealth Groups within the Livelihood Zone.

    Implicit in the BSS 'Data' worksheet in Column A.
    """

    livelihood_zone_baseline = models.ForeignKey(
        LivelihoodZoneBaseline,
        on_delete=models.CASCADE,
        related_name="livelihood_strategies",
        verbose_name=_("Livelihood Zone Baseline"),
    )
    # This also acts as a discriminator column for LivelihoodActivity
    strategy_type = models.CharField(
        max_length=30,
        choices=LivelihoodStrategyType.choices,
        db_index=True,
        verbose_name=_("Strategy Type"),
        help_text=_("The type of livelihood strategy, such as crop production, or wild food gathering."),
    )
    # Season is optional to allow for Livelihood Strategies that have equal distribution across the year,
    # such as purchase of tea and sugar, or remittances.
    season = models.ForeignKey(Season, blank=True, null=True, on_delete=models.PROTECT, verbose_name=_("Season"))
    # Product is optional to allow for Livelihood Strategies that don't have an obvious Product.
    # For example, many of the labor types in OtherCaseIncome are very specific and won't benefit from being
    # Products if we don't have any other data to cross-reference them with.
    product = models.ForeignKey(
        ClassifiedProduct,
        db_column="product_code",
        blank=True,
        null=True,
        on_delete=models.PROTECT,
        verbose_name=_("Product"),
        help_text=_("Product, e.g. full fat milk"),
        related_name="livelihood_strategies",
    )
    unit_of_measure = models.ForeignKey(
        UnitOfMeasure,
        db_column="unit_code",
        blank=True,
        null=True,
        on_delete=models.PROTECT,
        verbose_name=_("Unit of Measure"),
        help_text=_("Unit used to measure production from this Livelihood Strategy"),
    )
    currency = models.ForeignKey(
        Currency,
        db_column="currency_code",
        on_delete=models.PROTECT,
        verbose_name=_("Currency"),
        help_text=_("Currency of income or expenditure from this Livelihood Strategy"),
    )
    # In many BSS they store separate data for Rainfed and Irrigated production of staple crops.
    additional_identifier = models.CharField(
        max_length=200,
        blank=True,
        verbose_name=_("Additional Identifer"),
        help_text=_("Additional text identifying the livelihood strategy"),
    )

    objects = LivelihoodStrategyManager()

    # List of Strategy Types that require a Product
    REQUIRES_PRODUCT = [
        LivelihoodStrategyType.MILK_PRODUCTION,
        LivelihoodStrategyType.BUTTER_PRODUCTION,
        LivelihoodStrategyType.MEAT_PRODUCTION,
        LivelihoodStrategyType.LIVESTOCK_SALE,
        LivelihoodStrategyType.CROP_PRODUCTION,
        LivelihoodStrategyType.WILD_FOOD_GATHERING,
        LivelihoodStrategyType.FISHING,
        LivelihoodStrategyType.HUNTING,
        LivelihoodStrategyType.FOOD_PURCHASE,
    ]

    # List of Strategy Types that require a Season
    REQUIRES_SEASON = [
        LivelihoodStrategyType.MILK_PRODUCTION,
        LivelihoodStrategyType.BUTTER_PRODUCTION,
    ]

    def clean(self):
        """
        Validate that product and season are not null for Livelihood Strategies that require them.
        """
        if self.strategy_type in self.REQUIRES_PRODUCT and not self.product:
            raise ValidationError(_("A %s Livelihood Strategy must have a Product" % self.strategy_type))
        if self.strategy_type in self.REQUIRES_SEASON and not self.season:
            raise ValidationError(_("A %s Livelihood Strategy must have a Season" % self.strategy_type))
        # All strategies require either a product or an additional identifier to distinguish them
        if not self.product and not self.additional_identifier:
            raise ValidationError(_("A Livelihood Strategy must have either a Product or an Additional Identifier"))

        super().clean()

    def save(self, *args, **kwargs):
        # No need to enforce foreign keys or uniqueness because database constraints will do it anyway
        self.full_clean(
            exclude=[field.name for field in self._meta.fields if isinstance(field, models.ForeignKey)],
            validate_unique=False,
        )
        super().save(*args, **kwargs)

    def natural_key(self):
        return (
            self.livelihood_zone_baseline.livelihood_zone_id,
            self.livelihood_zone_baseline.reference_year_end_date.isoformat(),
            self.strategy_type,
            self.product_id if self.product_id else "",
            self.season.name_en if self.season else "",
            self.additional_identifier,
        )

    class Meta:
        verbose_name = _("Livelihood Strategy")
        verbose_name_plural = _("Livelihood Strategies")
        constraints = [
            models.UniqueConstraint(
                fields=["livelihood_zone_baseline", "strategy_type", "season", "product", "additional_identifier"],
                name="baseline_livelihoodstrategy_uniq",
            ),
            # Create a unique constraint on id and livelihood_zone_baseline, so that we can use it as a target for a
            # composite foreign key from Livelhood Activity, which in turn allows us to ensure that the Wealth Group
            # and the Livelihood Strategy for a Livelihood Activity both have the same Livelihood Baseline.
            models.UniqueConstraint(
                fields=["id", "livelihood_zone_baseline"],
                name="baseline_livelihoodstrategy_id_livelihood_zone_baseline_uniq",
            ),
            # Create a unique constraint on id and season, so that we can use it as a target for a
            # composite foreign key from Seasonal Activity, which in turn allows us to ensure that the Livelihood
            # Strategy and the Baseline Seasonal Activity for a Seasonal Activity both have the same Season.
            models.UniqueConstraint(
                fields=["id", "season"],
                name="baseline_livelihoodstrategy_id_season_uniq",
            ),
        ]


class KeyParameterManager(common_models.IdentifierManager):
    def get_by_natural_key(
        self,
        code: str,
        reference_year_end_date: str,
        strategy_type: str,
        product: str,  # Key Parameters must be for a Strategy with a Product
        season: str = "",
        additional_identifier: str = "",
    ):
        criteria = {
            "livelihood_strategy__livelihood_zone_baseline__livelihood_zone__code": code,
            "livelihood_strategy__livelihood_zone_baseline__reference_year_end_date": reference_year_end_date,
            "livelihood_strategy__strategy_type": strategy_type,
            "livelihood_strategy__product__cpc": product,
            "livelihood_strategy__additional_identifier": additional_identifier,
        }
        if season:
            criteria["livelihood_strategy__season__name_en"] = season
            criteria["livelihood_strategy__season__country"] = F(
                "livelihood_strategy__livelihood_zone_baseline__livelihood_zone__country"
            )
        else:
            criteria["livelihood_strategy__season__isnull"] = True

        return self.get(**criteria)


class KeyParameter(common_models.Model):
    """
    A Livelihood Strategy selected from the Summ worksheet key parameters analysis for monitoring.

    By default a Key Parameter is a Livelihood Strategy contributes more than 5% of
    food + cash for two or more Wealth Groups, or more than 10% for a single Wealth Group

    If the Strategy meets this threshold for the Baseline then it is a Production Key Parameter,
    and the quantity produced or available should be monitored.  It the Strategy meets this
    threshold for the Response scenario then it is a Price Key Parameter and the price per unit
    should be monitored. If the Strategy meets the threshold in both the Baseline and Response
    scenarios then both quantity and price should be monitored.

    Note that the threshold is only a default and it is possible to have Key Parameters that don't
    meet the threshold. For example, a Strategy that provides the majority of income for VP or P
    households during the lean season may not reach 10% of annual income, but still be considered
    a Key Parameter.

    The Key Parameters section is typically between rows 931 and 1025 of the Summ worksheet.
    """

    livelihood_strategy = models.OneToOneField(
        LivelihoodStrategy,
        on_delete=models.CASCADE,
        related_name="key_parameter",
        verbose_name=_("Livelihood Strategy"),
    )
    monitor_quantity = models.BooleanField(default=False, verbose_name=_("Monitor Quantity"))
    monitor_price = models.BooleanField(default=False, verbose_name=_("Monitor Price"))

    objects = KeyParameterManager()

    def clean(self):
        # Key Parameters must be for a Strategy with a Product
        if not self.livelihood_strategy.product:
            raise ValidationError({"livelihood_strategy": _("Key Parameters must be for a Strategy with a Product")})
        super().clean()

    def save(self, *args, **kwargs):
        # No need to enforce foreign keys or uniqueness because database constraints will do it anyway
        self.full_clean(
            exclude=[field.name for field in self._meta.fields if isinstance(field, models.ForeignKey)],
            validate_unique=False,
        )
        super().save(*args, **kwargs)

    def natural_key(self):
        return self.livelihood_strategy.natural_key()

    class Meta:
        verbose_name = _("Key Parameter")
        verbose_name_plural = _("Key Parameters")


class LivelihoodActivityManager(common_models.IdentifierManager):
    def get_by_natural_key(
        self,
        code: str,
        reference_year_end_date: str,
        wealth_group_category: str,
        strategy_type: str,
        product: str = "",
        season: str = "",
        additional_identifier: str = "",
        full_name: str = "",
    ):
        criteria = {
            "livelihood_zone_baseline__livelihood_zone__code": code,
            "livelihood_zone_baseline__reference_year_end_date": reference_year_end_date,
            "wealth_group__wealth_group_category__code": wealth_group_category,
            "strategy_type": strategy_type,
            "livelihood_strategy__additional_identifier": additional_identifier,
        }
        if product:
            criteria["livelihood_strategy__product__cpc"] = product
        else:
            criteria["livelihood_strategy__product__isnull"] = True
        if season:
            criteria["livelihood_strategy__season__name_en"] = season
            criteria["livelihood_strategy__season__country"] = F("livelihood_zone_baseline__livelihood_zone__country")
        else:
            criteria["livelihood_strategy__season__isnull"] = True

        if not full_name:
            criteria["wealth_group__community__isnull"] = True
            return self.get(**criteria)
        else:
            try:
                criteria["wealth_group__community__full_name"] = full_name
                return self.get(**criteria)
            except WealthGroupCharacteristicValue.DoesNotExist:
                # Also try matching just the Community name instead of the full_name
                del criteria["wealth_group__community__full_name"]
                criteria["wealth_group__community__name"] = full_name
                return self.get(**criteria)


class LivelihoodActivity(common_models.Model):
    """
    An activity undertaken by households in a Wealth Group that produces food or income or requires expenditure.

    A Livelihood Activity contains the outputs of a Livelihood Strategy
    employed by a Wealth Group in a Community in the reference year, or the
    outputs of a Wealth Group representing the Baseline as a whole in either
    the reference year (the Baseline scenario) or in response to a shock (the
    Response scenario).

    Stored on the BSS 'Data' worksheet.
    """

    livelihood_strategy = models.ForeignKey(
        LivelihoodStrategy, on_delete=models.CASCADE, help_text=_("Livelihood Strategy")
    )
    # Inherited from Livelihood Strategy, the denormalization is necessary to
    # ensure that the Livelihood Strategy and the Wealth Group belong to the
    # same Livelihood Zone Baseline.
    livelihood_zone_baseline = models.ForeignKey(
        LivelihoodZoneBaseline,
        on_delete=models.CASCADE,
        related_name="livelihood_activities",
        verbose_name=_("Livelihood Zone Baseline"),
    )
    # Inherited from Livelihood Strategy to acts as a discriminator column.
    strategy_type = models.CharField(
        max_length=30,
        choices=LivelihoodStrategyType.choices,
        db_index=True,
        verbose_name=_("Strategy Type"),
        help_text=_("The type of livelihood strategy, such as crop production, or wild food gathering."),
    )
    scenario = models.CharField(
        max_length=20,
        choices=LivelihoodActivityScenario.choices,
        verbose_name=_("Scenario"),
        help_text=_("The scenario in which the outputs of this Livelihood Activity apply, e.g. baseline or response."),
    )
    wealth_group = models.ForeignKey(WealthGroup, on_delete=models.CASCADE, help_text=_("Wealth Group"))

    # Also used for the quantity received for the PaymentInKind and ReliefGiftsOther Livelihood Strategies
    quantity_produced = models.FloatField(blank=True, null=True, verbose_name=_("Quantity Produced"))
    quantity_purchased = models.FloatField(blank=True, null=True, verbose_name=_("Quantity Purchased"))
    quantity_sold = models.FloatField(blank=True, null=True, verbose_name=_("Quantity Sold/Exchanged"))
    quantity_other_uses = models.FloatField(blank=True, null=True, verbose_name=_("Quantity Other Uses"))
    # Can normally be calculated / validated as `quantity_produced + quantity_purchased - quantity_sold - quantity_other_uses`  # NOQA: E501
    # but there are exceptions, such as MilkProduction which also stores MilkProduction.quantity_butter_production
    quantity_consumed = models.FloatField(blank=True, null=True, verbose_name=_("Quantity Consumed"))

    price = models.FloatField(
        blank=True,
        null=True,
        validators=[common_models.validate_positive],
        verbose_name=_("Price"),
        help_text=_("Price per unit"),
    )
    # Can be calculated / validated as `quantity_sold * price` for livelihood strategies that involve the sale of
    # a proportion of the household's own production.
    income = models.FloatField(blank=True, null=True, help_text=_("Income"))
    # Can be calculated / validated as `quantity_purchased * price` for livelihood strategies that involve the purchase
    # of external goods or services.
    expenditure = models.FloatField(blank=True, null=True, help_text=_("Expenditure"))

    # Can normally be calculated  / validated as `quantity_consumed` * `livelihoodstrategy__product__kcals_per_unit`
    kcals_consumed = models.PositiveIntegerField(
        blank=True,
        null=True,
        verbose_name=_("Total kcals consumed"),
        help_text=_("Total kcals consumed by a household in the reference year from this livelihood strategy"),
    )
    # Can be calculated / validated as `total_kcals_consumed / DAILY_KCAL_REQUIRED (2100) / DAYS_PER_YEAR (365) / self.wealth_group.average_household_size`  # NOQA: E501
    # Note that although 2100 kcal per person per day is the WFP recommended amount,
    # some analyses may choose to use alternate thresholds and would need to calcuate
    # this value separately. For example, for program development some organizations
    # use 1900 kcal per person per day.
    # Stored as a decimal percentage, e.g. 0.25 for 25%. Note that there is no max value because
    # a B/O household could hypothetically generate more than 100% of required kcals.
    percentage_kcals = models.FloatField(
        blank=True,
        null=True,
        validators=[MinValueValidator(0)],
        verbose_name=_("Percentage of required kcals"),
        help_text=_("Percentage of annual household kcal requirement provided by this livelihood strategy"),
    )

    # The 'Graphs' worksheet in NE01(BIL) and MG2 adds a `qui?` lookup in
    # Column F that tracks which household members are primarily responsible
    # for Livelihood Strategies that generate food and income.
    # Not all BSS track this, and it isn't tracked for expenditures, so
    # the field must be `blank=True`. If it is collected, then it is found in
    # the BSS 'Graphs' worksheet in column F. See NE01(BIL) for an example.
    # In its current location it is documented at the Livelihood Strategy-level.
    # However, we know from dicussions with Save the Children that in reality
    # the labor provider varies by wealth group category. Therefore, we store
    # this against the LivelihoodActivity, typically for Summary Livelihood
    # Activities only, with the same value for each Summary Wealth Group. In
    # future we may collect this data as part of Form 4, and store it for every
    # Wealth Group.
    class HouseholdLaborProvider(models.TextChoices):
        MEN = "men", _("Mainly Men")
        WOMEN = "women", _("Mainly Women")
        CHILDREN = "children", _("Mainly Children")
        BOYS = "boys", _("Mainly Boys")
        GIRLS = "girls", _("Mainly Girls")
        ADULTS = "adults", _("Mainly Adults")
        ALL = "all", _("All Together")

        @classmethod
        def _missing_(cls, value):
            """
            Called when the value is missing from the enum
            """
            value_lower = str(value).lower()
            if hasattr(cls, "_aliases") and value_lower in cls._aliases:
                return cls(cls._aliases[value_lower])
            return None

        @classmethod
        def get_all_labels(cls):
            """
            Return all possible labels (canonical values + display labels + aliases) for pattern matching.
            """
            canonical_values = [value for value, _label in cls.choices]
            display_labels = [str(label) for _value, label in cls.choices]
            alias_labels = list(cls._aliases.keys()) if hasattr(cls, "_aliases") else []
            all_labels = canonical_values + display_labels + alias_labels
            return sorted(all_labels, key=len, reverse=True)

    HouseholdLaborProvider._aliases = {
        # French singular/plural for men
        "hommes": "men",
        "homme": "men",
        # French singular/plural for women
        "femmes": "women",
        "femme": "women",
        # French singular/plural for boys
        "garçons": "boys",
        "garçon": "boys",
        "garcons": "boys",  # without accent
        "garcon": "boys",  # without accent
        # French singular/plural for girls
        "filles": "girls",
        "fille": "girls",
        # French for adults
        "adultes": "adults",
        # Children combinations (boys/girls in any order)
        "boys/girls": "children",
        "girls/boys": "children",
        "garçons/filles": "children",
        "filles/garçons": "children",
        "garcons/filles": "children",  # without accent
        "filles/garcons": "children",  # without accent
        # Adults combinations (men/women in any order)
        "men/women": "adults",
        "women/men": "adults",
        "men & women": "adults",
        "women & men": "adults",
        "hommes/femmes": "adults",
        "femmes/hommes": "adults",
        "hommes & femmes": "adults",
        "femmes & hommes": "adults",
    }

    household_labor_provider = models.CharField(
        max_length=10, choices=HouseholdLaborProvider.choices, blank=True, verbose_name=_("Activity done by")
    )
    extra = models.JSONField(
        default=dict,
        blank=True,
        null=True,
        verbose_name=_("Extra attributes"),
        help_text=_("Additional attributes from the BSS for this Livelihood Activity"),
    )
    sort_key = models.CharField(
        max_length=400,
        blank=True,
        default="",
        editable=False,
        verbose_name=_("Sort Key"),
    )

    @cached_property
    def total_income_as_percentage_kcals(self):
        """
        The total food consumed and income received as percentage of required household kcals.
        """
        annual_kcals_cost = self.livelihood_zone_baseline.annual_kcals_cost
        percentage_kcals = self.percentage_kcals or 0
        income = self.income or 0
        if self.wealth_group.average_household_size:
            if self.strategy_type == LivelihoodStrategyType.FOOD_PURCHASE:
                # Calories from Food Purchase aren't included in total income.
                # Cash Income is included and is counted as the percentage of
                # the cost of 100% kcals that it could buy. If we also
                # included the Food Purchase kcals we would be double-counting.
                return 0
            else:
                return (
                    percentage_kcals + (income / (self.wealth_group.average_household_size * annual_kcals_cost))
                    if annual_kcals_cost
                    else None
                )

    @cached_property
    def total_income_as_cash(self):
        """
        The total food consumed and income received as an amount in the BSS currency.
        """
        annual_kcals_cost = self.livelihood_zone_baseline.annual_kcals_cost
        percentage_kcals = self.percentage_kcals or 0
        income = self.income or 0
        if self.wealth_group.average_household_size:
            if self.strategy_type == LivelihoodStrategyType.FOOD_PURCHASE:
                # Calories from Food Purchase aren't included in total income.
                # Cash Income is included and is counted as the percentage of
                # the cost of 100% kcals that it could buy. If we also
                # included the Food Purchase kcals we would be double-counting.
                return 0
            else:
                return (
                    (percentage_kcals * self.wealth_group.average_household_size * annual_kcals_cost) + income
                    if annual_kcals_cost
                    else None
                )

    objects = LivelihoodActivityManager()

    def calculate_fields(self):
        self.livelihood_zone_baseline = self.livelihood_strategy.livelihood_zone_baseline
        self.strategy_type = self.livelihood_strategy.strategy_type
        baseline = self.livelihood_zone_baseline
        strategy = self.livelihood_strategy
        wealthgroup = self.wealth_group
        self.sort_key = "~".join(
            [
                baseline.livelihood_zone_id,
                baseline.reference_year_end_date.isoformat(),
                str(wealthgroup.wealth_group_category.ordering or 0).zfill(5),
                self.strategy_type,
                strategy.season.name_en if strategy.season else "",
                strategy.product_id if strategy.product_id else "",
                strategy.additional_identifier[:50],
                (wealthgroup.community.full_name if wealthgroup.community else "")[:50],
                self.scenario,
            ]
        )

    # These formulae are copied directly from the BSS cells:

    def validate_quantity_produced(self):
        """
        Validate the quantity_produced.

        In for many LivelihoodActivity subclasses the quantity_produced cannot
        be calculated from the data in the Baseline. In those cases this
        validation passes automatically.

        However, some LivelihoodActivity subclasses, such as MilkProduction,
        MeatProduction, etc. have additional fields that allow the
        quantity_produced to be validated. This method is overwritten in those
        subclasses.
        """
        pass

    def validate_quantity_purchased(self):
        """
        Validate the quantity_purchased.

        In most LivelihoodActivity subclasses the quantity_purchased is not used
        and this validation passes.

        However, FoodPurchase has additional fields that allow the quantity_purchased
        to be validated. This method is overwritten in that subclass.
        """
        pass

    def validate_quantity_consumed(self):
        # Default to 0 if any of the quantities are None
        quantity_produced = self.quantity_produced or 0
        quantity_purchased = self.quantity_purchased or 0
        quantity_sold = self.quantity_sold or 0
        quantity_other_uses = self.quantity_other_uses or 0
        try:
            quantity_butter_production = self.quantity_butter_production or 0
        except AttributeError:
            # Only MilkProduction has quantity_butter_production
            quantity_butter_production = 0

        # Calculate the expected quantity_consumed with default values considered
        expected_quantity_consumed = (
            quantity_produced + quantity_purchased - quantity_sold - quantity_other_uses - quantity_butter_production
        )

        # Check if the actual quantity_consumed matches the expected quantity_consumed
        if self.quantity_consumed and not math.isclose(self.quantity_consumed, expected_quantity_consumed):
            if quantity_butter_production:
                message = "Quantity consumed for Milk Production must be quantity produced + quantity purchased - quantity sold - quantity used for butter production - quantity used for other things"  # NOQA: E501
            else:
                message = "Quantity consumed for a Livelihood Activity must be quantity produced + quantity purchased - quantity sold - quantity used for other things"  # NOQA: E501
            raise ValidationError(_(message))

    def validate_income(self):
        """
        Validate that the income is the quantity sold multiplied by the price.

        Some BSSs contain a typed income and a typed price that was rounded to 2
        decimal places from income / quantity sold, e.g. 178000 / 454 = 392.0705...
        entered as 392.07. So we also accept the income if the price is within
        rounding distance of income / quantity sold. The additional relative
        tolerance prevents the rounding allowance from accepting large errors
        for products with very low prices.
        """
        if self.income and self.quantity_sold is not None and self.price is not None:
            if math.isclose(self.income, self.quantity_sold * self.price):
                return
            if self.quantity_sold:
                expected_price = self.income / self.quantity_sold
                if math.isclose(self.price, expected_price, rel_tol=0, abs_tol=0.005) and math.isclose(
                    self.price, expected_price, rel_tol=0.01
                ):
                    return
            raise ValidationError(_("Income for a Livelihood Activity must be quantity sold multiplied by price"))

    def validate_expenditure(self):
        """
        Validate the expenditure.

        In for many LivelihoodActivity subclasses the quantity_produced is the
        result of labor rather than expenditure. In those cases this validation
        passes automatically.

        However, some LivelihoodActivity subclasses, such as FoodPurchase and
        OtherPurchase, involve spending money to acquire the item, in which
        case we must validate that expenditure = quantity_purchased * price
        """
        quantity_produced_or_purchased = self.quantity_produced or self.quantity_purchased or 0
        price = self.price or 0
        expenditure = self.expenditure or 0

        if self.expenditure and not math.isclose(expenditure, quantity_produced_or_purchased * price):
            raise ValidationError(
                _(
                    "Expenditure for a Livelihood Activity must be quantity produced or quantity purchased multiplied by price"
                )
            )

    def validate_kcals_consumed(self):
        if self.kcals_consumed and self.quantity_consumed and self.livelihood_strategy.product.kcals_per_unit:
            try:
                conversion_factor = UnitOfMeasureConversion.objects.get_conversion_factor(
                    from_unit=self.livelihood_strategy.unit_of_measure,
                    to_unit=self.livelihood_strategy.product.unit_of_measure,
                )
            except UnitOfMeasureConversion.DoesNotExist:
                raise ValidationError(
                    _(
                        "No conversion factor found from unit %(from_unit)s for Livelihood Activity to unit %(to_unit)s for Product %(product)s for calculating kcals consumed."  # NOQA: E501
                    )
                    % {
                        "from_unit": self.livelihood_strategy.unit_of_measure,
                        "to_unit": self.livelihood_strategy.product.unit_of_measure,
                        "product": self.livelihood_strategy.product,
                    }
                )
            if not math.isclose(
                self.kcals_consumed,
                self.quantity_consumed * conversion_factor * self.livelihood_strategy.product.kcals_per_unit,
            ):
                raise ValidationError(
                    _(
                        "Kcals consumed for a Livelihood Activity must be quantity consumed multiplied by kcals per unit"
                    )
                )

    def validate_strategy_type(self):
        if (
            type(self) not in {LivelihoodActivity, BaselineLivelihoodActivity, ResponseLivelihoodActivity}
            and self.strategy_type != self._meta.object_name
        ):
            raise ValidationError(
                _(
                    f"Incorrect Livelihood Activity strategy type. Found {self.strategy_type}. Expected {self._meta.object_name}."  # NOQA: E501
                )
            )

    def validate_livelihood_zone_baseline(self):
        if not (
            self.wealth_group.livelihood_zone_baseline
            == self.livelihood_strategy.livelihood_zone_baseline
            == self.livelihood_zone_baseline
        ):
            raise ValidationError(
                _(
                    "Wealth Group and Livelihood Strategy for a Livelihood Activity must belong to the same Livelihood Zone Baseline"  # NOQA: E501
                )
            )

    def clean(self):
        self.validate_livelihood_zone_baseline()
        self.validate_strategy_type()
        self.validate_quantity_produced()
        self.validate_quantity_purchased()
        self.validate_quantity_consumed()
        self.validate_income()
        self.validate_expenditure()
        self.validate_kcals_consumed()
        super().clean()

    def save(self, *args, **kwargs):
        self.calculate_fields()
        # No need to enforce foreign keys or uniqueness because database constraints will do it anyway
        self.full_clean(
            exclude=[field.name for field in self._meta.fields if isinstance(field, models.ForeignKey)],
            validate_unique=False,
        )
        super().save(*args, **kwargs)

    def natural_key(self):
        return (
            self.livelihood_zone_baseline.livelihood_zone_id,
            self.livelihood_zone_baseline.reference_year_end_date.isoformat(),
            self.wealth_group.wealth_group_category_id,
            self.strategy_type,
            self.livelihood_strategy.product_id if self.livelihood_strategy.product_id else "",
            self.livelihood_strategy.season.name_en if self.livelihood_strategy.season else "",
            self.livelihood_strategy.additional_identifier,
            self.wealth_group.community.full_name if self.wealth_group.community else "",
        )

    class Meta:
        verbose_name = _("Livelihood Activity")
        verbose_name_plural = _("Livelihood Activities")
        indexes = [
            models.Index(fields=["sort_key"], name="activity_sort_key_idx"),
            models.Index(fields=["livelihood_zone_baseline", "sort_key"], name="activity_lzb_sort_key_idx"),
        ]
        constraints = [
            # @TODO Add constraints either declared here or in a custom migration that target the composite foreign
            # keys for Wealth Group and Livelihood Strategy that include the livelihood_zone_baseline.
        ]

    class ExtraMeta:
        identifier = ["livelihood_strategy", "wealth_group", "scenario"]


class BaselineLivelihoodActivityManager(InheritanceManager, LivelihoodActivityManager):
    def get_queryset(self):
        return (
            super()
            .get_queryset()
            .filter(wealth_group__community__isnull=True, scenario=LivelihoodActivityScenario.BASELINE)
            .select_subclasses()
        )


class BaselineLivelihoodActivity(LivelihoodActivity):
    """
    An activity undertaken by households in a Wealth Group that produces food or income or requires expenditure.

    A Baseline Livelihood Activity contains the outputs of a Livelihood Strategy
    employed by a Wealth Group representing the Baseline as a whole during the
    reference year.

    Stored on the BSS 'Data' worksheet.
    """

    objects = BaselineLivelihoodActivityManager()

    def clean(self):
        if self.scenario != LivelihoodActivityScenario.BASELINE:
            raise ValidationError(_("A Baseline Livelihood Activity must use the Baseline Scenario"))
        super().clean()

    class Meta:
        verbose_name = _("Baseline Livelihood Activity")
        verbose_name_plural = _("Baseline Livelihood Activities")
        proxy = True


class ResponseLivelihoodActivityManager(InheritanceManager, LivelihoodActivityManager):
    def get_queryset(self):
        return (
            super()
            .get_queryset()
            .filter(wealth_group__community__isnull=True, scenario=LivelihoodActivityScenario.RESPONSE)
            .select_subclasses()
        )


class ResponseLivelihoodActivity(LivelihoodActivity):
    """
    An activity undertaken by households in a Wealth Group that produces food or income or requires expenditure.

    A Response Livelihood Activity contains the outputs of a Livelihood Strategy
    employed by a Wealth Group representing the Baseline as a whole during the
    response to a shock.

    Stored on the BSS 'Summ' worksheet.

    The income, expenditure and/or percentage_kcals for the Response Livelihood Activities
    are calculated from the ExpandabilityFactors (stored in the 'Exp factors' worksheet).
    The expandability factors, at least in early BSS (e.g. BF01~2011), are stored for
    categories (e.g. Pulses) that don't have a clear text lookup with the Livelihood Activity
    labels (e.g. 'Niébé nom du mesure') and instead rely on the absolute cell references:
    the comment on Data!A478 says "reserved for the main pulse". This makes it more reliable
    to load the Response Activity by reading the Summ worksheet than by loading the
    Expandability Factors and then calculating the Response.

    Baseline Activities that don't have any income, expenditure or percentage_kcals are
    not stored. However, Response Activities that are purchases may have 0 values because
    in response to a shock households may stop purchasing that item. Note that this
    doesn't apply to production activities because Response Activities in the Baseline
    assume normal or higher production - the expansion of an activity to make up for a
    shortfall elsewhere. Reductions in production activities resulting from a specific
    shock is part of Outcome Analysis.
    """

    # Note that the ResponseLivelihoodActivity contains the full set of attributes
    # for the Activity, including those values that are not explicitly entered
    # in the 'Summ' worksheet because they are implicitly inherited from the
    # matching BaselineLivelihoodActivity.
    objects = ResponseLivelihoodActivityManager()

    def clean(self):
        if self.scenario != LivelihoodActivityScenario.RESPONSE:
            raise ValidationError(_("A Response Livelihood Activity must use the Response Scenario"))
        super().clean()

    class Meta:
        verbose_name = _("Response Livelihood Activity")
        verbose_name_plural = _("Response Livelihood Activities")
        proxy = True


class LivelihoodProductCategoryQuerySet(models.QuerySet):
    """
    Livelihood Product Categories with the calculations for the contribution to each Basket.

    These calculations are the single source for the Survival and Livelihoods Protection
    Thresholds calculated by the Wealth Group, and for the Threshold components returned
    by the API.
    """

    def with_allocation(self):
        """
        Annotate the amounts from the Baseline Livelihood Activity, and the amounts allocated to the Basket.

        The allocated amounts treat a missing `percentage_kcals` or `expenditure` as zero.
        """
        return self.annotate(
            activity_percentage_kcals=F("baseline_livelihood_activity__percentage_kcals"),
            activity_expenditure=F("baseline_livelihood_activity__expenditure"),
        ).annotate(
            allocated_percentage_kcals=ExpressionWrapper(
                Coalesce(F("activity_percentage_kcals"), Value(0.0)) * F("percentage_allocation_to_basket"),
                output_field=models.FloatField(),
            ),
            allocated_expenditure=ExpressionWrapper(
                Coalesce(F("activity_expenditure"), Value(0.0)) * F("percentage_allocation_to_basket"),
                output_field=models.FloatField(),
            ),
        )

    def with_basket_contribution(self):
        """
        Annotate the contribution of each Livelihood Product Category to the Threshold for its Basket.

        The `basket_percentage_kcals` is the contribution as a percentage of the kcals required by the household:

          * Basket 1 (Main Staple): the remainder of the 100% kcals requirement after Basket 2 (Other food survival)
            for the Poor Wealth Group.
          * Basket 2 (Other food survival): the allocated `percentage_kcals`.
          * Basket 3 (Non-food survival): the allocated `expenditure`, converted to kcals.
          * Basket 4 (Livelihoods Protection): the allocated `expenditure`, converted to kcals, less the allocated
            `percentage_kcals`, because those kcals are already included in the 100% kcals requirement for Survival.

        Expenditure is converted to kcals using the `annual_kcals_cost` for the Baseline and the average household
        size of the Wealth Group for the Livelihood Product Category. When that is the Poor Wealth Group, the
        result also applies to other Wealth Groups, because their expenditure is scaled according to their
        average household size, which gives the same percentage of kcals.
        """
        poor_survival_other_food_percentage_kcals = (
            LivelihoodProductCategory.objects.filter(
                basket=LivelihoodProductCategory.ProductBasket.SURVIVAL_OTHER_FOOD,
                baseline_livelihood_activity__livelihood_zone_baseline=OuterRef(
                    "baseline_livelihood_activity__livelihood_zone_baseline"
                ),
                baseline_livelihood_activity__wealth_group__wealth_group_category=WealthGroupCategory.POOR,
                baseline_livelihood_activity__wealth_group__community__isnull=True,
            )
            .with_allocation()
            .values("baseline_livelihood_activity__livelihood_zone_baseline")
            .annotate(total=Sum("allocated_percentage_kcals"))
            .values("total")
        )
        return (
            self.with_allocation()
            .annotate(
                allocated_expenditure_as_percentage_kcals=ExpressionWrapper(
                    F("allocated_expenditure")
                    / NullIf(
                        F("baseline_livelihood_activity__wealth_group__average_household_size")
                        * F("baseline_livelihood_activity__livelihood_zone_baseline___annual_kcals_cost"),
                        Value(0.0),
                    ),
                    output_field=models.FloatField(),
                ),
            )
            .annotate(
                basket_percentage_kcals=Case(
                    When(
                        basket=LivelihoodProductCategory.ProductBasket.MAIN_STAPLE,
                        then=Value(1.0)
                        - Coalesce(
                            Subquery(poor_survival_other_food_percentage_kcals),
                            Value(0.0),
                            output_field=models.FloatField(),
                        ),
                    ),
                    When(
                        basket=LivelihoodProductCategory.ProductBasket.SURVIVAL_OTHER_FOOD,
                        then=F("allocated_percentage_kcals"),
                    ),
                    When(
                        basket=LivelihoodProductCategory.ProductBasket.SURVIVAL_NON_FOOD,
                        then=F("allocated_expenditure_as_percentage_kcals"),
                    ),
                    When(
                        basket=LivelihoodProductCategory.ProductBasket.LIVELIHOODS_PROTECTION,
                        then=F("allocated_expenditure_as_percentage_kcals") - F("allocated_percentage_kcals"),
                    ),
                    output_field=models.FloatField(),
                ),
            )
        )

    def _applies_to_wealth_group_category(self, wealth_group_category, inner_wealth_group_category):
        """
        Return a filter for the Livelihood Product Categories that apply to the Thresholds for a Wealth Group Category.

        Baskets 1, 2 and 3 are defined for the Poor Wealth Group and apply to all Wealth Groups.

        Basket 4 can be defined for each Wealth Group. A Wealth Group uses its own Livelihood Product Category
        where it has one, and inherits the Poor Livelihood Product Category for the same Livelihood Strategy where
        it doesn't.

        `wealth_group_category` is the Wealth Group Category to filter on, and `inner_wealth_group_category` is
        the same value expressed so that it can be used inside a subquery, i.e. a constant or an `OuterRef`.
        """
        source_wealth_group_category = "baseline_livelihood_activity__wealth_group__wealth_group_category"
        own_livelihoods_protection = LivelihoodProductCategory.objects.filter(
            basket=LivelihoodProductCategory.ProductBasket.LIVELIHOODS_PROTECTION,
            baseline_livelihood_activity__livelihood_strategy=OuterRef(
                "baseline_livelihood_activity__livelihood_strategy"
            ),
            baseline_livelihood_activity__wealth_group__wealth_group_category=inner_wealth_group_category,
            baseline_livelihood_activity__wealth_group__community__isnull=True,
        )
        return Q(baseline_livelihood_activity__wealth_group__community__isnull=True) & (
            Q(
                basket__in=[
                    LivelihoodProductCategory.ProductBasket.MAIN_STAPLE,
                    LivelihoodProductCategory.ProductBasket.SURVIVAL_OTHER_FOOD,
                    LivelihoodProductCategory.ProductBasket.SURVIVAL_NON_FOOD,
                ],
                **{source_wealth_group_category: WealthGroupCategory.POOR},
            )
            | Q(
                basket=LivelihoodProductCategory.ProductBasket.LIVELIHOODS_PROTECTION,
                **{source_wealth_group_category: wealth_group_category},
            )
            | (
                Q(
                    basket=LivelihoodProductCategory.ProductBasket.LIVELIHOODS_PROTECTION,
                    **{source_wealth_group_category: WealthGroupCategory.POOR},
                )
                & ~Exists(own_livelihoods_protection)
            )
        )

    def for_wealth_group(self, wealth_group):
        """
        Return the Livelihood Product Categories that make up the Thresholds for a Wealth Group.

        This works for both Baseline and Community Wealth Groups, because the Thresholds
        for a Community Wealth Group use the Baseline Livelihood Product Categories
        for the same Wealth Group Category.
        """
        return self.filter(
            self._applies_to_wealth_group_category(
                wealth_group.wealth_group_category_id, wealth_group.wealth_group_category_id
            ),
            baseline_livelihood_activity__livelihood_zone_baseline=wealth_group.livelihood_zone_baseline_id,
        )

    def for_threshold_wealth_groups(self):
        """
        Return one row for each Baseline Wealth Group that each Livelihood Product Category applies to.

        A Livelihood Product Category defined for the Poor Wealth Group can apply to the Thresholds of every
        Wealth Group in the Baseline, so this returns the components of the Thresholds for all the Wealth Groups
        in a Baseline in a single query.

        The rows are annotated with the `threshold_wealth_group` and `threshold_wealth_group_category` they apply
        to, and with `is_inherited`, which is True when the Livelihood Product Category is for a different Wealth
        Group, i.e. it is inherited from the Poor Wealth Group.
        """
        # Annotating with a reverse relation returns one row for each Wealth Group in the Baseline.
        # All the annotations that use the relation must be in the same call so that they share the join.
        threshold_wealth_groups = "baseline_livelihood_activity__livelihood_zone_baseline__wealth_groups"
        return (
            self.annotate(
                threshold_wealth_group=F(f"{threshold_wealth_groups}__id"),
                threshold_wealth_group_category=F(f"{threshold_wealth_groups}__wealth_group_category"),
                threshold_wealth_group_community=F(f"{threshold_wealth_groups}__community"),
            )
            .filter(threshold_wealth_group__isnull=False, threshold_wealth_group_community__isnull=True)
            .filter(
                self._applies_to_wealth_group_category(
                    F("threshold_wealth_group_category"), OuterRef("threshold_wealth_group_category")
                )
            )
            .annotate(
                is_inherited=Case(
                    When(
                        baseline_livelihood_activity__wealth_group=F("threshold_wealth_group"),
                        then=Value(False),
                    ),
                    default=Value(True),
                    output_field=models.BooleanField(),
                )
            )
        )


class LivelihoodProductCategoryManager(
    common_models.IdentifierManager.from_queryset(LivelihoodProductCategoryQuerySet)
):
    def get_by_natural_key(
        self,
        code: str,
        reference_year_end_date: str,
        wealth_group_category: str,
        strategy_type: str,
        basket: int,
        product: str,  # Livelihood Product Category must have a Product
        season: str = "",
        additional_identifier: str = "",
    ):
        criteria = {
            "baseline_livelihood_activity__livelihood_zone_baseline__livelihood_zone__code": code,
            "baseline_livelihood_activity__livelihood_zone_baseline__reference_year_end_date": reference_year_end_date,
            "baseline_livelihood_activity__wealth_group__wealth_group_category__code": wealth_group_category,
            # We need the Baseline Livelihood Activity
            "baseline_livelihood_activity__wealth_group__community__isnull": True,
            "baseline_livelihood_activity__strategy_type": strategy_type,
            "basket": basket,
            "baseline_livelihood_activity__livelihood_strategy__product__cpc": product,
            "baseline_livelihood_activity__livelihood_strategy__additional_identifier": additional_identifier,
        }
        if season:
            criteria["baseline_livelihood_activity__livelihood_strategy__season__name_en"] = season
            criteria["baseline_livelihood_activity__livelihood_strategy__season__country"] = F(
                "baseline_livelihood_activity__livelihood_zone_baseline__livelihood_zone__country"
            )
        else:
            criteria["baseline_livelihood_activity__livelihood_strategy__season__isnull"] = True
        return self.get(**criteria)


# @TODO Decide whether to change the name of this model when we review the
# LIAS and finalize models for expandability and coping. Ideally we want to be
# able to identify Livelihood Activities that are produce staple foods, and/or
# are part of the different baskets.
class LivelihoodProductCategory(common_models.Model):
    """
    The usage of the Product in the Livelihood Zone, such as staple food or livelihood protection.

    Product usage is assigned to Baskets:
        * Main Staple Crop
        * Other Staple Crops and essential food purchases (e.g. Cooking Oil, Flour, Salt)
        * Essential non-food purchases (Soap, Cooking Fuel, Lighting, Tea)
        * Livelihoods Protection purchases (Seeds, Fertilizer, Animal Drugs)

    The total usage of the Product may be split across multiple "baskets".
    For example, OtherPurchase of Kerosene may be allocated as 75% in the
    Essential Non-Food Purchase basket (which is part of the Survival Threshold).

    This allocation can vary by Baseline Wealth Group. For example, cooking
    needs may require 75%  of the total for VP Households, but only 50% for
    M and B/O Households.

    We only store a Livelihood Product Category for one Basket for each Product.
    If there is a remainder then it is implicitly part of an Other Basket of
    discretionary spending.

    In practice this is linked via the FoodPurchase and OtherPurchase
    Baseline Livelihood Activities for the Product, rather than by referencing the
    Product directly.

    The Survival Threshold is calculated using the Main Staple, Other Survival
    Food and Survival Non-Food Items for the Poor Wealth Group.

    The Livelihood Protection Threshold is calculated per Wealth Group and adds
    the Livelihoods Protection items to the Survival Basket.
    """

    class ProductBasket(models.IntegerChoices):
        MAIN_STAPLE = 1, _("Main Staple")
        SURVIVAL_OTHER_FOOD = 2, _("Other food survival")
        # Survival non-food needs: the minimum non-food items required for survival,
        # typically including the costs of preparing and consuming food, including
        # lighting and fuel, and any cash expenditure on water for human consumption.
        SURVIVAL_NON_FOOD = 3, _("Non-food survival")
        # Livelihoods Protection needs: the minimum non-food items required to
        # maintain their livelihood, typically including agricultural and livestock
        # inputs, clothes, education and basic healthcare.
        LIVELIHOODS_PROTECTION = 4, _("Livelihoods Protection")

    # Logically, a Product can only be in a single Basket for a given Baseline -
    # a product can't be both essential for survival and only required for
    # Livelihoods Protection; similarly, it can't be both Food and Non-Food.
    # A Product Category can be defined for each Baseline Wealth Group. I.e. the
    # Product Category is the intersection of a Livelihood Strategy and a
    # Wealth Group, which matches the definition of a Livelihood Activity.
    # Therefore, we use a OneToOneField to ensure we don't create a duplicate
    # Product Category for a given Strategy and Wealth Group. Note that although
    # in practice the Product Category is uniquely identified by the
    # `baseline_livelihood_activity`, logically the `basket` is a key part of the
    # definition and so `basket` is still part of the natural key.
    baseline_livelihood_activity = models.OneToOneField(
        BaselineLivelihoodActivity,
        on_delete=models.CASCADE,
        verbose_name=_("Baseline Livelihood Activity"),
    )
    basket = models.PositiveSmallIntegerField(choices=ProductBasket.choices, verbose_name=_("Product Basket"))
    # Stored as a decimal percentage, e.g. 0.25 for 25%.
    percentage_allocation_to_basket = models.FloatField(
        validators=[MinValueValidator(0)],
        verbose_name=_("Percentage allocation to basket"),
        help_text=_(
            "The percentage of expenditure or kcals from the Livelihood Activity that is allocated to this Basket. The remainder is implicitly part of the 'Other' basket"
        ),
    )

    objects = LivelihoodProductCategoryManager()

    def clean(self):
        # Livelihood Product Category must be for a Strategy with a Product
        if not self.baseline_livelihood_activity.livelihood_strategy.product:
            raise ValidationError(
                {
                    "baseline_livelihood_activity": _(
                        "Livelihood Product Categories must be for a Strategy with a Product"
                    )
                }
            )
        super().clean()

    def save(self, *args, **kwargs):
        # No need to enforce foreign keys or uniqueness because database constraints will do it anyway
        self.full_clean(
            exclude=[field.name for field in self._meta.fields if isinstance(field, models.ForeignKey)],
            validate_unique=False,
        )
        super().save(*args, **kwargs)

    def natural_key(self):
        return (
            self.baseline_livelihood_activity.livelihood_zone_baseline.livelihood_zone_id,
            self.baseline_livelihood_activity.livelihood_zone_baseline.reference_year_end_date.isoformat(),
            self.baseline_livelihood_activity.wealth_group.wealth_group_category_id,
            self.baseline_livelihood_activity.strategy_type,
            self.basket,
            # Livelihood Product Categories must have a Product
            self.baseline_livelihood_activity.livelihood_strategy.product_id,
            (
                self.baseline_livelihood_activity.livelihood_strategy.season.name_en
                if self.baseline_livelihood_activity.livelihood_strategy.season
                else ""
            ),
            self.baseline_livelihood_activity.livelihood_strategy.additional_identifier,
        )

    class Meta:
        verbose_name = _("Livelihood Product Category")
        verbose_name_plural = _("Livelihood Product Categories")


class MilkProduction(LivelihoodActivity):
    """
    Production of milk by households in a Wealth Group for their own consumption, for sale and for other uses.

    Stored on the BSS 'Data' worksheet in the 'Livestock Production' section, typically starting around Row 60.
    """

    class MilkType(models.TextChoices):
        SKIM = "skim", _("Skim")
        WHOLE = "whole", _("whole")

    # Production calculation /validation is `lactation days * daily_production`
    # Although logically we can't have a MilkProduction without milking animals,
    # the BSS may contain records with 0 production and a blank milking_animals
    # field, particularly in Season 2 in a Baseline, or in a Response scenario
    milking_animals = models.PositiveSmallIntegerField(
        blank=True, null=True, verbose_name=_("Number of milking animals")
    )
    lactation_days = models.PositiveSmallIntegerField(
        blank=True, null=True, verbose_name=_("Average number of days of lactation")
    )
    daily_production = models.PositiveSmallIntegerField(
        blank=True, null=True, verbose_name=_("Average daily milk production per animal")
    )

    # This is currently not required for scenario development and is only used for the kcal calculations in the BSS.
    # Save the Children confirmed that most communities consume Whole Milk, and then either sell Whole Milk, or make
    # Butter/Ghee and then sell the remaining Skim Milk (and also sell some proportion of the Butter/Ghee). The
    # current structure of the BSS supports these Livelihood Strategies. However, Save the Children have also confirmed
    # that  as a coping strategy a wealth group might choose to make butter from whole milk, consume skimmed milk
    # themselves, to ensure that they can sell more butter/ghee. To support this Livelihood Strategy we have added
    # `type_of_milk_consumed` even though this field isn't currently in the BSS. Records loaded from historic BSS
    # will have `type_of_milk_consumed = "whole"`.
    # Similarly, although the current BSS structure doesn't store explictly the amount of milk used to make butter. it
    # is implicit in the formula used to calculate the amount of butter produced, but we store it as a separate field.
    # It is also possible that a community will consume some amount of total milk production as whole milk, then make
    # butter, and then consume some amount of the resulting skimmed milk and sell the rest. It is not clear whether the
    # data collection process will be able accurately capture this level of detail, and we don't support it in the
    # current approach using a single MilkProduction and ButterProduction LivelihoodActivity for each animal. Should
    # this be required in the future, one approach would be to create a second MilkProduction LivelihoodActivity with a
    # product for the animal-specific skimmed milk, e.g. new products under P22212 - see
    # https://unstats.un.org/unsd/classifications/Econ/Detail/EN/1074/22110. That LivelihoodActivity would have a
    # `quantity_produced` equal to the amount of whole milk that was used for ButterProduction, and then the
    # quantity_sold and the quantity_consumed could be tracked separately.
    quantity_butter_production = models.FloatField(
        blank=True, null=True, verbose_name=_("Quantity used for Butter Production")
    )  # NOQA: E501
    type_of_milk_consumed = models.CharField(
        max_length=10, choices=MilkType.choices, verbose_name=_("Skim or whole milk consumed")
    )
    type_of_milk_sold_or_other_uses = models.CharField(
        max_length=10, choices=MilkType.choices, verbose_name=_("Skim or whole milk sold or used for other purposes")
    )

    # @TODO See https://fewsnet.atlassian.net/browse/HEA-65
    # The BSS has a single cell for kcal_percentage that covers both the Milk and Butter/Ghee
    # livelihood strategies. Can we separate these out? If not, we will need to store Butter/Ghee as
    # amount_sold only and record all consumption against milk, which is how it is calculated.
    def validate_quantity_produced(self):
        pass

    def clean(self):
        super().clean()
        # Note that we check that lactation_days and daily_production are not None
        # because 0 is a valid value for both fields.  It is possible to have a
        # non-zero milking_animals but zero lactation_days or daily_production,
        # particularly in Season 2 in a Baseline, or in a Response scenario.
        if self.milking_animals and self.lactation_days is None:
            raise ValidationError(_("Lactation days must be provided if there are milking animals"))
        if self.milking_animals and self.daily_production is None:
            raise ValidationError(_("Daily production must be provided if there are milking animals"))

    class Meta:
        verbose_name = LivelihoodStrategyType.MILK_PRODUCTION.label
        verbose_name_plural = LivelihoodStrategyType.MILK_PRODUCTION.label


class ButterProduction(LivelihoodActivity):
    """
    Production of ghee/butter by households in a Wealth Group for their own consumption, for sale and for other uses.

    Stored on the BSS 'Data' worksheet in the 'Livestock Production' section, typically starting around Row 60.
    """

    # Note that although ButterProduction is a separate livelihood strategy
    # because it generates income (and other uses) at a different price to
    # milk production, the total calories may be 0 because the BSS calculates
    # combined consumption for all dairy products.

    # Additional metadata

    # @TODO See https://fewsnet.atlassian.net/browse/HEA-65
    # Production calculation /validation is in Data:B105
    # `=IF(SUM(B90,B98)=0,"",SUM(B90,-B91*B94,-B95*B94,B98,-B99*B102,-B103*B102)*0.04)`
    # = (
    #    season1_milk.quantity_produced
    #    - (season1_milk.quantity_sold if season1_milk.type_of_milk_sold_or_other_uses == "WHOLE" else 0)
    #    - (season1_milk.quantity_other_uses if season1_milk.type_of_milk_sold_or_other_uses == "WHOLE" else 0)
    #    + season2_milk.quantity_produced
    #    - (season2_milk.quantity_sold if season2_milk.type_of_milk_sold_or_other_uses == "WHOLE" else 0)
    #    - (season2_milk.quantity_other_uses if season2_milk.type_of_milk_sold_or_other_uses == "WHOLE" else 0)
    # ) * item_yield
    # The `yield` from litres of milk to kg of ghee varies by animal - camel milk yields 0.049 kg per l, cow milk
    # yields 0.04 kg per l. Ghee/butter has 7865 kcal/kg for both animals

    # @TODO see https://fewsnet.atlassian.net/browse/HEA-65
    # Note that the kcal formulae for butter don't follow the model of `input_quantity` * `item_yield` * `kcals_per_unit` / `DAILY_KCAL_REQUIRED` / `DAYS_PER_YEAR` / `self.wealth_group.average_household_size`  # NOQA: E501
    # The calorie available approach gives a different result to the (butter produced - butter sold/exchanged - butter other uses) * kcal per kg. # NOQA: E501
    # This might not matter if we are just storing the fields from the BSS and not calculating them
    # E.g. MWMSK Data AI110: `=IF(AI105="","",(SUM(AI90)*640-SUM(AI91,AI95)*(640-300*(AI94=0))-SUM(AI106,AI107)*7865)/2100/365/AI$40)`  # NOQA: E501
    # total_milk_production * 640 - (milk_sold_or_exchanged + milk_other_uses) * (640 - (300 if sold_other_use == "skim" else 0)) - (ghee_sold_or_exchanged + ghee_other_uses)*7865  # NOQA: E501
    # Doesn't reconcile with Ghee production, e.g. AI105 because that has:
    # =IF(SUM(AI90,AI98)=0,"",SUM(AI90,-AI91*AI94,-AI95*AI94,AI98,-AI99*AI102,-AI103*AI102)*0.04)
    def validate_quantity_produced(self):
        pass

    class Meta:
        verbose_name = LivelihoodStrategyType.BUTTER_PRODUCTION.label
        verbose_name_plural = LivelihoodStrategyType.BUTTER_PRODUCTION.label
        proxy: True


class MeatProduction(LivelihoodActivity):
    """
    Production of meat by households in a Wealth Group for their own consumption.

    Stored on the BSS 'Data' worksheet in the 'Livestock Production' section, typically starting around Row 172.
    """

    # Production calculation /validation is `input_quantity` * `item_yield`
    animals_slaughtered = models.PositiveSmallIntegerField(
        verbose_name=_("Number of animals slaughtered"), null=True, blank=True
    )
    carcass_weight = models.FloatField(verbose_name=_("Carcass weight per animal"), null=True, blank=True)

    def clean(self):
        super().clean()
        # If animals were slaughtered, carcass weight must be recorded
        if self.animals_slaughtered and self.animals_slaughtered > 0 and self.carcass_weight is None:
            raise ValidationError(_("Carcass weight is required when animals slaughtered"))

    def validate_quantity_produced(self):
        if self.quantity_produced is not None and self.animals_slaughtered and self.carcass_weight is not None:
            if not math.isclose(self.quantity_produced, self.animals_slaughtered * self.carcass_weight):
                raise ValidationError(
                    _(
                        "Quantity Produced for a Meat Production must be animals slaughtered multiplied by carcass weight"
                    )
                )

    class Meta:
        verbose_name = LivelihoodStrategyType.MEAT_PRODUCTION.label
        verbose_name_plural = LivelihoodStrategyType.MEAT_PRODUCTION.label


class LivestockSale(LivelihoodActivity):
    """
    Sale of livestock by households in a Wealth Group for cash income.

    Stored on the BSS 'Data' worksheet in the 'Livestock Production' section, typically starting around Row 181.
    """

    class Meta:
        verbose_name = LivelihoodStrategyType.LIVESTOCK_SALE.label
        verbose_name_plural = _("Livestock Sales")
        proxy = True


class OtherLivestockProduction(LivelihoodActivity):
    """
    Other livestock production by households in a Wealth Group, such as eggs, blood, skins, etc.

    Stored on the BSS 'Data' worksheet in the 'Livestock Production' section.
    """

    class Meta:
        verbose_name = LivelihoodStrategyType.OTHER_LIVESTOCK_PRODUCTION.label
        verbose_name_plural = LivelihoodStrategyType.OTHER_LIVESTOCK_PRODUCTION.label
        proxy = True


class CropProduction(LivelihoodActivity):
    """
    Production of crops by households in a Wealth Group for their own consumption, for sale and for other uses.

    Stored on the BSS 'Data' worksheet in the 'Crop Production' section, typically starting around Row 221.

    This includes consumption of Green Maize, where we need to reverse engineer the quantity produced from the
    provided kcal_percentage and the kcal/kg.
    """

    class Meta:
        verbose_name = LivelihoodStrategyType.CROP_PRODUCTION.label
        verbose_name_plural = LivelihoodStrategyType.CROP_PRODUCTION.label
        proxy = True


class FoodPurchase(LivelihoodActivity):
    """
    Purchase of food items that contribute to nutrition by households in a Wealth Group.

    Stored on the BSS 'Data' worksheet in the 'Food Purchase' section, typically starting around Row 421.
    """

    # Production calculation/validation is `unit_of_measure * unit_multiple * times_per_month  * months_per_year`
    # Do we need this, or can we use combined units of measure like FDW, e.g. 5kg
    # NIO93 Row B422 tia = 2.5kg

    # unit_multiple has names like wt_of_measure in the BSS.
    unit_multiple = models.FloatField(
        blank=True,
        null=True,
        verbose_name=_("Unit Multiple"),
        help_text=_("Multiple of the unit of measure in a single purchase"),
    )
    # This is a float field because data may be captured as "once per week",
    # which equates to "52 per year", which is "4.33 per month".
    times_per_month = models.FloatField(blank=True, null=True, verbose_name=_("Purchases per month"))
    # This is a float field because BSS data may have fractional months (e.g. 6.4 months).
    months_per_year = models.FloatField(
        blank=True,
        null=True,
        verbose_name=_("Months per year"),
        help_text=_("Number of months in a year that the product is purchased"),
    )
    # This is a float field because BSS data may have fractional times (e.g. 103.2 purchases/year).
    times_per_year = models.FloatField(
        blank=True,
        null=True,
        verbose_name=_("Times per year"),
        help_text=_("Number of times in a year that the purchase is made"),
    )

    def calculate_fields(self):
        if self.times_per_year is None and self.times_per_month is not None and self.months_per_year is not None:
            self.times_per_year = self.times_per_month * self.months_per_year
        if self.quantity_purchased is None and self.unit_multiple is not None and self.times_per_year is not None:
            self.quantity_purchased = self.unit_multiple * self.times_per_year
        super().calculate_fields()

    def validate_quantity_purchased(self):
        if self.times_per_month is not None and self.months_per_year is not None:
            expected_times_per_year = self.times_per_month * self.months_per_year
            if self.times_per_year is not None and not math.isclose(self.times_per_year, expected_times_per_year):
                raise ValidationError(
                    _(
                        "Times per year must be times per month * months per year. Expected: %(expected)s, Found: %(found)s"  # NOQA: E501
                    )
                    % {"expected": expected_times_per_year, "found": self.times_per_year}
                )
        if self.quantity_purchased is not None and self.unit_multiple is not None and self.times_per_year is not None:
            if not math.isclose(self.quantity_purchased, self.unit_multiple * self.times_per_year):
                raise ValidationError(
                    _("Quantity purchased for a Food Purchase must be purchase amount * purchases per year")
                )

    def validate_expenditure(self):
        quantity_purchased = self.quantity_purchased or 0
        price = self.price or 0
        expenditure = self.expenditure or 0

        if self.expenditure and not math.isclose(expenditure, quantity_purchased * price):
            raise ValidationError(_("Expenditure for a Food Purchase must be quantity purchased multiplied by price"))

    class Meta:
        verbose_name = LivelihoodStrategyType.FOOD_PURCHASE.label
        verbose_name_plural = _("Food Purchases")


class PaymentInKind(LivelihoodActivity):
    """
    Food items that contribute to nutrition by households in a Wealth Group received in exchange for labor.

    Stored on the BSS 'Data' worksheet in the 'Payment In Kind' section, typically starting around Row 514.

    Payments in kind contain two Product references: the `product` is the actual labor or service performed,
    and the `payment_product` is the food item received as payment. The `quantity_produced` is the amount of the
    `payment_product` received  annually, and the `kcals_consumed` should be the `quantity_produced` multiplied
    by the `payment_product.kcals_per_unit`.
    """

    # Note that payment_product is unusual because it is normally set using a label in Column A in the BSS,
    # and so will have the same value for every Livelihood Activity. It could be considered part of the
    # Livelihood Strategy rather than the individual Livelihood Activity, but it is the only example of an
    # attribute that is logically part of the Livelihood Strategy but only for applies to a specific
    # strategy type. We have included it in the PaymentInKind LivelihoodActivity for now, because many
    # Livelihood Activity subclasses have additional attributes.
    payment_product = models.ForeignKey(
        ClassifiedProduct,
        db_column="payment_product_code",
        blank=True,
        null=True,
        on_delete=models.PROTECT,
        verbose_name=_("Payment Product"),
        help_text=_("Product provided as payment, typically a staple food item in exchange for labor"),
        related_name="payments_in_kind",
    )
    # Production calculation/validation is `payment_per_time * people_per_household * times_per_month * months_per_year`
    payment_per_time = models.FloatField(
        blank=True,
        null=True,  # Not required if people_per_household or times_per_month is null
        validators=[common_models.validate_positive],
        verbose_name=_("Payment per time"),
        help_text=_("Amount of item received each time the labor is performed"),
    )
    people_per_household = models.PositiveSmallIntegerField(
        blank=True,
        null=True,
        verbose_name=_("People per household"),
        help_text=_("Number of household members who perform the labor"),
    )
    # This is a float field because data may be captured as "once per week",
    # which equates to "52 per year", which is "4.33 per month".
    times_per_month = models.FloatField(blank=True, null=True, verbose_name=_("Labor per month"))
    months_per_year = models.FloatField(
        blank=True,
        null=True,
        verbose_name=_("Months per year"),
        help_text=_("Number of months in a year that the labor is performed"),
    )
    # This is a float field because times_per_month may be fractional (e.g. 4.3/month * 12 months = 51.6/year).
    # `times_per_year` must be `times_per_month * months_per_year` if those fields are not null.
    times_per_year = models.FloatField(
        blank=True,
        null=True,
        verbose_name=_("Times per year"),
        help_text=_("Number of times in a year that the labor is performed"),
    )

    def clean(self):
        # payment_per_time is only required if people_per_household and times_per_month are provided
        if self.people_per_household and self.times_per_month and not self.payment_per_time:
            raise ValidationError(
                _("Payment per time is required if people per household and times per month are provided")
            )
        super().clean()

    def calculate_fields(self):
        if self.times_per_year is None and self.times_per_month is not None and self.months_per_year is not None:
            self.times_per_year = self.times_per_month * self.months_per_year
        if (
            self.quantity_produced is None
            and self.payment_per_time is not None
            and self.people_per_household is not None
            and self.times_per_year is not None
        ):
            self.quantity_produced = self.payment_per_time * self.people_per_household * self.times_per_year
        super().calculate_fields()

    def validate_quantity_produced(self):
        if self.times_per_month is not None and self.months_per_year is not None:
            expected_times_per_year = self.times_per_month * self.months_per_year
            if self.times_per_year is not None and not math.isclose(self.times_per_year, expected_times_per_year):
                raise ValidationError(
                    _(
                        "Times per year must be times per month * months per year. Expected: %(expected)s, Found: %(found)s"  # NOQA: E501
                    )
                    % {"expected": expected_times_per_year, "found": self.times_per_year}
                )
        if (
            self.quantity_produced is not None
            and self.payment_per_time is not None
            and self.people_per_household is not None
            and self.times_per_year is not None
        ):
            if not math.isclose(
                self.quantity_produced,
                self.payment_per_time * self.people_per_household * self.times_per_year,
            ):
                raise ValidationError(
                    _(
                        "Quantity produced for Payment In Kind must be payment per time * number of people * times per year"  # NOQA: E501
                    )
                )

    class Meta:
        verbose_name = LivelihoodStrategyType.PAYMENT_IN_KIND.label
        verbose_name_plural = _("Payments in Kind")


class ReliefGiftOther(LivelihoodActivity):
    """
    Food items that contribute to nutrition received by households in a Wealth Group as relief, gifts, etc.
    and which are not bought or exchanged.

    Stored on the BSS 'Data' worksheet in the 'Relief, Gifts and Other' section, typically starting around Row 533.
    """

    # Production calculation /validation is `unit_of_measure * unit_multiple * times_per_year`
    # Also used for the number of children receiving school meals.
    unit_multiple = models.FloatField(
        blank=True,
        null=True,
        verbose_name=_("Unit Multiple"),
        help_text=_("Multiple of the unit of measure received each time"),
    )
    # This is a float field because data may be captured as "once per week",
    # which equates to "52 per year", which is "4.33 per month".
    times_per_month = models.FloatField(
        blank=True, null=True, verbose_name=_("Number of times per month the item is received")
    )
    months_per_year = models.FloatField(
        blank=True,
        null=True,
        verbose_name=_("Months per year"),
        help_text=_("Number of months in a year that the item is received"),
    )
    # This is a float field because times_per_month may be fractional (e.g. 4.3/month * 12 months = 51.6/year).
    # `times_per_year` must be `times_per_month * months_per_year` if those fields are not null.
    times_per_year = models.FloatField(
        blank=True,
        null=True,
        verbose_name=_("Times per year"),
        help_text=_("Number of times in a year that the item is received"),
    )

    def calculate_fields(self):
        if self.times_per_year is None and self.times_per_month is not None and self.months_per_year is not None:
            self.times_per_year = self.times_per_month * self.months_per_year
        if self.quantity_produced is None and self.unit_multiple is not None and self.times_per_year is not None:
            self.quantity_produced = self.unit_multiple * self.times_per_year
        super().calculate_fields()

    def validate_quantity_produced(self):
        if self.times_per_month is not None and self.months_per_year is not None:
            expected_times_per_year = self.times_per_month * self.months_per_year
            if self.times_per_year is not None and not math.isclose(self.times_per_year, expected_times_per_year):
                raise ValidationError(
                    _(
                        "Times per year must be times per month * months per year. Expected: %(expected)s, Found: %(found)s"  # NOQA: E501
                    )
                    % {"expected": expected_times_per_year, "found": self.times_per_year}
                )
        if self.quantity_produced is not None and self.unit_multiple is not None and self.times_per_year is not None:
            if not math.isclose(self.quantity_produced, self.unit_multiple * self.times_per_year):
                raise ValidationError(
                    _("Quantity produced for Relief, Gifts, Other must be amount received * times per year")
                )

    class Meta:
        verbose_name = LivelihoodStrategyType.RELIEF_GIFT_OTHER.label
        verbose_name_plural = _("Relief, Gifts and Other Food")


class Hunting(LivelihoodActivity):
    """
    Hunting by some households in a Wealth Group for their own consumption, for sale and for other uses.

    Some BSS have hunting on the Data3 tab, for example, Madagascar/MG23.

    Stored on the BSS 'Data3' worksheet in the 'Hunting' (Chasse) section, typically starting around Row 48
    """

    class Meta:
        verbose_name = LivelihoodStrategyType.HUNTING.label
        verbose_name_plural = LivelihoodStrategyType.HUNTING.label
        proxy = True


class Fishing(LivelihoodActivity):
    """
    Fishing by households in a Wealth Group for their own consumption, for sale and for other uses.

    Stored on the BSS 'Data3' worksheet in the 'Fishing' section, typically starting around Row 48
    and summarized in the 'Data' worksheet in the 'Wild Foods' section, typically starting around Row 550.
    """

    class Meta:
        verbose_name = LivelihoodStrategyType.FISHING.label
        verbose_name_plural = LivelihoodStrategyType.FISHING.label
        proxy = True


class WildFoodGathering(LivelihoodActivity):
    """
    Gathering of wild food by households in a Wealth Group for their own consumption, for sale and for other uses.

    Stored on the BSS 'Data3' worksheet in the Wild Foods section, typically starting around Row 9
    and summarized in the 'Data' worksheet in the Wild Foods section, typically starting around Row 560.
    """

    class Meta:
        verbose_name = LivelihoodStrategyType.WILD_FOOD_GATHERING.label
        verbose_name_plural = LivelihoodStrategyType.WILD_FOOD_GATHERING.label
        proxy = True


class OtherCashIncome(LivelihoodActivity):
    """
    Income received by households in a Wealth Group as payment for labor or from self-employment, remittances, etc.

    Stored on the BSS 'Data2' worksheet and summarized in the 'Data' worksheet in the 'Other Cash Income' section,
    typically starting around Row 580.
    """

    # Income calculation/validation: `income = payment_per_time * people_per_household * times_per_year`
    # where `times_per_year = times_per_month * months_per_year`.
    # Some income types (e.g. Remittances) record only a times_per_year without people_per_household,
    # so all of these fields must be nullable.
    payment_per_time = models.FloatField(
        blank=True,
        null=True,  # Not required if people_per_household or times_per_month is null
        validators=[common_models.validate_positive],
        verbose_name=_("Payment per time"),
        help_text=_("Amount of money received each time the labor is performed"),
    )
    # This is a float field because BSS data may have fractional people per household (e.g. 0.5).
    people_per_household = models.FloatField(
        verbose_name=_("People per household"),
        blank=True,
        null=True,
        help_text=_("Number of household members who perform the labor"),
    )
    # This is a float field because data may be captured as "once per week",
    # which equates to "52 per year", which is "4.33 per month".
    times_per_month = models.FloatField(blank=True, null=True, verbose_name=_("Labor per month"))
    months_per_year = models.FloatField(
        blank=True,
        null=True,
        verbose_name=_("Months per year"),
        help_text=_("Number of months in a year that the labor is performed"),
    )
    # This is a float field because times_per_month may be fractional (e.g. 4.3/month * 12 months = 51.6/year).
    # `times_per_year` must be `times_per_month * months_per_year` if those fields are not null.
    times_per_year = models.FloatField(
        blank=True,
        null=True,
        verbose_name=_("Times per year"),
        help_text=_("Number of times in a year that the income is received"),
    )

    def clean(self):
        # payment_per_time is only required if people_per_household and times_per_month are provided
        if self.people_per_household and self.times_per_month and not self.payment_per_time:
            raise ValidationError(
                _("Payment per time is required if people per household and times per month are provided")
            )
        super().clean()

    def validate_income(self):
        if self.times_per_month is not None and self.months_per_year is not None:
            expected_times_per_year = self.times_per_month * self.months_per_year
            if self.times_per_year is not None and not math.isclose(self.times_per_year, expected_times_per_year):
                raise ValidationError(
                    _(
                        "Times per year must be times per month * months per year. Expected: %(expected)s, Found: %(found)s"  # NOQA: E501
                    )
                    % {"expected": expected_times_per_year, "found": self.times_per_year}
                )
        if (
            self.income is not None
            and self.payment_per_time is not None
            and self.people_per_household is not None
            and self.times_per_year is not None
        ):
            if not math.isclose(self.income, self.payment_per_time * self.people_per_household * self.times_per_year):
                raise ValidationError(
                    _(
                        "Income for 'Other Cash Income' must be payment per time * people per household * times per year"  # NOQA: E501
                    )
                )

    def calculate_fields(self):
        if self.times_per_year is None and self.times_per_month is not None and self.months_per_year is not None:
            self.times_per_year = self.times_per_month * self.months_per_year
        if (
            self.income is None
            and self.payment_per_time is not None
            and self.people_per_household is not None
            and self.times_per_year is not None
        ):
            self.income = self.payment_per_time * self.people_per_household * self.times_per_year
        super().calculate_fields()

    class Meta:
        verbose_name = LivelihoodStrategyType.OTHER_CASH_INCOME.label
        verbose_name_plural = LivelihoodStrategyType.OTHER_CASH_INCOME.label


class OtherPurchase(LivelihoodActivity):
    """
    Expenditure by households in a Wealth Group on items that don't contribute to nutrition.

    Stored on the BSS 'Data' worksheet in the 'Other Purchases' section, typically starting around Row 646.
    """

    # Production calculation/validation is `unit_of_measure * unit_multiple * times_per_month  * months_per_year`
    # However, some other purchases total expenditure and is not calculated from individual fields, therefore the
    # individual fields must be nullable
    # Do we need this, or can we use combined units of measure like FDW, e.g. 5kg
    # NIO93 Row B422 tia = 2.5kg
    unit_multiple = models.FloatField(
        blank=True,
        null=True,
        verbose_name=_("Unit Multiple"),
        help_text=_("Multiple of the unit of measure in a single purchase"),
    )
    # This is a float field because data may be captured as "once per week",
    # which equates to "52 per year", which is "4.33 per month".
    times_per_month = models.FloatField(blank=True, null=True, verbose_name=_("Purchases per month"))
    # This is a float field because BSS data may have fractional months (e.g. 6.4 months).
    months_per_year = models.FloatField(
        blank=True,
        null=True,
        verbose_name=_("Months per year"),
        help_text=_("Number of months in a year that the product is purchased"),
    )
    # This is a float field because times_per_month * months_per_year may be fractional (e.g. 51.6 * 4 = 206.4).
    times_per_year = models.FloatField(
        blank=True,
        null=True,
        verbose_name=_("Times per year"),
        help_text=_("Number of times in a year that the product is purchased"),
    )

    def calculate_fields(self):
        if self.times_per_year is None and self.times_per_month is not None and self.months_per_year is not None:
            self.times_per_year = self.times_per_month * self.months_per_year
        if (
            self.expenditure is None
            and self.price is not None
            and self.unit_multiple is not None
            and self.times_per_year is not None
        ):
            self.expenditure = self.price * self.unit_multiple * self.times_per_year
        super().calculate_fields()

    def validate_expenditure(self):
        errors = []
        if self.times_per_month is not None and self.months_per_year is not None:
            expected_times_per_year = self.times_per_month * self.months_per_year
            if self.times_per_year is not None and not math.isclose(self.times_per_year, expected_times_per_year):
                errors.append(
                    _(
                        "Times per year must be times per month * months per year. Expected: %(expected)s, Found: %(found)s"
                    )
                    % {
                        "expected": expected_times_per_year,
                        "found": self.times_per_year,
                    }
                )
        if self.price is not None and self.unit_multiple is not None and self.times_per_year is not None:
            expected_expenditure = self.price * self.unit_multiple * self.times_per_year
            if self.expenditure is not None and not math.isclose(self.expenditure, expected_expenditure):
                errors.append(
                    _(
                        "Expenditure for Other Purchases must be price * unit multiple * purchases per year. Expected: %(expected)s, Found: %(found)s"
                    )
                    % {
                        "expected": expected_expenditure,
                        "found": self.expenditure,
                    }
                )
        if errors:
            raise ValidationError(errors)

    class Meta:
        verbose_name = LivelihoodStrategyType.OTHER_PURCHASE.label
        verbose_name_plural = _("Other Purchases")


class SeasonalActivityManager(common_models.IdentifierManager):
    def get_by_natural_key(
        self,
        code: str,
        reference_year_end_date: str,
        seasonal_activity_type: str,
        product: str = "",
        additional_identifier: str = "",
    ):
        criteria = {
            "livelihood_zone_baseline__livelihood_zone__code": code,
            "livelihood_zone_baseline__reference_year_end_date": reference_year_end_date,
            "seasonal_activity_type__code": seasonal_activity_type,
            "additional_identifier": additional_identifier,
        }
        if product:
            criteria["product__cpc"] = product
        else:
            criteria["product__isnull"] = True
        return self.get(**criteria)


class SeasonalActivity(common_models.Model):
    """
    An activity or event undertaken/experienced by households in a Livelihood Zone at specific periods during the year.

    Implicit in the BSS 'Seas Cal' worksheet in Column A, if present.
    """

    # @TODO Should SeasonalActivity have a M:M foreign key (maybe optional) to
    # LivelihoodStrategy? Logically such a thing exists - the BSS contains
    # seasonal activities related to growing Maize, and one or more livelihood
    # strategies for growing maize. It probably also needs to be a ManyToManyField
    # because if we have seasonal activities related to, say, sheep, then the
    # livelihood strategies for Sheep Milk Production, Sheep Butter Production,
    # Sheep Livestock Production, and Sheep Sales would all be related. The BSS
    # doesn't currently makes these links explicit, and so we haven't added the
    # necessary ManyToManyField as yet.
    livelihood_zone_baseline = models.ForeignKey(
        LivelihoodZoneBaseline,
        on_delete=models.CASCADE,
        related_name="baseline_seasonal_activities",
        verbose_name=_("Livelihood Zone Baseline"),
    )
    seasonal_activity_type = models.ForeignKey(
        SeasonalActivityType,
        db_column="seasonal_activity_type_code",
        on_delete=models.RESTRICT,
        verbose_name=_("Seasonal Activity Type"),
    )
    # A Seasonal Activity, such as Land Preparation can cover multiple seasons,
    # and obviously a Season can contain many Seasonal Activities, therefore
    # this must be M:M. Furthermore, although logically a Seasonal Activity
    # occurs in a particular time of year, and therefore can be linked to a
    # Season (or Seasons), that link is not explicit in historic BSS, and
    # therefore we may choose not to load it, at least to start with.
    # Therefore, the relationship must be optional.
    season = models.ManyToManyField(Season, verbose_name=_("Season"))
    product = models.ForeignKey(
        ClassifiedProduct,
        db_column="product_code",
        blank=True,
        null=True,
        on_delete=models.PROTECT,
        verbose_name=_("Product"),
        help_text=_("Product, e.g. full fat milk"),
        related_name="baseline_seasonal_activities",
    )
    additional_identifier = models.CharField(
        max_length=60,
        blank=True,
        verbose_name=_("Additional Identifier"),
        help_text=_("Additional text identifying the seasonal activity"),
    )
    is_key = models.BooleanField(
        verbose_name=_("Key Seasonal Activity?"),
        help_text=_("Whether this seasonal activity is a key seasonal activity for the livelihood zone baseline"),
    )

    objects = SeasonalActivityManager()

    def calculate_fields(self):
        if self.is_key is None:
            if self.seasonal_activity_type_id:
                self.is_key = self.seasonal_activity_type.is_key
            else:
                self.is_key = False

    def save(self, *args, **kwargs):
        self.calculate_fields()
        super().save(*args, **kwargs)

    def natural_key(self):
        return (
            self.livelihood_zone_baseline.livelihood_zone_id,
            self.livelihood_zone_baseline.reference_year_end_date.isoformat(),
            self.seasonal_activity_type.code,
            self.product.cpc if self.product else "",
            self.additional_identifier,
        )

    class Meta:
        verbose_name = _("Seasonal Activity")
        verbose_name_plural = _("Seasonal Activities")
        constraints = [
            # Create a unique constraint to enforce the natural key.
            models.UniqueConstraint(
                fields=["livelihood_zone_baseline", "seasonal_activity_type", "product", "additional_identifier"],
                name="baseline_seasonalactivity_uniq",
            ),
            # Create a unique constraint on id and livelihood_zone_baseline, so that we can use it as a target for a
            # composite foreign key from Seasonal Activity Ocurrence, which in turn allows us to ensure that the
            # Community and the Seasonal Activity for a Seasonal Activity Occurrence have the same Livelihood Baseline.
            models.UniqueConstraint(
                fields=["id", "livelihood_zone_baseline"],
                name="baseline_seasonalactivity_id_livelihood_zone_baseline_uniq",
            ),
        ]

    class ExtraMeta:
        identifier = ["livelihood_zone_baseline", "seasonal_activity_type", "product"]


class SeasonalActivityOccurrenceManager(common_models.IdentifierManager):
    def get_by_natural_key(
        self,
        code: str,
        reference_year_end_date: str,
        seasonal_activity_type: str,
        product: str = "",
        additional_identifier: str = "",
        full_name: str = "",
        start: int = None,
        end: int = None,
    ):
        criteria = {
            "livelihood_zone_baseline__livelihood_zone__code": code,
            "livelihood_zone_baseline__reference_year_end_date": reference_year_end_date,
            "seasonal_activity__seasonal_activity_type__code": seasonal_activity_type,
            "seasonal_activity__additional_identifier": additional_identifier,
        }
        if product:
            criteria["seasonal_activity__product__cpc"] = product
        else:
            criteria["seasonal_activity__product__isnull"] = True
        if start is not None:
            criteria["start"] = start
        if end is not None:
            criteria["end"] = end
        if not full_name:
            criteria["community__isnull"] = True
            return self.get(**criteria)
        else:
            try:
                criteria["community__full_name"] = full_name
                return self.get(**criteria)
            except SeasonalActivityOccurrence.DoesNotExist:
                # Also try matching just the Community name instead of the full_name
                del criteria["community__full_name"]
                criteria["community__name"] = full_name
                return self.get(**criteria)


class SeasonalActivityOccurrence(common_models.Model):
    """
    The specific times when a Seasonal Activity is undertaken in a Community or in the Livelihood Zone as a whole.

    Stored in the BSS 'Seas Cal' worksheet, if present.
    """

    seasonal_activity = models.ForeignKey(
        SeasonalActivity, on_delete=models.CASCADE, verbose_name=_("Seasonal Activity")
    )
    # Inherited from the Seasonal Activity, the denormalization is necessary to
    # ensure that the Seasonal Activity and the Community belong to the
    # same Livelihood Zone Baseline.
    livelihood_zone_baseline = models.ForeignKey(
        LivelihoodZoneBaseline,
        on_delete=models.RESTRICT,
        related_name="seasonal_activities",
        verbose_name=_("Livelihood Zone Baseline"),
    )
    # Community is optional so that we can store a Livelihood Zone-level Seasonal Calendar.
    # If Community is specified then the Seasonal Activity Occurrence contains the period
    # that the Activity occurred, as reported by that Community. If the Community is null,
    # then the Seasonal Activity Occurrence represents the consolidated and reconciled period
    # for that Seasonal Activity that is representative for the Livelihood Zone Baseline.
    community = models.ForeignKey(
        Community, blank=True, null=True, on_delete=models.RESTRICT, verbose_name=_("Community or Village")
    )

    # We use day in the year instead of month to allow greater granularity,
    # and compatibility with the potential FDW Enhanced Crop Calendar output.
    # Note that if the occurrence goes over the year end, then the start day
    # will be larger than the end day.
    start = models.PositiveSmallIntegerField(
        validators=[MaxValueValidator(365), MinValueValidator(1)], verbose_name=_("Start Day")
    )
    end = models.PositiveSmallIntegerField(
        validators=[MaxValueValidator(365), MinValueValidator(1)], verbose_name=_("End Day")
    )

    objects = SeasonalActivityOccurrenceManager()

    def start_month(self):
        return get_month_from_day_number(self.start)

    def end_month(self):
        return get_month_from_day_number(self.end)

    def calculate_fields(self):
        self.livelihood_zone_baseline = self.seasonal_activity.livelihood_zone_baseline

    def clean(self):
        if (
            self.community
            and self.community.livelihood_zone_baseline != self.seasonal_activity.livelihood_zone_baseline
        ):
            raise ValidationError(
                _(
                    "Community and Seasonal Activity for a Seasonal Activity Occurrence must belong to the same Livelihood Zone Baseline"  # NOQA: E501
                )
            )
        super().clean()

    def save(self, *args, **kwargs):
        self.calculate_fields()
        # No need to enforce foreign keys or uniqueness because database constraints will do it anyway
        self.full_clean(
            exclude=[field.name for field in self._meta.fields if isinstance(field, models.ForeignKey)],
            validate_unique=False,
        )
        super().save(*args, **kwargs)

    def natural_key(self):
        return (
            self.livelihood_zone_baseline.livelihood_zone_id,
            self.livelihood_zone_baseline.reference_year_end_date.isoformat(),
            self.seasonal_activity.seasonal_activity_type.code,
            self.seasonal_activity.product.cpc if self.seasonal_activity.product else "",
            self.seasonal_activity.additional_identifier,
            self.community.full_name if self.community else "",
            self.start,
            self.end,
        )

    class Meta:
        verbose_name = _("Seasonal Activity Occurrence")
        verbose_name_plural = _("Seasonal Activity Occurrences")
        constraints = [
            # Create a unique constraint to enforce the natural key.
            models.UniqueConstraint(
                fields=[
                    "seasonal_activity",
                    "community",
                    "start",
                    "end",
                ],
                name="baseline_seasonalactivityoccurrence_uniq",
            ),
            # @TODO Add constraints either declared here or in a custom migration that target the composite foreign
            # keys for Community and Seasonal Activity that include the livelihood_zone_baseline.
        ]


class BaselineSeasonalActivityOccurrenceManager(InheritanceManager, SeasonalActivityOccurrenceManager):
    def get_queryset(self):
        return super().get_queryset().filter(community__isnull=True).select_subclasses()


class BaselineSeasonalActivityOccurrence(SeasonalActivityOccurrence):
    """
    The specific times when a Seasonal Activity is undertaken in the Livelihood Zone as a whole.

    Stored in the BSS 'Seas Cal' worksheet, if present.
    """

    objects = BaselineSeasonalActivityOccurrenceManager()

    def clean(self):
        if self.community:
            raise ValidationError(_("A Baseline Seasonal Activity Occurrence cannot be for a Community"))
        super().clean()

    class Meta:
        verbose_name = _("Baseline Seasonal Activity Occurrence")
        verbose_name_plural = _("Baseline Seasonal Activity Occurrences")
        proxy = True


class CommunityCropProduction(common_models.Model):
    """
    The community-level crop production data for a crop-producing community.

    This data is captured in the Community-level Form 3's CROP PRODUCTION section,
    and is stored inthe BSS 'Production' worksheet. This data supports the
    cross checks for the Livelihood Activity data and expandibility/coping data
    that is contained in the LIAS. This data is not ingested from the BSS automatically.
    """

    # @TODO This may not be necessary - we can distinguish Cash Crops from Food Crops by looking at the ratio of
    # income to kcals (or percentage of income and/or percentage of kcals) in the Livelihood Activities.
    class CropPurpose(models.TextChoices):
        FOOD = "food", _("Main Food Crop")
        CASH = "cash", _("Cash Crop")

    community = models.ForeignKey(Community, on_delete=models.RESTRICT, verbose_name=_("Community or Village"))
    crop = models.ForeignKey(
        ClassifiedProduct, db_column="crop_code", on_delete=models.RESTRICT, verbose_name=_("Crop Type")
    )
    crop_purpose = models.CharField(max_length=20, choices=CropPurpose.choices, verbose_name=_("Crop purpose"))
    # Although logically Crop Production must belong to a specific Season, that
    # link is not explicit in historic BSS, and therefore we may choose not to
    # load it, at least to start with. Therefore, the relationship must be optional.
    season = models.ForeignKey(Season, blank=True, null=True, on_delete=models.RESTRICT, verbose_name=_("Season"))
    yield_with_inputs = models.FloatField(
        verbose_name=_("Yield with inputs"),
        help_text=_("Yield in reference period with inputs (seeds and fertilizer)"),
    )
    yield_without_inputs = models.FloatField(
        verbose_name=_("Yield without inputs"),
        help_text=_("Yield in reference period without inputs (seeds and fertilizer)"),
    )
    seed_requirement = models.FloatField(verbose_name=_("Seed requirement"))
    crop_unit_of_measure = models.ForeignKey(
        UnitOfMeasure,
        db_column="crop_unit_code",
        on_delete=models.RESTRICT,
        related_name="crop_production_crop",
        verbose_name=_("Crop Unit of Measure"),
    )
    land_unit_of_measure = models.ForeignKey(
        UnitOfMeasure,
        db_column="land_unit_code",
        on_delete=models.RESTRICT,
        related_name="crop_production_land",
        verbose_name=_("Land Unit of Measure"),
    )

    def clean(self):
        if not self.crop_id.startswith("R01"):
            raise ValidationError(
                _(
                    "Crop type for Community Crop Production must have a CPC code code beginning R01 (Agriculture Products)"  # NOQA: E501
                )
            )
        super().clean()

    def save(self, *args, **kwargs):
        # No need to enforce foreign keys or uniqueness because database constraints will do it anyway
        self.full_clean(
            exclude=[field.name for field in self._meta.fields if isinstance(field, models.ForeignKey)],
            validate_unique=False,
        )
        super().save(*args, **kwargs)

    class ExtraMeta:
        identifier = ["community", "crop"]

    class Meta:
        verbose_name = _("Community Crop Production")
        verbose_name_plural = _("Community Crop Productions")


class CommunityLivestock(common_models.Model):
    """
    An animal typically raised by households in a Community, with relevant additional attributes.

    This data is captured in the Community-level Form 3's LIVESTOCK PRODUCTION section,
    and is stored inthe BSS 'Production' worksheet. This data supports the
    cross checks for the Livelihood Activity data and expandibility/coping data
    that is contained in the LIAS. This data is not ingested from the BSS automatically.
    """

    community = models.ForeignKey(Community, on_delete=models.CASCADE, verbose_name=_("Community or Village"))
    livestock = models.ForeignKey(
        ClassifiedProduct, db_column="livestock_code", on_delete=models.RESTRICT, verbose_name=_("Livestock Type")
    )
    birth_interval = models.PositiveSmallIntegerField(
        verbose_name=_("Birth Interval"), help_text=_("Number of months between Births")
    )
    wet_season_lactation_period = models.PositiveSmallIntegerField(
        verbose_name=_("Wet Season Lactation Period"), help_text=_("Number of days of lactation during the wet season")
    )
    wet_season_milk_production = models.PositiveSmallIntegerField(
        verbose_name=_("Wet Season Milk Production"),
        help_text=_("Number of litres produced each day during the wet season"),
    )
    dry_season_lactation_period = models.PositiveSmallIntegerField(
        verbose_name=_("Dry Season Lactation Period"), help_text=_("Number of days of lactation during the dry season")
    )
    dry_season_milk_production = models.PositiveSmallIntegerField(
        verbose_name=_("Dry Season Milk Production"),
        help_text=_("Number of litres produced each day during the dry season"),
    )
    age_at_sale = models.PositiveSmallIntegerField(
        verbose_name=_("Age at Sale"), help_text=_("Age in months at which the animal is typically sold/exchanged")
    )
    additional_attributes = models.JSONField(blank=True, null=True, verbose_name=_("Additional Attributes"))

    def clean(self):
        if not self.livestock_id.startswith("L021"):
            raise ValidationError(
                _("Livestock type for Community Livestock must have a CPC code code beginning L021 (Live animals)")
            )
        super().clean()

    def save(self, *args, **kwargs):
        # No need to enforce foreignf keys or uniqueness because database constraints will do it anyway
        self.full_clean(
            exclude=[field.name for field in self._meta.fields if isinstance(field, models.ForeignKey)],
            validate_unique=False,
        )
        super().save(*args, **kwargs)

    class ExtraMeta:
        identifier = ["community", "livestock"]

    class Meta:
        verbose_name = _("Community Livestock")
        verbose_name_plural = _("Community livestock")


class MarketPrice(common_models.Model):
    """
    The low and high prices of a Product in a Community during the reference year.

    Prices for the reference year are interviewed in Form 3.

    Stored on the BSS 'Prices' worksheet.

    Not ingested automatically from the BSS.
    """

    community = models.ForeignKey(Community, on_delete=models.RESTRICT, verbose_name=_("Community or Village"))
    product = models.ForeignKey(
        ClassifiedProduct,
        db_column="product_code",
        on_delete=models.RESTRICT,
        related_name="market_prices",
        verbose_name=_("Product"),
        help_text=_("Product, e.g. full fat milk"),
    )
    # Sometimes the BSS has "farmgate" or "within the village" or "locally" as
    # the market. For example, MWSLA_30Sep15 (https://docs.google.com/spreadsheets/d/1AX6GGt7S1wAP_NlTBBK8FKbCN4kImgzY/edit#gid=2078095544)  # NOQA: E501
    # In those cases the market would be null.
    market = models.ForeignKey(Market, blank=True, null=True, on_delete=models.RESTRICT)
    description = common_models.DescriptionField(max_length=100)
    currency = models.ForeignKey(
        Currency, db_column="currency_code", on_delete=models.RESTRICT, verbose_name=_("Currency")
    )
    unit_of_measure = models.ForeignKey(
        UnitOfMeasure, db_column="unit_code", on_delete=models.RESTRICT, verbose_name=_("Unit of Measure")
    )
    # We use day in the year instead of month to allow greater granularity,
    # and compatibility with the potential FDW Enhanced Crop Calendar output.
    # Note that if the occurrence goes over the year end, then the start day
    # will be larger than the end day.
    low_price_start = models.PositiveSmallIntegerField(
        validators=[MaxValueValidator(365), MinValueValidator(1)], verbose_name=_("Low Price Start Day")
    )
    low_price_end = models.PositiveSmallIntegerField(
        validators=[MaxValueValidator(365), MinValueValidator(1)], verbose_name=_("Low Price End Day")
    )
    low_price = models.FloatField(verbose_name=_("Low price"))
    high_price_start = models.PositiveSmallIntegerField(
        validators=[MaxValueValidator(365), MinValueValidator(1)], verbose_name=_("High Price Start Day")
    )
    high_price_end = models.PositiveSmallIntegerField(
        validators=[MaxValueValidator(365), MinValueValidator(1)], verbose_name=_("High Price End Day")
    )
    high_price = models.FloatField(verbose_name=_("High price"))

    def low_price_start_month(self):
        return get_month_from_day_number(self.low_price_start)

    def low_price_end_month(self):
        return get_month_from_day_number(self.low_price_end)

    def high_price_start_month(self):
        return get_month_from_day_number(self.high_price_start)

    def high_price_end_month(self):
        return get_month_from_day_number(self.high_price_end)

    class Meta:
        verbose_name = _("Market Price")
        verbose_name_plural = _("Market Prices")


class SeasonalProductionPerformance(common_models.Model):
    """
    Relative production performance experienced in a specific season / year.

    Most BSSs contain the performance for the year as a whole and will use a
    'Main' or 'Annual' season. However, in Livelilood Zones with bimodal
    rainfall we can capture performance for each season individually.

    Stored on the BSS 'Timeline' worksheet based on responses to the Form 3.
    """

    class Performance(models.IntegerChoices):
        VERY_POOR = 1, _("Very Poor")
        POOR = 2, _("Poor")
        MEDIUM = 3, _("Medium")
        GOOD = 4, _("Good")
        VERY_GOOD = 5, _("Very Good")

    community = models.ForeignKey(Community, on_delete=models.RESTRICT, verbose_name=_("Community or Village"))
    season = models.ForeignKey(Season, on_delete=models.PROTECT, verbose_name=_("Season"))
    performance_year_start_date = models.DateField(
        verbose_name=_("Performance Year Start Date"),
        help_text=_("The first day of the month of the start month in the performance year"),
    )
    performance_year_end_date = models.DateField(
        verbose_name=_("Performance Year End Date"),
        help_text=_("The last day of the month of the end month in the performance year"),
    )
    seasonal_performance = models.SmallIntegerField(
        choices=Performance.choices,
        validators=[
            MinValueValidator(1, message="Performance rating must be at least 1."),
            MaxValueValidator(5, message="Performance rating must be at most 5."),
        ],
        verbose_name=_("Seasonal Performance"),
        help_text=_("Rating of the seasonal production performance from Very Poor (1) to Very Good (5)"),
    )

    class Meta:
        verbose_name = _("Seasonal Production Performance")
        verbose_name_plural = _("Seasonal Production Performance")


class Hazard(common_models.Model):
    """
    A shock such as drought, flood, conflict or market disruption which is likely
    to have an impact on people’s livelihoods.

    Hazards can be Chronic (every year) or Periodic hazards (not every year).

    Stored on the BSS 'Timeline' worksheet based on responses to the Form 3.
    """

    class ChronicOrPeriodic(models.TextChoices):
        CHRONIC = "chronic", _("Chronic")
        PERIODIC = "periodic", _("Periodic")

    # @TODO Is this risk, likelihood or impact?
    class HazardRanking(models.IntegerChoices):
        MOST_IMPORTANT = 1, _("Most Important")
        IMPORTANT = 2, _("Important")
        LESS_IMPORTANT = 3, _("Less Important")

    community = models.ForeignKey(Community, on_delete=models.RESTRICT, verbose_name=_("Community or Village"))
    chronic_or_periodic = models.CharField(
        max_length=10, choices=ChronicOrPeriodic.choices, verbose_name=_("Chronic or Periodic")
    )
    ranking = models.PositiveSmallIntegerField(
        choices=HazardRanking.choices,
        validators=[
            MinValueValidator(1, message="Performance rank must be at least 1."),
            MaxValueValidator(5, message="Performance rank must be at most 5."),
        ],
        verbose_name=_("Ranking"),
    )
    hazard_category = models.ForeignKey(
        HazardCategory, db_column="hazard_category_code", on_delete=models.RESTRICT, verbose_name=_("Hazard Category")
    )
    description = common_models.DescriptionField(
        max_length=255, verbose_name=_("Description of Event(s) and/or Response(s)")
    )

    class Meta:
        verbose_name = _("Hazard")
        verbose_name_plural = _("Hazards")


class Event(common_models.Model):
    """
    A shock such as drought, flood, conflict or market disruption which
    happened in a recent year prior to the reference year.

    Stored on the BSS 'Timeline' worksheet based on responses to the Form 3.
    """

    # MG23 https://docs.google.com/spreadsheets/d/18Y85UKXGehudt2YX5Oc_adw2TUxo6nY7/edit#gid=1565100920
    # contains additional information on Events and Responses by year in the Timeline worksheet.
    # SN05 also contains Events, but they are stored in the Seasonal Production Performance section.
    # Although logically Events can be split into Shocks and Responses, the way in the data is
    # currently stored in the BSSs doesn't support easy identification of the different types.
    # Therefore we store everything as an Event for now. We may choose to add a discriminator
    # column, i.e. `shock_or_response` if changes in the data collection process support easy
    # identification in the future.
    # Save the Children confirmed that a Periodic Hazard is a hazard that occurred in the Reference Year,
    # but which isn't a Chronic Hazard. There is logically some overlap between Perodic Hazards and Events,
    # but for now we load them into separate models so that users can find data in the places they are
    # expecting it.
    community = models.ForeignKey(Community, on_delete=models.RESTRICT, verbose_name=_("Community or Village"))
    # The `event_year_start_date` and the `event_year_end_date` should match
    # the day and month of the `reference_year`. For example if the
    # `reference_year_end_date` is 2020-09-30, then the event year might be
    # 2017-10-10 through 2018-09-30.
    event_year_start_date = models.DateField(
        verbose_name=_("Event Year Start Date"),
        help_text=_("The first day of the month of the start month in the event year"),
    )
    event_year_end_date = models.DateField(
        verbose_name=_("Event Year End Date"),
        help_text=_("The last day of the month of the end month in the event year"),
    )
    description = common_models.DescriptionField(
        max_length=255, verbose_name=_("Description of Event(s) and/or Response(s)")
    )

    class Meta:
        verbose_name = _("Event")
        verbose_name_plural = _("Events")


class ExpandabilityFactor(models.Model):
    """
    The percentage of the quantity sold, income or expenditure which applies
    to a Livelihood Strategy in a response scenario.

    Stored on the BSS 'Exp factors' worksheet.
    """

    livelihood_strategy = models.ForeignKey(
        LivelihoodStrategy, on_delete=models.PROTECT, help_text=_("Livelihood Strategy")
    )
    wealth_group = models.ForeignKey(WealthGroup, on_delete=models.RESTRICT, verbose_name=_("Wealth Group"))

    # @TODO after review of the representation of expandability in the LIAS, make these percentages if appropriate
    # All percentages are stored as decimal percentages, e.g. 0.25 for 25%.
    percentage_produced = models.FloatField(
        blank=True, null=True, validators=[MinValueValidator(0)], verbose_name=_("Quantity Produced")
    )
    percentage_sold = models.FloatField(
        blank=True, null=True, validators=[MinValueValidator(0)], verbose_name=_("Quantity Sold/Exchanged")
    )
    percentage_other_uses = models.FloatField(
        blank=True, null=True, validators=[MinValueValidator(0)], verbose_name=_("Quantity Other Uses")
    )
    # Can normally be calculated / validated as `quantity_received - quantity_sold - quantity_other_uses`
    percentage_consumed = models.FloatField(
        blank=True, null=True, validators=[MinValueValidator(0)], verbose_name=_("Quantity Consumed")
    )

    # Can be calculated / validated as `quantity_sold * price` for livelihood strategies that involve the sale of
    # a proportion of the household's own production.
    percentage_income = models.FloatField(
        blank=True, null=True, validators=[MinValueValidator(0)], verbose_name=_("Income")
    )
    # Can be calculated / validated as `quantity_consumed * price` for livelihood strategies that involve the purchase
    # of external goods or services.
    percentage_expenditure = models.FloatField(
        blank=True, null=True, validators=[MinValueValidator(0)], verbose_name=_("Expenditure")
    )

    # Sheet G contains some texts that seems describing where data is coming from, mostly 'Summ' sheet
    remark = models.TextField(max_length=255, verbose_name=_("Remark"), null=True, blank=True)

    class Meta:
        verbose_name = _("Expandability Factor")
        verbose_name_plural = _("Expandability Factor")


class CopingStrategy(models.Model):
    """
    The capacity of households to diversify and expand access to various sources of food and income,
    and thus to cope with a specified hazard.

    Captured in the 'Coping' Sheet of the BSS whenever available

    Notably this sheet is not found in most BSSs, and whenever there is, the data seems an inconsistent text
    as opposed to the expected numeric values, and this may require us to parse the text during ingestion

    Coping Strategy also is better analysed during the outcome analysis stage, by taking into account the
    exact hazard/shock,

    In addition, at times in the literature, Coping seems used synonymous to Expandability,
    however it seems suitable to model the data in 'Coping' sheet - see Practitioners' guide page 137
    """

    # @TODO it is likely that the coping strategies are more formally modeled in the LIAS
    # and it would be better to update this model to resolve this and the other comments below,
    # before attempting load data into this model.
    # @TODO although this model currently has separate foreign keys to Community, Wealth Group and Livelihood Strategy
    # it might be better to instead have a single OneToOneField to LivelihoodActivity. This is what was shown in the
    # final Logical Model Diagram.
    # @TODO we can also use negative values and avoid this enum but parsing the data like this my be clearer and
    # possibly easier to report?
    class Strategy(models.TextChoices):
        REDUCE = "reduce", _("Reduce")
        INCREASE = "increase", _("Increase")

    community = models.ForeignKey(Community, on_delete=models.RESTRICT, verbose_name=_("Community or Village"))
    leaders = models.CharField(max_length=255, null=True, blank=True)
    wealth_group = models.ForeignKey(WealthGroup, on_delete=models.RESTRICT, verbose_name=_("Wealth Group"))
    livelihood_strategy = models.ForeignKey(
        LivelihoodStrategy, on_delete=models.PROTECT, help_text=_("Livelihood Strategy")
    )
    strategy = models.CharField(max_length=20, choices=Strategy.choices, verbose_name=_("Strategy"))
    by_value = models.PositiveSmallIntegerField(
        verbose_name=_("Reduce or increase by"),
    )

    class Meta:
        verbose_name = _("Coping Strategy")
        verbose_name_plural = _("Coping Strategies")
