import json
import re
from datetime import datetime, timedelta, timezone

from bs4 import BeautifulSoup
from django.contrib import admin
from django.contrib.admin.sites import AdminSite
from django.contrib.auth.models import Permission, User
from django.contrib.gis.geos import MultiPolygon, Polygon
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test import RequestFactory, SimpleTestCase, TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils.translation import activate

from baseline.admin import (
    CommunityCropProductionAdmin,
    CommunityLivestockAdmin,
    CopingStrategyAdmin,
    EventAdmin,
    ExpandabilityFactorAdmin,
    HazardAdmin,
    KeyParameterAdmin,
    LivelihoodActivityAdmin,
    LivelihoodStrategyAdmin,
    LivelihoodZoneBaselineAdmin,
    LivelihoodZoneBaselineCorrectionInlineAdmin,
    MarketPriceAdmin,
    SeasonalActivityAdmin,
    SeasonalActivityOccurrenceAdmin,
    SeasonalProductionPerformanceAdmin,
    WealthGroupAdmin,
    WealthGroupCharacteristicValueAdmin,
)
from baseline.mixins import VisibleBaselineAdminMixin
from baseline.models import (
    CommunityCropProduction,
    CommunityLivestock,
    KeyParameter,
    LivelihoodActivity,
    LivelihoodActivityScenario,
    LivelihoodProductCategory,
    LivelihoodZone,
    LivelihoodZoneBaseline,
    LivelihoodZoneBaselineCorrection,
    SourceOrganization,
    WealthGroup,
)
from baseline.tests.factories import (
    BaselineWealthGroupFactory,
    ButterProductionFactory,
    CommunityCropProductionFactory,
    CommunityFactory,
    CommunityLivestockFactory,
    CropProductionFactory,
    FoodPurchaseFactory,
    KeyParameterFactory,
    LivelihoodActivityFactory,
    LivelihoodProductCategoryFactory,
    LivelihoodStrategyFactory,
    LivelihoodZoneBaselineFactory,
    LivelihoodZoneFactory,
    LivestockSaleFactory,
    MeatProductionFactory,
    MilkProductionFactory,
    SourceOrganizationFactory,
    WealthCharacteristicFactory,
    WealthGroupCharacteristicValueFactory,
    WealthGroupFactory,
)
from common.tests.factories import (
    ClassifiedProductFactory,
    CurrencyFactory,
    GroupFactory,
    UnitOfMeasureFactory,
    UserFactory,
)
from metadata.models import LivelihoodStrategyType, WealthGroupCategory
from metadata.tests.factories import (
    LivelihoodSystemFactory,
    SeasonFactory,
    WealthGroupCategoryFactory,
)


class SourceOrganizationAdminTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        User.objects.create_superuser(username="admin", password="admin", email="admin@hea.org")
        cls.source_organization1 = SourceOrganizationFactory()
        cls.source_organization2 = SourceOrganizationFactory()
        activate("en")
        cls.url = reverse("admin:baseline_sourceorganization_changelist")

    def setUp(self):
        self.client.login(username="admin", password="admin")

    def test_sourceorganization_admin_changelists(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.source_organization1.name)

    def test_sourceorganization_search_fields(self):
        response = self.client.get(
            self.url,
            {"q": self.source_organization1.name},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.source_organization1.name)
        self.assertNotContains(response, self.source_organization2.name)


class CommunityAdminTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        User.objects.create_superuser(username="admin", password="admin", email="admin@hea.org")
        cls.community1 = CommunityFactory(name="Dobley", full_name="Dobley, Kasungu")
        cls.community2 = CommunityFactory(name="Zukeyla", full_name="Zukeyla, Kasungu")
        activate("en")
        cls.url = reverse("admin:baseline_community_changelist")

    def setUp(self):
        self.client.login(username="admin", password="admin")

    def test_community_changelists(self):
        response = self.client.get(reverse("admin:baseline_community_changelist"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.community1.name)

    def test_community_search_fields(self):
        response = self.client.get(
            self.url,
            {"q": self.community1.name},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.community1.full_name)
        self.assertNotContains(response, self.community2.full_name)


class LivelihoodZoneAdminTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        User.objects.create_superuser(username="admin", password="admin", email="admin@hea.org")
        cls.livelihood_zone1 = LivelihoodZoneFactory()
        cls.livelihood_zone2 = LivelihoodZoneFactory()
        activate("en")
        cls.url = reverse("admin:baseline_livelihoodzone_changelist")

    def setUp(self):
        self.client.login(username="admin", password="admin")

    def test_livelihoodzone_changelists(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.livelihood_zone1.name)

    def test_search_livelihood_zone(self):
        response = self.client.get(
            self.url,
            {"q": self.livelihood_zone2.name_en},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.livelihood_zone2.name)
        self.assertNotContains(response, self.livelihood_zone1.name)

    def test_filter_livelihood_zone(self):
        response = self.client.get(
            self.url,
            {"country": self.livelihood_zone1.country.pk},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.livelihood_zone1.name)
        self.assertNotContains(response, self.livelihood_zone2.name)


def square_geojson_geometry(x: float, y: float, size: float = 1.0) -> dict:
    """
    Return a GeoJSON Polygon geometry for a square with its lower-left corner at (x, y).

    Used to build small, valid test geographies.
    """
    return {
        "type": "Polygon",
        "coordinates": [[[x, y], [x + size, y], [x + size, y + size], [x, y + size], [x, y]]],
    }


class LivelihoodZoneBaselineAdminTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        User.objects.create_superuser(username="admin", password="admin", email="admin@hea.org")
        cls.source_organization1 = SourceOrganizationFactory()
        cls.livelihood_zone_baseline1 = LivelihoodZoneBaselineFactory(
            source_organization=cls.source_organization1,
            reference_year_start_date=datetime(2015, 5, 1),
            reference_year_end_date=datetime(2016, 4, 30),
        )
        cls.livelihood_zone_baseline2 = LivelihoodZoneBaselineFactory()
        cls.baseline_with_poor_main_staple = LivelihoodZoneBaselineFactory()
        cls.poor_wealth_group = BaselineWealthGroupFactory(
            livelihood_zone_baseline=cls.baseline_with_poor_main_staple,
            wealth_group_category__code=WealthGroupCategory.POOR,
            average_household_size=5,
        )
        cls.poor_main_staple_activity = FoodPurchaseFactory(
            livelihood_zone_baseline=cls.baseline_with_poor_main_staple,
            wealth_group=cls.poor_wealth_group,
            extra={"product__kcals_per_unit": 100},
        )
        cls.poor_other_food_activity = FoodPurchaseFactory(
            livelihood_zone_baseline=cls.baseline_with_poor_main_staple,
            wealth_group=cls.poor_wealth_group,
        )
        LivelihoodProductCategoryFactory(
            baseline_livelihood_activity=cls.poor_main_staple_activity,
            basket=LivelihoodProductCategory.ProductBasket.MAIN_STAPLE,
            percentage_allocation_to_basket=1,
        )
        LivelihoodProductCategoryFactory(
            baseline_livelihood_activity=cls.poor_other_food_activity,
            basket=LivelihoodProductCategory.ProductBasket.SURVIVAL_OTHER_FOOD,
            percentage_allocation_to_basket=0.25,
        )
        cls.poor_non_food_activity = FoodPurchaseFactory(
            livelihood_zone_baseline=cls.baseline_with_poor_main_staple,
            wealth_group=cls.poor_wealth_group,
        )
        LivelihoodProductCategoryFactory(
            baseline_livelihood_activity=cls.poor_non_food_activity,
            basket=LivelihoodProductCategory.ProductBasket.SURVIVAL_NON_FOOD,
            percentage_allocation_to_basket=0.2,
        )
        cls.baseline_with_poor_main_staple.save()
        activate("en")
        cls.url = reverse("admin:baseline_livelihoodzonebaseline_changelist")
        cls.site = AdminSite()
        cls.baseline_without_geography = LivelihoodZoneBaselineFactory(geography=None)
        cls.baseline_with_geography = LivelihoodZoneBaselineFactory(
            geography=MultiPolygon(Polygon.from_bbox((40, 5, 41, 6)), srid=4326)
        )

    def setUp(self):
        self.client.login(username="admin", password="admin")

    def test_livelihoodzonebaseline_changelists(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.livelihood_zone_baseline1.livelihood_zone.code)

    def test_changelist_queryset_eager_loads_bss_metadata(self):
        admin_instance = LivelihoodZoneBaselineAdmin(LivelihoodZoneBaseline, self.site)
        request = RequestFactory().get(self.url)
        request.user = User.objects.get(username="admin")

        with CaptureQueriesContext(connection) as queries:
            baselines = list(
                admin_instance.get_queryset(request).filter(
                    pk__in=[self.livelihood_zone_baseline1.pk, self.livelihood_zone_baseline2.pk]
                )
            )
            for baseline in baselines:
                baseline.bss_content_hash
                baseline.bss_uploaded_datetime
                baseline.bss_size

        self.assertEqual(len(queries.captured_queries), 1)

    def test_change_form_displays_bss_metadata_in_additional_section(self):
        response = self.client.get(
            reverse(
                "admin:baseline_livelihoodzonebaseline_change",
                args=[self.livelihood_zone_baseline1.pk],
            )
        )

        self.assertEqual(response.status_code, 200)
        soup = BeautifulSoup(response.content, "html.parser")
        additional = soup.find("h2", string="Additional").find_parent("fieldset")
        self.assertIsNotNone(additional.select_one(".field-bss_content_hash"))
        self.assertIsNotNone(additional.select_one(".field-bss_uploaded_datetime"))
        self.assertIsNotNone(additional.select_one(".field-bss_size"))
        self.assertIsNotNone(additional.select_one(".field-baseline_average_household_size"))
        self.assertEqual(
            additional.select_one(".field-bss_content_hash label").get_text(strip=True),
            "BSS SHA-512 Hash:",
        )
        self.assertIn(
            self.livelihood_zone_baseline1.bss_uploaded_datetime.strftime("%Y-%m-%d %H:%M:%S"),
            additional.select_one(".field-bss_uploaded_datetime").get_text(),
        )
        self.assertIn(
            f"{self.livelihood_zone_baseline1.bss_size:,} bytes",
            additional.select_one(".field-bss_size").get_text(),
        )

    def test_correction_inline_eager_loads_natural_key_relations(self):
        correction = LivelihoodZoneBaselineCorrection.objects.create(
            livelihood_zone_baseline=self.livelihood_zone_baseline1,
            worksheet_name=LivelihoodZoneBaselineCorrection.WorksheetName.DATA,
            cell_range="A1",
            previous_value="old",
            value="new",
            author=User.objects.get(username="admin"),
            comment="Corrected value",
        )
        request = RequestFactory().get("/")
        request.user = User.objects.get(username="admin")
        inline = LivelihoodZoneBaselineCorrectionInlineAdmin(LivelihoodZoneBaseline, self.site)
        loaded_correction = inline.get_queryset(request).get(pk=correction.pk)

        with self.assertNumQueries(0):
            loaded_correction.natural_key()
            str(loaded_correction)

    def test_correction_inline_reuses_author_choices(self):
        author = User.objects.get(username="admin")
        for cell_range in ("A1", "A2"):
            LivelihoodZoneBaselineCorrection.objects.create(
                livelihood_zone_baseline=self.livelihood_zone_baseline1,
                worksheet_name=LivelihoodZoneBaselineCorrection.WorksheetName.DATA,
                cell_range=cell_range,
                previous_value="old",
                value="new",
                author=author,
                comment="Corrected value",
            )
        request = RequestFactory().get("/")
        request.user = author
        inline = LivelihoodZoneBaselineCorrectionInlineAdmin(LivelihoodZoneBaseline, self.site)
        formset_class = inline.get_formset(request, obj=self.livelihood_zone_baseline1)
        queryset = inline.get_queryset(request).filter(livelihood_zone_baseline=self.livelihood_zone_baseline1)
        forms = formset_class(instance=self.livelihood_zone_baseline1, queryset=queryset).forms

        choices = forms[0].fields["author"].choices
        self.assertEqual(choices, forms[1].fields["author"].choices)
        with self.assertNumQueries(0):
            str(forms[0]["author"])
            str(forms[1]["author"])

    def test_search_livelihood_zone_baseline_fields(self):
        response = self.client.get(
            self.url,
            {"q": self.livelihood_zone_baseline1.name_en},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.livelihood_zone_baseline1.name_en)
        self.assertNotContains(response, self.livelihood_zone_baseline2.name_en)

        response = self.client.get(
            self.url,
            {"q": self.livelihood_zone_baseline2.name_en},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.livelihood_zone_baseline2.name_en)
        self.assertNotContains(response, self.livelihood_zone_baseline1.name_en)

        response = self.client.get(
            self.url,
            {"q": self.livelihood_zone_baseline1.livelihood_zone.code},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.livelihood_zone_baseline1.livelihood_zone)
        self.assertNotContains(response, self.livelihood_zone_baseline2.livelihood_zone)

    def test_livelihood_zone_baseline_list_filter(self):
        response = self.client.get(
            self.url,
            {"source_organization__id__exact": self.livelihood_zone_baseline1.source_organization.id},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.livelihood_zone_baseline1.source_organization.name)
        self.assertNotContains(response, self.livelihood_zone_baseline2.livelihood_zone)

    def test_livelihood_zone_baseline_date_hierarchy(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.livelihood_zone_baseline1.reference_year_start_date.year)
        self.assertContains(response, self.livelihood_zone_baseline2.reference_year_start_date.year)

    def test_livelihood_zone_baseline_displays_poor_baseline_summary_fields(self):
        response = self.client.get(
            reverse("admin:baseline_livelihoodzonebaseline_change", args=[self.baseline_with_poor_main_staple.pk])
        )

        self.assertEqual(response.status_code, 200)
        soup = BeautifulSoup(response.content, "html.parser")

        poor_main_staple = soup.select_one(".field-poor_main_staple .readonly")
        self.assertIsNotNone(poor_main_staple)
        self.assertEqual(
            poor_main_staple.get_text(strip=True),
            str(self.baseline_with_poor_main_staple.poor_main_staple),
        )

        poor_average_household_size = soup.select_one(".field-poor_average_household_size .readonly")
        self.assertIsNotNone(poor_average_household_size)
        self.assertEqual(
            float(poor_average_household_size.get_text(strip=True)),
            self.baseline_with_poor_main_staple.poor_average_household_size,
        )

        poor_survival_non_food_expenditure = soup.select_one(".field-poor_survival_non_food_expenditure .readonly")
        self.assertIsNotNone(poor_survival_non_food_expenditure)
        self.assertEqual(
            float(poor_survival_non_food_expenditure.get_text(strip=True)),
            self.baseline_with_poor_main_staple.poor_survival_non_food_expenditure,
        )

    def test_create_livelihood_zone_baseline(self):
        bss = SimpleUploadedFile("test_bss.xlsx", b"Baseline content placeholder, just to be used for testing ...")
        livelihood_zone = LivelihoodZoneFactory(name_en="New Test Zone")
        current_count = LivelihoodZoneBaseline.objects.all().count()
        currency = CurrencyFactory()
        data = {
            "name_en": f"{livelihood_zone.code} Baseline",
            "description": f"{livelihood_zone.code} Baseline description",
            "livelihood_zone": livelihood_zone.pk,
            "primary_livelihood_system": LivelihoodSystemFactory().pk,
            "source_organization": SourceOrganizationFactory().pk,
            "bss": bss,
            "currency": currency,
            "reference_year_start_date": "2023-01-01",
            "reference_year_end_date": "2023-12-31",
            "valid_from_date": "2023-01-01",
            "valid_to_date": "2033-12-31",
            "population_source": "New Test Source",
            "population_estimate": 15000,
            # Management form data for corrections formset
            "corrections-TOTAL_FORMS": "0",
            "corrections-INITIAL_FORMS": "0",
            "corrections-MIN_NUM_FORMS": "0",
            "corrections-MAX_NUM_FORMS": "1000",
        }
        response = self.client.post(reverse("admin:baseline_livelihoodzonebaseline_add"), data)
        self.assertEqual(response.status_code, 302)
        self.assertTrue(LivelihoodZoneBaseline.objects.all().count(), current_count + 1)
        self.assertTrue(LivelihoodZoneBaseline.objects.filter(livelihood_zone=livelihood_zone).exists())

    def change_url(self, baseline: LivelihoodZoneBaseline) -> str:
        """
        Return the admin change URL for a baseline.
        """
        return reverse("admin:baseline_livelihoodzonebaseline_change", args=[baseline.pk])

    def change_form_data(self, baseline: LivelihoodZoneBaseline, **extra) -> dict:
        """
        Return POST data for the admin change form that preserves the baseline's existing values.
        """
        data = {
            "name_en": baseline.name_en,
            "livelihood_zone": baseline.livelihood_zone_id,
            "primary_livelihood_system": baseline.primary_livelihood_system_id,
            "source_organization": baseline.source_organization_id,
            "bss_language": baseline.bss_language,
            "currency": baseline.currency_id,
            "reference_year_start_date": baseline.reference_year_start_date.isoformat(),
            "reference_year_end_date": baseline.reference_year_end_date.isoformat(),
            "population_source": baseline.population_source,
            "population_estimate": baseline.population_estimate,
            "corrections-TOTAL_FORMS": "0",
            "corrections-INITIAL_FORMS": "0",
            "corrections-MIN_NUM_FORMS": "0",
            "corrections-MAX_NUM_FORMS": "1000",
        }
        data.update(extra)
        return data

    def assert_extent(self, baseline: LivelihoodZoneBaseline, expected: tuple[float, ...]):
        """
        Assert that the baseline's saved geography has the expected extent, allowing for reprojection drift.
        """
        baseline.refresh_from_db()
        for actual_value, expected_value in zip(baseline.geography.extent, expected, strict=True):
            self.assertAlmostEqual(actual_value, expected_value, places=9)

    def assert_saved(self, response):
        """
        Assert that the change form was saved, showing the form errors if it was not.
        """
        if response.status_code != 302:
            self.fail(f"Change form was not saved: {response.context['adminform'].form.errors.as_data()}")

    def upload(self, baseline: LivelihoodZoneBaseline, geojson_text: str):
        """
        Post the admin change form for a baseline with a GeoJSON file upload.
        """
        geojson_file = SimpleUploadedFile("zone.geojson", geojson_text.encode(), content_type="application/geo+json")
        return self.client.post(
            self.change_url(baseline), self.change_form_data(baseline, geography_geojson_file=geojson_file)
        )

    def test_upload_geojson_file_sets_geography(self):
        geojson = {
            "type": "FeatureCollection",
            "features": [
                {"type": "Feature", "properties": {}, "geometry": square_geojson_geometry(30, 10)},
                {"type": "Feature", "properties": {}, "geometry": square_geojson_geometry(35, 10)},
            ],
        }
        self.assert_saved(self.upload(self.baseline_without_geography, json.dumps(geojson)))
        self.baseline_without_geography.refresh_from_db()
        self.assertIsInstance(self.baseline_without_geography.geography, MultiPolygon)
        self.assertEqual(self.baseline_without_geography.geography.num_geom, 2)
        self.assert_extent(self.baseline_without_geography, (30.0, 10.0, 36.0, 11.0))

    def test_upload_in_other_crs_replaces_geography_in_wgs84(self):
        geojson = {
            "type": "FeatureCollection",
            "crs": {"type": "name", "properties": {"name": "urn:ogc:def:crs:EPSG::3857"}},
            "features": [
                {
                    "type": "Feature",
                    "properties": {},
                    "geometry": square_geojson_geometry(3339584.72, 1118889.97, 111319.49),
                }
            ],
        }
        self.assert_saved(self.upload(self.baseline_with_geography, json.dumps(geojson)))
        self.baseline_with_geography.refresh_from_db()
        min_x, min_y, max_x, max_y = self.baseline_with_geography.geography.extent
        self.assertAlmostEqual(min_x, 30, places=3)
        self.assertAlmostEqual(min_y, 10, places=3)
        self.assertAlmostEqual(max_x, 31, places=3)

    def test_invalid_upload_shows_error_and_keeps_geography(self):
        invalid_uploads = {
            "not polygons": json.dumps({"type": "Point", "coordinates": [30, 10]}),
            # GDAL would otherwise open this as a file path
            "not a JSON object": "/etc/hosts",
        }
        for description, geojson_text in invalid_uploads.items():
            with self.subTest(description):
                response = self.upload(self.baseline_with_geography, geojson_text)
                self.assertEqual(response.status_code, 200)
                self.assertIn("geography_geojson_file", response.context["adminform"].form.errors)
                self.assert_extent(self.baseline_with_geography, (40.0, 5.0, 41.0, 6.0))


class LivelihoodStrategyAdminTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        User.objects.create_superuser(username="admin", password="admin", email="admin@hea.org")
        cls.strategy1 = LivelihoodStrategyFactory(
            livelihood_zone_baseline=LivelihoodZoneBaselineFactory(),
            strategy_type=LivelihoodStrategyType.MILK_PRODUCTION,
        )
        cls.strategy2 = LivelihoodStrategyFactory(
            livelihood_zone_baseline=LivelihoodZoneBaselineFactory(),
            strategy_type=LivelihoodStrategyType.CROP_PRODUCTION,
        )
        activate("en")
        cls.url = reverse("admin:baseline_livelihoodstrategy_changelist")

    def setUp(self):
        self.client.login(username="admin", password="admin")

    def test_livelihoodstrategy_changelists(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.strategy1.strategy_type)

    def test_livelihoodstrategy_search_fields(self):
        response = self.client.get(
            self.url,
            {"q": self.strategy1.livelihood_zone_baseline.name_en},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.strategy1.product.cpc)
        self.assertNotContains(response, self.strategy2.product.cpc)

    def test_livelihoodstrategy_search_by_natural_key(self):
        zone_code = self.strategy1.livelihood_zone_baseline.livelihood_zone.code
        ref_end_date = self.strategy1.livelihood_zone_baseline.reference_year_end_date.isoformat()
        response = self.client.get(self.url, {"q": f"{zone_code}: {ref_end_date}"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.strategy1.product.cpc)
        self.assertNotContains(response, self.strategy2.product.cpc)

    def test_livelihoodstrategy_search_by_code_and_year(self):
        zone_code = self.strategy1.livelihood_zone_baseline.livelihood_zone.code
        ref_end_date = self.strategy1.livelihood_zone_baseline.reference_year_end_date
        response = self.client.get(self.url, {"q": f"{zone_code} {ref_end_date.year}"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.strategy1.product.cpc)
        self.assertNotContains(response, self.strategy2.product.cpc)

    def test_livelihoodstrategy_list_filter(self):
        response = self.client.get(
            self.url,
            {"strategy_type": self.strategy2.strategy_type},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.strategy2.product.cpc)
        self.assertNotContains(response, self.strategy1.product.cpc)


class KeyParameterAdminTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        User.objects.create_superuser(username="admin", password="admin", email="admin@hea.org")
        cls.key_parameter1 = KeyParameterFactory(
            livelihood_strategy=LivelihoodStrategyFactory(additional_identifier="alpha"),
            monitor_quantity=True,
            monitor_price=False,
        )
        cls.key_parameter2 = KeyParameterFactory(
            livelihood_strategy=LivelihoodStrategyFactory(additional_identifier="beta"),
            monitor_quantity=False,
            monitor_price=True,
        )
        activate("en")
        cls.url = reverse("admin:baseline_keyparameter_changelist")
        cls.site = AdminSite()

    def setUp(self):
        self.client.login(username="admin", password="admin")
        self.admin = KeyParameterAdmin(model=KeyParameter, admin_site=self.site)

    def test_keyparameter_changelists(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.key_parameter1.livelihood_strategy.product.cpc)

    def test_keyparameter_search_fields(self):
        response = self.client.get(self.url, {"q": self.key_parameter1.livelihood_strategy.additional_identifier})
        self.assertEqual(response.status_code, 200)
        soup = BeautifulSoup(response.content, "html.parser")
        result_list = soup.find(id="result_list")
        result_list_str = str(result_list)
        self.assertIn(self.key_parameter1.livelihood_strategy.product.cpc, result_list_str)
        self.assertNotIn(self.key_parameter2.livelihood_strategy.product.cpc, result_list_str)


class WealthGroupAdminTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        User.objects.create_superuser(username="admin", password="admin", email="admin@hea.org")
        cls.wealth_group1 = WealthGroupFactory()
        cls.population_baseline = LivelihoodZoneBaselineFactory(
            population_source="Government statistics agency",
            population_estimate=1000,
        )
        cls.baseline_wealth_group = BaselineWealthGroupFactory(
            livelihood_zone_baseline=cls.population_baseline,
            percentage_of_households=0.6,
            average_household_size=4,
        )
        BaselineWealthGroupFactory(
            livelihood_zone_baseline=cls.population_baseline,
            percentage_of_households=0.4,
            average_household_size=6,
        )
        cls.url = "admin:baseline_wealthgroup_change"
        cls.site = AdminSite()
        activate("en")

    def setUp(self):
        self.client.login(username="admin", password="admin")

    def test_wealth_group_admin_display(self):
        response = self.client.get(reverse(self.url, args=[self.wealth_group1.pk]))

        # Ensure that the response contains the fields we expect
        self.assertContains(response, "community")
        self.assertContains(response, "wealth_group_category")
        self.assertContains(response, "percentage_of_households")
        # Using BeautifulSoup test that response content on html controls are populated as expected
        soup = BeautifulSoup(response.content, "html.parser")

        livelihood_zone_baseline = soup.find("select", {"id": "id_livelihood_zone_baseline"})
        selected_livelihood_zone_baseline = livelihood_zone_baseline.find("option", selected=True)
        self.assertEqual(
            int(selected_livelihood_zone_baseline["value"]), self.wealth_group1.livelihood_zone_baseline.pk
        )

        self.assertEqual(
            float(soup.find("input", {"id": "id_percentage_of_households"})["value"]),
            self.wealth_group1.percentage_of_households,
        )

    def test_wealth_group_admin_save_model(self):
        community = CommunityFactory()
        self.assertEqual(WealthGroup.objects.filter(community=community).count(), 0)
        wealth_group = WealthGroup(
            **{
                "livelihood_zone_baseline": LivelihoodZoneBaselineFactory(),
                "community": community,
                "wealth_group_category": WealthGroupCategoryFactory(),
                "percentage_of_households": 0.30,
                "average_household_size": 7,
            }
        )

        url = "admin:baseline_wealthgroup_add"
        request = self.client.get(reverse(url))

        admin_instance = WealthGroupAdmin(model=WealthGroup, admin_site=self.site)
        admin_instance.save_model(request, wealth_group, None, None)

        self.assertEqual(WealthGroup.objects.filter(community=community).count(), 1)
        saved_wealth_group = WealthGroup.objects.get(community=community)
        self.assertEqual(saved_wealth_group.percentage_of_households, wealth_group.percentage_of_households)

    def test_wealth_group_admin_displays_serializer_readonly_fields(self):
        response = self.client.get(reverse(self.url, args=[self.baseline_wealth_group.pk]))

        soup = BeautifulSoup(response.content, "html.parser")

        for field_name in (
            "household_annual_kcals_cost",
            "survival_threshold_as_percentage_kcals",
            "survival_threshold_as_cash",
            "livelihoods_protection_threshold_as_percentage_kcals",
            "livelihoods_protection_threshold_as_cash",
            "population_source",
            "percentage_of_population",
            "population_estimate",
        ):
            self.assertIsNotNone(soup.select_one(f".field-{field_name}"), field_name)

        population_source = soup.select_one(".field-population_source .readonly")
        self.assertIsNotNone(population_source)
        self.assertEqual(population_source.get_text(strip=True), self.population_baseline.population_source)

        percentage_of_population = soup.select_one(".field-percentage_of_population .readonly")
        self.assertIsNotNone(percentage_of_population)
        self.assertAlmostEqual(float(percentage_of_population.get_text(strip=True)), 0.5)

        population_estimate = soup.select_one(".field-population_estimate .readonly")
        self.assertIsNotNone(population_estimate)
        self.assertEqual(int(population_estimate.get_text(strip=True)), 500)

    def test_wealth_group_search_by_livelihood_zone_code(self):
        other_wealth_group = WealthGroupFactory()

        response = self.client.get(
            reverse("admin:baseline_wealthgroup_changelist"),
            {"q": self.wealth_group1.livelihood_zone_baseline.livelihood_zone.code},
        )

        self.assertEqual(response.status_code, 200)
        soup = BeautifulSoup(response.content, "html.parser")
        result_list = soup.find(id="result_list")
        result_list_str = str(result_list)
        self.assertIn(f"/admin/baseline/wealthgroup/{self.wealth_group1.pk}/change/", result_list_str)
        self.assertNotIn(f"/admin/baseline/wealthgroup/{other_wealth_group.pk}/change/", result_list_str)

    def test_wealth_characteristic_inline_admin_display(self):
        wealth_group_characteristic_value = WealthGroupCharacteristicValueFactory(
            wealth_group=self.wealth_group1, value=2.5, min_value=2, max_value=4
        )

        response = self.client.get(reverse(self.url, args=[self.wealth_group1.pk]))
        self.assertContains(response, "Wealth Characteristic")

        soup = BeautifulSoup(response.content, "html.parser")

        wealth_group_characteristic1 = soup.find(
            "select", {"id": "id_wealthgroupcharacteristicvalue_set-0-wealth_characteristic"}
        )
        wealth_group_characteristic1 = wealth_group_characteristic1.find("option", selected=True)
        self.assertEqual(
            wealth_group_characteristic1["value"], wealth_group_characteristic_value.wealth_characteristic_id
        )
        value = re.sub(r"[\n\r\t]", "", soup.select("#id_wealthgroupcharacteristicvalue_set-0-value")[0].text)
        min_value = re.sub(r"[\n\r\t]", "", soup.select("#id_wealthgroupcharacteristicvalue_set-0-min_value")[0].text)
        max_value = re.sub(r"[\n\r\t]", "", soup.select("#id_wealthgroupcharacteristicvalue_set-0-max_value")[0].text)
        self.assertEqual(float(value), wealth_group_characteristic_value.value)
        self.assertEqual(float(min_value), wealth_group_characteristic_value.min_value)
        self.assertEqual(float(max_value), wealth_group_characteristic_value.max_value)

    def test_milk_production_inline_admin_display(self):
        milk_production = MilkProductionFactory(wealth_group=self.wealth_group1)

        response = self.client.get(reverse(self.url, args=[self.wealth_group1.pk]))
        self.assertContains(response, "Milk Production")

        # Ensure that the response contains the fields from MilkProductionInlineAdmin
        self.assertContains(response, "milking_animals")
        self.assertContains(response, "lactation_days")
        self.assertContains(response, "daily_production")

        soup = BeautifulSoup(response.content, "html.parser")

        milk_production_strategy_select = soup.find("select", {"id": "id_milkproduction_set-0-livelihood_strategy"})
        milk_production_strategy_select = milk_production_strategy_select.find("option", selected=True)
        self.assertEqual(int(milk_production_strategy_select["value"]), milk_production.livelihood_strategy.pk)

        self.assertEqual(
            int(soup.find("input", {"id": "id_milkproduction_set-0-milking_animals"})["value"]),
            milk_production.milking_animals,
        )
        self.assertEqual(
            int(soup.find("input", {"id": "id_milkproduction_set-0-lactation_days"})["value"]),
            milk_production.lactation_days,
        )
        self.assertEqual(
            int(soup.find("input", {"id": "id_milkproduction_set-0-daily_production"})["value"]),
            milk_production.daily_production,
        )

    def test_butter_production_inline_admin_display(self):
        butter_production = ButterProductionFactory(wealth_group=self.wealth_group1)

        response = self.client.get(reverse(self.url, args=[self.wealth_group1.pk]))
        self.assertContains(response, "Butter Production")
        soup = BeautifulSoup(response.content, "html.parser")

        butter_production_strategy_select = soup.find(
            "select", {"id": "id_butterproduction_set-0-livelihood_strategy"}
        )
        butter_production_strategy_select = butter_production_strategy_select.find("option", selected=True)
        self.assertEqual(int(butter_production_strategy_select["value"]), butter_production.livelihood_strategy.pk)
        butterproduction_set_scenario = soup.find("select", {"id": "id_butterproduction_set-0-scenario"}).find(
            "option", selected=True
        )
        self.assertEqual(butterproduction_set_scenario["value"], butter_production.scenario)

    def test_meat_production_inline_admin_display(self):
        meat_production = MeatProductionFactory(wealth_group=self.wealth_group1)
        response = self.client.get(reverse(self.url, args=[self.wealth_group1.pk]))
        self.assertContains(response, "Meat Production")
        soup = BeautifulSoup(response.content, "html.parser")

        meat_production_strategy_select = soup.find("select", {"id": "id_meatproduction_set-0-livelihood_strategy"})
        meat_production_strategy_select = meat_production_strategy_select.find("option", selected=True)
        self.assertEqual(int(meat_production_strategy_select["value"]), meat_production.livelihood_strategy.pk)

        meatproduction_set_scenario = soup.find("select", {"id": "id_meatproduction_set-0-scenario"}).find(
            "option", selected=True
        )
        self.assertEqual(meatproduction_set_scenario["value"], meat_production.scenario)
        # Ensure that the response contains the fields from MeatProductionInlineAdmin
        self.assertContains(response, "animals_slaughtered")
        self.assertContains(response, "animals_slaughtered")

    def test_livestock_sales_inline_admin_display(self):
        livestock_sales = LivestockSaleFactory(wealth_group=self.wealth_group1)

        self.site.register(WealthGroup, WealthGroupAdmin)
        url = reverse(self.url, args=[self.wealth_group1.pk])
        response = self.client.get(url)

        self.assertContains(response, "Livestock Sale")

        soup = BeautifulSoup(response.content, "html.parser")

        livestock_sales_strategy_select = soup.find("select", {"id": "id_livestocksale_set-0-livelihood_strategy"})
        livestock_sales_strategy_select = livestock_sales_strategy_select.find("option", selected=True)
        self.assertEqual(int(livestock_sales_strategy_select["value"]), livestock_sales.livelihood_strategy.pk)

    def test_crop_production_inline_admin_display(self):
        crop_production = CropProductionFactory(wealth_group=self.wealth_group1)

        self.site.register(WealthGroup, WealthGroupAdmin)
        url = reverse(self.url, args=[self.wealth_group1.pk])
        response = self.client.get(url)

        self.assertContains(response, "Crop Production")

        soup = BeautifulSoup(response.content, "html.parser")

        crop_production_strategy_select = soup.find("select", {"id": "id_cropproduction_set-0-livelihood_strategy"})
        crop_production_strategy_select = crop_production_strategy_select.find("option", selected=True)
        self.assertEqual(int(crop_production_strategy_select["value"]), crop_production.livelihood_strategy.pk)

    def test_food_purchase_production_inline_admin_display(self):
        food_purchase = FoodPurchaseFactory(wealth_group=self.wealth_group1)

        self.site.register(WealthGroup, WealthGroupAdmin)
        url = reverse(self.url, args=[self.wealth_group1.pk])
        response = self.client.get(url)

        self.assertContains(response, "Food Purchase")
        self.assertContains(response, "unit_multiple")
        self.assertContains(response, "times_per_month")
        self.assertContains(response, "months_per_year")

        soup = BeautifulSoup(response.content, "html.parser")

        food_purchase_strategy_select = soup.find("select", {"id": "id_foodpurchase_set-0-livelihood_strategy"})
        food_purchase_strategy_select = food_purchase_strategy_select.find("option", selected=True)
        self.assertEqual(int(food_purchase_strategy_select["value"]), food_purchase.livelihood_strategy.pk)

        self.assertEqual(
            float(soup.find("input", {"id": "id_foodpurchase_set-0-unit_multiple"})["value"]),
            food_purchase.unit_multiple,
        )
        self.assertEqual(
            float(soup.find("input", {"id": "id_foodpurchase_set-0-times_per_month"})["value"]),
            food_purchase.times_per_month,
        )
        self.assertEqual(
            float(soup.find("input", {"id": "id_foodpurchase_set-0-months_per_year"})["value"]),
            food_purchase.months_per_year,
        )


class CommunityCropProductionAdminTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        User.objects.create_superuser(username="admin", password="admin", email="admin@hea.org")
        cls.url = "admin:baseline_communitycropproduction_changelist"
        cls.community1 = CommunityFactory(name="Test Community")
        cls.season1 = SeasonFactory()
        cls.cropproduction1 = CommunityCropProductionFactory(community__name=cls.community1, season__name_en="SeasonQ")
        cls.cropproduction2 = CommunityCropProductionFactory()
        cls.cropproduction3 = CommunityCropProductionFactory()
        cls.site = AdminSite()

        activate("en")

    def setUp(self):
        self.client.login(username="admin", password="admin")
        self.admin = CommunityCropProductionAdmin(model=CommunityCropProduction, admin_site=self.site)

    def test_fields(self):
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
        self.assertEqual(list(self.admin.fields), fields)
        list_display = [
            "community",
            "crop",
            "season",
            "yield_with_inputs",
            "yield_without_inputs",
            "crop_unit_of_measure",
            "land_unit_of_measure",
        ]
        self.assertEqual(list(self.admin.list_display), list_display)

    def test_list_community_crop_production(self):
        response = self.client.get(reverse(self.url))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.cropproduction1.community.full_name)
        self.assertContains(response, self.cropproduction2.crop)
        self.assertContains(response, self.cropproduction2.yield_with_inputs)
        self.assertContains(response, self.cropproduction2.yield_without_inputs)

    def test_search_fields(self):
        # Also confirms *translation_fields() is working correctly
        search_fields = (
            "community__full_name",
            "community__livelihood_zone_baseline__livelihood_zone__code",
            "community__livelihood_zone_baseline__livelihood_zone__alternate_code",
            "community__livelihood_zone_baseline__name_en",
            "community__livelihood_zone_baseline__name_fr",
            "community__livelihood_zone_baseline__name_ar",
            "community__livelihood_zone_baseline__name_es",
            "community__livelihood_zone_baseline__name_pt",
            "community__livelihood_zone_baseline__reference_year_end_date",
            "crop__description_en",
            "crop__description_fr",
            "crop__description_ar",
            "crop__description_es",
            "crop__description_pt",
            "crop__common_name_en",
            "crop__common_name_fr",
            "crop__common_name_ar",
            "crop__common_name_es",
            "crop__common_name_pt",
            "crop__cpc__iexact",
            "crop__aliases",
            "crop_purpose",
            "season__name_en",
            "season__name_fr",
            "season__name_ar",
            "season__name_es",
            "season__name_pt",
            "season__aliases",
        )
        self.assertCountEqual(
            self.admin.search_fields,
            search_fields,
            "CommunityCropProductionAdmin: "
            f"Fields expected: {search_fields}. Fields found: {self.admin.search_fields}.",
        )
        response = self.client.get(reverse(self.url), {"q": self.cropproduction1.crop.description})
        self.assertEqual(response.status_code, 200)
        # Parse the HTML content of the response
        soup = BeautifulSoup(response.content, "html.parser")

        # Find the table rows in the result set
        table_rows = soup.find_all("tr")
        self.assertEqual(len(table_rows), 2)
        # Check that the table rows only contain the filtered results
        self.assertIn(str(self.cropproduction1.crop), table_rows[1].get_text())
        self.assertNotIn(str(self.cropproduction2.crop), table_rows[1].get_text())


class CommunityLivestockAdminTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        User.objects.create_superuser(username="admin", password="admin", email="admin@hea.org")
        cls.url = "admin:baseline_communitylivestock_changelist"
        cls.community1 = CommunityFactory(name="Test Community")
        cls.livestockproduction1 = CommunityLivestockFactory(
            community=cls.community1, livestock=ClassifiedProductFactory(cpc="L021001")
        )
        cls.livestockproduction2 = CommunityLivestockFactory(livestock=ClassifiedProductFactory(cpc="L021002"))
        cls.site = AdminSite()
        activate("en")

    def setUp(self):
        self.client.login(username="admin", password="admin")
        self.admin = CommunityLivestockAdmin(model=CommunityLivestock, admin_site=self.site)

    def test_fields(self):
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
        self.assertEqual(list(self.admin.fields), fields)
        list_display = [
            "community",
            "livestock",
            "wet_season_milk_production",
            "dry_season_milk_production",
        ]
        self.assertEqual(list(self.admin.list_display), list_display)

    def test_list_community_livestock(self):
        response = self.client.get(reverse(self.url))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.livestockproduction1.community.full_name)
        self.assertContains(response, self.livestockproduction2.livestock)
        self.assertContains(response, self.livestockproduction2.wet_season_milk_production)
        self.assertContains(response, self.livestockproduction2.dry_season_milk_production)

    def test_search_fields(self):
        search_fields = (
            "community__full_name",
            "community__livelihood_zone_baseline__livelihood_zone__code",
            "community__livelihood_zone_baseline__livelihood_zone__alternate_code",
            "community__livelihood_zone_baseline__name_en",
            "community__livelihood_zone_baseline__name_fr",
            "community__livelihood_zone_baseline__name_ar",
            "community__livelihood_zone_baseline__name_es",
            "community__livelihood_zone_baseline__name_pt",
            "community__livelihood_zone_baseline__reference_year_end_date",
            "livestock__common_name_en",
            "livestock__common_name_fr",
            "livestock__common_name_ar",
            "livestock__common_name_es",
            "livestock__common_name_pt",
            "livestock__description_en",
            "livestock__description_fr",
            "livestock__description_ar",
            "livestock__description_es",
            "livestock__description_pt",
            "livestock__cpc__iexact",
            "livestock__aliases",
        )
        self.assertCountEqual(self.admin.search_fields, search_fields)


class BaselineRelatedAdminSearchFieldsTestCase(SimpleTestCase):
    def test_search_fields_include_livelihood_zone_code_for_baseline_related_admins(self):
        admin_search_fields = {
            LivelihoodZoneBaselineAdmin: {"livelihood_zone__code"},
            LivelihoodStrategyAdmin: {"livelihood_zone_baseline__livelihood_zone__code"},
            KeyParameterAdmin: {"livelihood_strategy__livelihood_zone_baseline__livelihood_zone__code"},
            LivelihoodActivityAdmin: {"livelihood_zone_baseline__livelihood_zone__code"},
            WealthGroupCharacteristicValueAdmin: {"wealth_group__livelihood_zone_baseline__livelihood_zone__code"},
            WealthGroupAdmin: {"livelihood_zone_baseline__livelihood_zone__code"},
            SeasonalActivityAdmin: {"livelihood_zone_baseline__livelihood_zone__code"},
            SeasonalActivityOccurrenceAdmin: {"seasonal_activity__livelihood_zone_baseline__livelihood_zone__code"},
            CommunityCropProductionAdmin: {"community__livelihood_zone_baseline__livelihood_zone__code"},
            CommunityLivestockAdmin: {"community__livelihood_zone_baseline__livelihood_zone__code"},
            MarketPriceAdmin: {"community__livelihood_zone_baseline__livelihood_zone__code"},
            HazardAdmin: {"community__livelihood_zone_baseline__livelihood_zone__code"},
            SeasonalProductionPerformanceAdmin: {"community__livelihood_zone_baseline__livelihood_zone__code"},
            EventAdmin: {"community__livelihood_zone_baseline__livelihood_zone__code"},
            ExpandabilityFactorAdmin: {
                "wealth_group__livelihood_zone_baseline__livelihood_zone__code",
            },
            CopingStrategyAdmin: {
                "wealth_group__livelihood_zone_baseline__livelihood_zone__code",
            },
        }

        for admin_class, expected_fields in admin_search_fields.items():
            with self.subTest(admin_class=admin_class.__name__):
                self.assertTrue(expected_fields.issubset(set(admin_class.search_fields)))


class LivelihoodActivityAdminTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        User.objects.create_superuser(username="admin", password="password", email="admin@hea.org")
        cls.livelihood_zone_baseline1 = LivelihoodZoneBaselineFactory()
        cls.livelihood_zone_baseline2 = LivelihoodZoneBaselineFactory()
        cls.livelihood_strategy1 = LivelihoodStrategyFactory(
            livelihood_zone_baseline=cls.livelihood_zone_baseline1,
            strategy_type=LivelihoodStrategyType.MILK_PRODUCTION,
            additional_identifier="mukera",
        )
        cls.livelihood_strategy2 = LivelihoodStrategyFactory(
            livelihood_zone_baseline=cls.livelihood_zone_baseline2, strategy_type=LivelihoodStrategyType.FISHING
        )
        cls.activity1 = LivelihoodActivityFactory(
            livelihood_strategy=cls.livelihood_strategy1,
            strategy_type=LivelihoodStrategyType.MILK_PRODUCTION,
            livelihood_zone_baseline=cls.livelihood_zone_baseline1,
            wealth_group__livelihood_zone_baseline=cls.livelihood_zone_baseline1,
            scenario=LivelihoodActivityScenario.BASELINE,
        )
        cls.activity2 = LivelihoodActivityFactory(
            livelihood_strategy=cls.livelihood_strategy2,
            strategy_type=LivelihoodStrategyType.FISHING,
            livelihood_zone_baseline=cls.livelihood_zone_baseline2,
            wealth_group__livelihood_zone_baseline=cls.livelihood_zone_baseline2,
            scenario=LivelihoodActivityScenario.BASELINE,
        )
        cls.activity3 = LivelihoodActivityFactory(
            livelihood_strategy=cls.livelihood_strategy2,
            strategy_type=LivelihoodStrategyType.FISHING,
            livelihood_zone_baseline=cls.livelihood_zone_baseline2,
            wealth_group__livelihood_zone_baseline=cls.livelihood_zone_baseline2,
            scenario=LivelihoodActivityScenario.RESPONSE,
        )
        cls.site = AdminSite()
        activate("en")

    def setUp(self):
        self.client.login(username="admin", password="password")

    def test_search(self):
        url = reverse("admin:baseline_livelihoodactivity_changelist") + "?q=" + self.livelihood_strategy1.strategy_type
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        soup = BeautifulSoup(response.content, "html.parser")
        result_list = soup.find(id="result_list")
        result_list_str = str(result_list)
        self.assertIn(self.livelihood_strategy1.strategy_type, result_list_str)
        self.assertNotIn(self.livelihood_strategy2.strategy_type, result_list_str)

        url = (
            reverse("admin:baseline_livelihoodactivity_changelist")
            + "?q="
            + self.livelihood_strategy1.additional_identifier
        )
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        soup = BeautifulSoup(response.content, "html.parser")
        result_list = soup.find(id="result_list")
        result_list_str = str(result_list)
        self.assertIn(self.livelihood_strategy1.strategy_type, result_list_str)
        self.assertNotIn(self.livelihood_strategy2.strategy_type, result_list_str)

    def test_search_by_baseline_natural_key(self):
        zone_code = self.livelihood_zone_baseline1.livelihood_zone.code
        ref_end_date = self.livelihood_zone_baseline1.reference_year_end_date.isoformat()
        natural_key = f"{zone_code}: {ref_end_date}"
        url = reverse("admin:baseline_livelihoodactivity_changelist") + f"?q={natural_key}"
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        soup = BeautifulSoup(response.content, "html.parser")
        result_list = soup.find(id="result_list")
        result_list_str = str(result_list)
        self.assertIn(f'value="{self.activity1.pk}"', result_list_str)
        self.assertNotIn(f'value="{self.activity2.pk}"', result_list_str)

    def test_search_by_baseline_code_and_year(self):
        zone_code = self.livelihood_zone_baseline1.livelihood_zone.code
        ref_end_date = self.livelihood_zone_baseline1.reference_year_end_date
        search_term = f"{zone_code} {ref_end_date.year}"
        url = reverse("admin:baseline_livelihoodactivity_changelist") + f"?q={search_term}"
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        soup = BeautifulSoup(response.content, "html.parser")
        result_list = soup.find(id="result_list")
        result_list_str = str(result_list)
        self.assertIn(f'value="{self.activity1.pk}"', result_list_str)
        self.assertNotIn(f'value="{self.activity2.pk}"', result_list_str)

    def test_search_by_zone_code_excludes_other_zones(self):
        zone_code = self.livelihood_zone_baseline1.livelihood_zone.code
        # A Season shared across zones lists every zone code in its aliases.
        season = self.livelihood_strategy2.season
        season.aliases = [f"a ({zone_code})"]
        season.save()
        url = reverse("admin:baseline_livelihoodactivity_changelist") + f"?q={zone_code}"
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        result_list_str = str(BeautifulSoup(response.content, "html.parser").find(id="result_list"))
        self.assertIn(f'value="{self.activity1.pk}"', result_list_str)
        self.assertNotIn(f'value="{self.activity2.pk}"', result_list_str)
        self.assertNotIn(f'value="{self.activity3.pk}"', result_list_str)

    def test_get_product_common_name(self):
        modeladmin = LivelihoodActivityAdmin(LivelihoodActivity, self.site)
        self.assertEqual(
            modeladmin.get_product_common_name(self.activity1), self.livelihood_strategy1.product.common_name
        )

    def test_get_season_name(self):
        modeladmin = LivelihoodActivityAdmin(LivelihoodActivity, self.site)
        self.assertEqual(modeladmin.get_season_name(self.activity2), self.livelihood_strategy2.season.name)

    def test_get_country_name(self):
        modeladmin = LivelihoodActivityAdmin(LivelihoodActivity, self.site)
        self.assertEqual(
            modeladmin.get_country_name(self.activity1), self.livelihood_zone_baseline1.livelihood_zone.country.name
        )

    def test_filter(self):
        url = (
            reverse("admin:baseline_livelihoodactivity_changelist")
            + "?strategy_type="
            + self.livelihood_strategy1.strategy_type
        )
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)

    def test_filters(self):
        base_url = reverse("admin:baseline_livelihoodactivity_changelist")
        country = self.livelihood_zone_baseline1.livelihood_zone.country
        filters = {
            "strategy_type": self.livelihood_strategy1.strategy_type,
            "scenario": self.activity3.scenario,
            "livelihood_zone_baseline__id__exact": self.livelihood_zone_baseline1.pk,
            "wealth_group__wealth_group_category": self.activity1.wealth_group.wealth_group_category.pk,
            "livelihood_strategy__product__cpc": self.livelihood_strategy1.product.cpc,
            "livelihood_strategy__season__id__exact": self.livelihood_strategy2.season.pk,
            "livelihood_zone_baseline__livelihood_zone__country": country.iso3166a2,
        }

        for filter_name, filter_value in filters.items():
            with self.subTest(filter=filter_name):
                query_string = f"?{filter_name}={filter_value}"
                response = self.client.get(base_url + query_string)
                self.assertEqual(response.status_code, 200)

                soup = BeautifulSoup(response.content, "html.parser")
                result_list = soup.find(id="result_list")
                result_list_str = str(result_list)

                self.assertIn(str(filter_value), result_list_str)


class WealthGroupCharacteristicValueAdminTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        User.objects.create_superuser(username="admin", password="password", email="hea@test.com")
        cls.wealth_group1 = WealthGroupFactory()
        wealth_category = WealthGroupCategoryFactory(code="BO", name_en="Better Off")
        cls.wealth_group2 = WealthGroupFactory(wealth_group_category=wealth_category)
        cls.product1 = ClassifiedProductFactory()
        cls.wealth_characteristic1 = WealthCharacteristicFactory(has_product=True, has_unit_of_measure=True)
        cls.wealth_characteristic2 = WealthCharacteristicFactory(has_product=True, has_unit_of_measure=True)
        cls.wealth_group_characteristic_value1 = WealthGroupCharacteristicValueFactory(
            wealth_group=cls.wealth_group1,
            wealth_characteristic=cls.wealth_characteristic1,
            product=cls.product1,
            unit_of_measure=UnitOfMeasureFactory(),
        )
        cls.wealth_group_characteristic_value2 = WealthGroupCharacteristicValueFactory(
            wealth_group=cls.wealth_group2,
            wealth_characteristic=cls.wealth_characteristic2,
            product=ClassifiedProductFactory(),
            unit_of_measure=UnitOfMeasureFactory(),
        )
        cls.site = AdminSite()

    def setUp(self):
        self.client.login(username="admin", password="password")

    def test_search(self):
        url = (
            reverse("admin:baseline_wealthgroupcharacteristicvalue_changelist")
            + "?q="
            + self.wealth_characteristic1.name
        )
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        soup = BeautifulSoup(response.content, "html.parser")
        result_list = soup.find(id="result_list")
        result_list_str = str(result_list)
        self.assertIn(self.wealth_characteristic1.name, result_list_str)
        self.assertNotIn(self.wealth_characteristic2.name, result_list_str)

    def test_filters(self):
        base_url = reverse("admin:baseline_wealthgroupcharacteristicvalue_changelist")
        country1 = self.wealth_group1.livelihood_zone_baseline.livelihood_zone.country
        country2 = self.wealth_group2.livelihood_zone_baseline.livelihood_zone.country
        filters = {
            "wealth_group": (
                self.wealth_group1.id,
                self.wealth_group2,
            ),
            "wealth_group__wealth_group_category__code": (
                self.wealth_group1.wealth_group_category.code,
                self.wealth_group2.wealth_group_category.name,
            ),
            "wealth_group__livelihood_zone_baseline__livelihood_zone__country__iso3166a2": (
                country1.iso3166a2,
                country2.iso3166a2,
            ),
            "product": (
                self.product1.cpc,
                self.wealth_group_characteristic_value2.product.cpc,
            ),
        }
        for filter_name, filter_value in filters.items():
            with self.subTest(filter=filter_name):
                query_string = f"?{filter_name}={filter_value[0]}"
                response = self.client.get(base_url + query_string)
                self.assertEqual(response.status_code, 200)
                soup = BeautifulSoup(response.content, "html.parser")
                result_list = soup.find(id="result_list")
                result_list_str = str(result_list)
                self.assertIn(str(filter_value[0]), result_list_str)
                self.assertNotIn(str(filter_value[1]), result_list_str)


class VisibleBaselineAdminTestCase(TestCase):
    """
    Test that the Admin hides unpublished Livelihood Zone Baselines and their related data from staff users.
    """

    @classmethod
    def setUpTestData(cls):
        """
        Create published, future-dated and undated baselines with related data, and users with different access.
        """
        today = datetime.now(timezone.utc).date()
        published_baselines = [
            LivelihoodZoneBaselineFactory(publication_date=today - timedelta(days=365)),
            LivelihoodZoneBaselineFactory(publication_date=today),
        ]
        cls.unpublished_baseline = LivelihoodZoneBaselineFactory(publication_date=None)
        future_baseline = LivelihoodZoneBaselineFactory(publication_date=today + timedelta(days=30))
        cls.published_ids = {baseline.pk for baseline in published_baselines}
        cls.all_ids = cls.published_ids | {cls.unpublished_baseline.pk, future_baseline.pk}
        for baseline in [*published_baselines, cls.unpublished_baseline, future_baseline]:
            # Also creates a Community, Wealth Group and Livelihood Strategy for each baseline
            WealthGroupCharacteristicValueFactory(wealth_group__livelihood_zone_baseline=baseline)
            KeyParameterFactory(livelihood_strategy__livelihood_zone_baseline=baseline)
            CommunityCropProductionFactory(community__livelihood_zone_baseline=baseline)

        # Staff users that can view all baseline data, but not unpublished baselines
        view_permissions = Permission.objects.filter(
            content_type__app_label="baseline", codename__startswith="view_"
        ).exclude(codename="view_unpublished_livelihoodzonebaseline")
        cls.staff_user, cls.baseline_preview_user, cls.organization_preview_user = [
            UserFactory(is_superuser=False, is_staff=True) for _ in range(3)
        ]
        for user in [cls.staff_user, cls.baseline_preview_user, cls.organization_preview_user]:
            user.user_permissions.add(*view_permissions)
        # Preview access to one unpublished baseline directly, and to the other through its source organization
        cls.unpublished_baseline.preview_groups.add(GroupFactory())
        cls.baseline_preview_user.groups.add(*cls.unpublished_baseline.preview_groups.all())
        future_baseline.source_organization.preview_groups.add(GroupFactory())
        cls.organization_preview_user.groups.add(*future_baseline.source_organization.preview_groups.all())
        cls.superuser = UserFactory(is_superuser=True, is_staff=True)
        cls.visible_ids = {
            cls.staff_user: cls.published_ids,
            cls.baseline_preview_user: cls.published_ids | {cls.unpublished_baseline.pk},
            cls.organization_preview_user: cls.published_ids | {future_baseline.pk},
            cls.superuser: cls.all_ids,
        }

    def get_baseline_ids(self, model_admin, user) -> set[int]:
        """
        Return the ids of the baselines that the rows in the admin queryset belong to.
        """
        request = RequestFactory().get("/")
        request.user = user
        lookup = model_admin.baseline_lookup
        path = lookup if lookup == "pk" else f"{lookup}__pk"
        return set(model_admin.get_queryset(request).values_list(path, flat=True))

    def test_users_only_see_published_baselines_and_their_previews(self):
        """
        Staff users only see published baselines and those they can preview, while superusers see everything.
        """
        baseline_model_admins = [
            model_admin
            for model, model_admin in admin.site._registry.items()
            if model._meta.app_label == "baseline" and model not in (SourceOrganization, LivelihoodZone)
        ]
        for model_admin in baseline_model_admins:
            self.assertIsInstance(model_admin, VisibleBaselineAdminMixin, type(model_admin).__name__)
            superuser_ids = self.get_baseline_ids(model_admin, self.superuser)
            if model_admin.model in (LivelihoodZoneBaseline, WealthGroup, KeyParameter, CommunityCropProduction):
                self.assertEqual(superuser_ids, self.all_ids)
            for user, visible_ids in self.visible_ids.items():
                with self.subTest(model_admin=type(model_admin).__name__, user=user.username):
                    # Each user sees exactly the part of what superusers see that belongs to their visible baselines
                    self.assertEqual(self.get_baseline_ids(model_admin, user), superuser_ids & visible_ids)

        # The changelist, change and home pages behave the same way
        changelist_url = reverse("admin:baseline_livelihoodzonebaseline_changelist")
        change_url = reverse("admin:baseline_livelihoodzonebaseline_change", args=[self.unpublished_baseline.pk])
        self.client.force_login(self.staff_user)
        response = self.client.get(changelist_url)
        self.assertEqual({obj.pk for obj in response.context["cl"].result_list}, self.published_ids)
        # The Admin redirects to the index page when the object is not in the queryset
        self.assertRedirects(self.client.get(change_url), reverse("admin:index"))
        # The dashboard stats count one Wealth Group Characteristic Value per baseline
        self.assertEqual(self.get_dashboard_stats()[:2], ["2", "2"])
        self.client.force_login(self.baseline_preview_user)
        self.assertEqual(self.client.get(change_url).status_code, 200)
        self.assertEqual(self.get_dashboard_stats()[:2], ["3", "3"])
        self.client.force_login(self.superuser)
        response = self.client.get(changelist_url)
        self.assertEqual({obj.pk for obj in response.context["cl"].result_list}, self.all_ids)
        self.assertEqual(self.client.get(change_url).status_code, 200)
        self.assertEqual(self.get_dashboard_stats()[:2], ["4", "4"])

    def get_dashboard_stats(self) -> list[str]:
        """
        Return the numbers shown in the dashboard stats bar on the Admin home page for the logged-in user.
        """
        response = self.client.get(reverse("admin:index"))
        soup = BeautifulSoup(response.content, "html.parser")
        return [stat.get_text(strip=True) for stat in soup.select(".dashboard-stats .stat-number")]

    def test_activity_subclass_form_only_accepts_visible_baselines(self):
        """
        Test that the change form for a Livelihood Activity subclass only accepts visible Wealth Groups and Strategies.

        LivelihoodActivityAdmin.get_form uses a different form for each subclass, which must still exclude the
        Wealth Groups and Livelihood Strategies of hidden baselines from the choices it validates against.
        """
        request = RequestFactory().get("/")
        request.user = self.staff_user
        form_class = admin.site.get_model_admin(LivelihoodActivity).get_form(request, MilkProductionFactory())
        for field in ("wealth_group", "livelihood_strategy"):
            with self.subTest(field=field):
                choices = form_class.base_fields[field].queryset
                self.assertTrue(choices.filter(livelihood_zone_baseline__in=self.published_ids).exists())
                self.assertFalse(choices.filter(livelihood_zone_baseline=self.unpublished_baseline).exists())
