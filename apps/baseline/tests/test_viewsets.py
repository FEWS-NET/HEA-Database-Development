import csv
import datetime
import json
import logging
import warnings
from datetime import timedelta
from io import StringIO

import pandas as pd
from bs4 import BeautifulSoup
from django.contrib.auth.models import AnonymousUser, User
from django.contrib.gis.geos import MultiPolygon, Polygon
from django.core.cache import cache
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db import connection
from django.db.models import (
    Case,
    ExpressionWrapper,
    F,
    FloatField,
    OuterRef,
    QuerySet,
    Subquery,
    Value,
    When,
)
from django.db.models.functions import Coalesce
from django.test import override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import NoReverseMatch, reverse
from django.utils.http import http_date
from django.utils.timezone import now
from hea.urls import router
from rest_framework.request import Request
from rest_framework.test import APIRequestFactory, APITestCase

from baseline.mixins import VisibleBaselineMixin
from baseline.models import (
    KeyParameter,
    LivelihoodActivity,
    LivelihoodProductCategory,
    LivelihoodZone,
    LivelihoodZoneBaseline,
    SourceOrganization,
    WealthGroup,
)
from baseline.serializers import BaselineLivelihoodActivitySerializer
from common.fields import translation_fields
from common.tests.factories import (
    ClassifiedProductFactory,
    CountryFactory,
    GroupFactory,
    UserFactory,
)
from metadata.models import LivelihoodActivityScenario, LivelihoodStrategyType
from metadata.tests.factories import (
    CharacteristicGroupFactory,
    LivelihoodSystemFactory,
    SeasonalActivityTypeFactory,
    WealthCharacteristicFactory,
    WealthGroupCategoryFactory,
)

from .factories import (
    BaselineLivelihoodActivityFactory,
    BaselineWealthGroupFactory,
    ButterProductionFactory,
    CommunityCropProductionFactory,
    CommunityFactory,
    CommunityLivestockFactory,
    CommunityWealthGroupFactory,
    CopingStrategyFactory,
    CropProductionFactory,
    EventFactory,
    ExpandabilityFactorFactory,
    FishingFactory,
    FoodPurchaseFactory,
    HazardFactory,
    HuntingFactory,
    KeyParameterFactory,
    LivelihoodActivityFactory,
    LivelihoodProductCategoryFactory,
    LivelihoodStrategyFactory,
    LivelihoodZoneBaselineFactory,
    LivelihoodZoneFactory,
    LivestockSaleFactory,
    MarketPriceFactory,
    MeatProductionFactory,
    MilkProductionFactory,
    OtherCashIncomeFactory,
    OtherPurchaseFactory,
    PaymentInKindFactory,
    ReliefGiftOtherFactory,
    ResponseLivelihoodActivityFactory,
    SeasonalActivityFactory,
    SeasonalActivityOccurrenceFactory,
    SeasonalProductionPerformanceFactory,
    SourceOrganizationFactory,
    WealthGroupCharacteristicValueFactory,
    WealthGroupFactory,
    WildFoodGatheringFactory,
)

warnings.filterwarnings("error", r"Forbidden: .*")


class SourceOrganizationViewSetTestCase(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.num_records = 5
        cls.data = [SourceOrganizationFactory() for _ in range(cls.num_records)]
        cls.user = User.objects.create_superuser("test", "test@test.com", "password")

    def setUp(self):
        self.url = reverse("sourceorganization-list")
        self.url_get = lambda n: reverse("sourceorganization-detail", args=(self.data[n].pk,))

    def test_get_record(self):
        response = self.client.get(self.url_get(0))
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.json(), dict)
        # assertCountEqual checks elements match in any order
        expected_fields = (
            "id",
            "name",
            "full_name",
            "description",
        )
        self.assertCountEqual(
            response.json().keys(),
            expected_fields,
            f"SourceOrganization: Fields expected: {expected_fields}. Fields found: {response.json().keys()}.",
        )

    def test_patch_requires_authentication(self):
        logging.disable(logging.CRITICAL)
        response = self.client.patch(self.url_get(0), {"created": self.data[1].created})
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 403)

    def test_delete_requires_authentication(self):
        logging.disable(logging.CRITICAL)
        response = self.client.delete(self.url_get(0))
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 403)

    def test_patch(self):
        self.client.force_login(self.user)
        new_value = self.client.get(self.url_get(1)).json()["name"] + "X"
        logging.disable(logging.CRITICAL)
        response = self.client.patch(self.url_get(0), {"name": new_value})
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 200)
        response = self.client.get(self.url_get(0))
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.json(), dict)
        self.assertIn("name", response.json())
        self.assertEqual(response.json()["name"], new_value)

    def test_list_returns_all_records(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), self.num_records)

    def test_list_returns_filtered_data(self):
        response = self.client.get(
            self.url,
            {
                "id": self.data[0].id,
                "name": self.data[0].name,
                "full_name": self.data[0].full_name,
                "description": self.data[0].description,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 1)

    def test_search(self):
        response = self.client.get(
            self.url,
            {
                "search": self.data[0].name,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertGreater(len(response.json()), 0)
        self.assertLess(len(response.json()), self.num_records)
        response = self.client.get(
            self.url,
            {
                "search": self.data[0].name + "xyz",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 0)

    def test_json(self):
        response = self.client.get(self.url, {"format": "json"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), self.num_records)

    def test_csv(self):
        response = self.client.get(self.url, {"format": "csv"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"][:8], "text/csv")
        try:
            content = "".join([s.decode("utf-8") for s in response.streaming_content])
        except AttributeError:
            content = response.content.decode("utf-8")
        df = pd.read_csv(StringIO(content)).fillna("")
        self.assertEqual(len(df), self.num_records)

    def test_html(self):
        response = self.client.get(self.url, {"format": "html"})
        self.assertEqual(response.status_code, 200)
        try:
            content = "".join([s.decode("utf-8") for s in response.streaming_content])
        except AttributeError:
            content = response.content
        df = pd.read_html(content)[0].fillna("")
        self.assertEqual(len(df), self.num_records + 1)


class LivelihoodZoneViewSetTestCase(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.num_records = 5
        cls.data = [LivelihoodZoneFactory() for _ in range(cls.num_records)]
        cls.user = User.objects.create_superuser("test", "test@test.com", "password")

    def setUp(self):
        self.url = reverse("livelihoodzone-list")
        self.url_get = lambda n: reverse("livelihoodzone-detail", args=(self.data[n].pk,))

    def test_get_record(self):
        response = self.client.get(self.url_get(0))
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.json(), dict)
        expected_fields = (
            "code",
            "alternate_code",
            "name",
            "description",
            "country",
            "country_name",
        )
        self.assertCountEqual(
            response.json().keys(),
            expected_fields,
            f"LivelihoodZone: Fields expected: {expected_fields}. Fields found: {response.json().keys()}.",
        )

    def test_patch_requires_authentication(self):
        logging.disable(logging.CRITICAL)
        response = self.client.patch(self.url_get(0), {"modified": self.data[1].modified})
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 403)

    def test_delete_requires_authentication(self):
        logging.disable(logging.CRITICAL)
        response = self.client.delete(self.url_get(0))
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 403)

    def test_list_returns_all_records(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), self.num_records)

    def test_list_returns_filtered_data(self):
        response = self.client.get(
            self.url,
            {
                "code": self.data[0].code,
                "name": self.data[0].name,
                "description": self.data[0].description,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 1)

    def test_search(self):
        response = self.client.get(
            self.url,
            {
                "search": self.data[0].code,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertGreater(len(response.json()), 0)
        self.assertLess(len(response.json()), self.num_records)
        response = self.client.get(
            self.url,
            {
                "search": self.data[0].code + "xyz",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 0)

    def test_json(self):
        response = self.client.get(self.url, {"format": "json"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), self.num_records)

    def test_csv(self):
        response = self.client.get(self.url, {"format": "csv"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"][:8], "text/csv")
        try:
            content = "".join([s.decode("utf-8") for s in response.streaming_content])
        except AttributeError:
            content = response.content.decode("utf-8")
        df = pd.read_csv(StringIO(content)).fillna("")
        self.assertEqual(len(df), self.num_records)

    def test_html(self):
        response = self.client.get(self.url, {"format": "html"})
        self.assertEqual(response.status_code, 200)
        try:
            content = "".join([s.decode("utf-8") for s in response.streaming_content])
        except AttributeError:
            content = response.content
        df = pd.read_html(content)[0].fillna("")
        self.assertEqual(len(df), self.num_records + 1)

    def test_filter_by_country(self):
        country = CountryFactory(
            iso3166a2="AA",
            iso3166a3="AAA",
            iso3166n3=911,
            iso_en_ro_name="A Country",
            iso_en_name="AA Country",
            name="AA Country",
        )
        LivelihoodZoneFactory(country=country)
        response = self.client.get(self.url, {"country": country.iso3166a2})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(json.loads(response.content)), 1)
        response = self.client.get(self.url, {"country": country.iso_en_ro_name})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(json.loads(response.content.decode("utf-8"))), 1)
        response = self.client.get(self.url, {"country": country.iso_en_name})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(json.loads(response.content.decode("utf-8"))), 1)

    def test_pagination_for_browsable_api(self):
        LivelihoodZoneFactory.create_batch(100)
        response = self.client.get(self.url, {"format": "json"})
        self.assertEqual(response.status_code, 200)
        # Check that the response contains all 100 items (no pagination for JSON)
        self.assertEqual(len(response.data), 100 + self.num_records)

        response = self.client.get(self.url, {"format": "api"})
        self.assertEqual(response.status_code, 200)
        soup = BeautifulSoup(response.content, "html.parser")
        json_section = soup.find("pre", class_="content-holder")
        # Extract text and clean HTML tags to look for the JSON data inside
        raw_json_text = json_section.get_text()
        soup_cleaned = BeautifulSoup(raw_json_text, "html.parser")
        cleaned_json_text = soup_cleaned.get_text()
        json_data = json.loads(cleaned_json_text)
        # Check that the paginated response contains only 50 items
        self.assertEqual(len(json_data["results"]), 50)

    def test_json_pagination_with_page_size(self):
        LivelihoodZoneFactory.create_batch(100)
        response = self.client.get(self.url, {"format": "json"})
        self.assertEqual(response.status_code, 200)
        # Check that the response contains all 100 items (no pagination for JSON)
        self.assertEqual(len(response.data), 100 + self.num_records)
        # Check that the page_size for json format works
        response = self.client.get(self.url, {"format": "json", "page_size": 20})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data["results"]), 20)


class LivelihoodZoneBaselineViewSetTestCase(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.num_records = 5
        cls.data = [LivelihoodZoneBaselineFactory() for _ in range(cls.num_records)]
        cls.user = User.objects.create_superuser("test", "test@test.com", "password")
        cls.population_estimates = sorted(
            [record.population_estimate for record in LivelihoodZoneBaseline.objects.all()]
        )

    def setUp(self):
        self.url = reverse("livelihoodzonebaseline-list")
        self.url_get = lambda n: reverse("livelihoodzonebaseline-detail", args=(self.data[n].pk,))

    def test_get_record(self):
        response = self.client.get(self.url_get(0))
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.json(), dict)
        expected_fields = (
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
            *translation_fields("profile_report"),
            "reference_year_start_date",
            "reference_year_end_date",
            "valid_from_date",
            "valid_to_date",
            "population_source",
            "population_estimate",
            "baseline_average_household_size",
            "poor_average_household_size",
            "currency",
            "annual_kcals_cost",
        )
        self.assertCountEqual(
            response.json().keys(),
            expected_fields,
            "LivelihoodZoneBaseline: "
            f"Fields expected: {expected_fields}. "
            f"Fields found: {response.json().keys()}.",
        )

    def test_patch_requires_authentication(self):
        logging.disable(logging.CRITICAL)
        response = self.client.patch(self.url_get(0), {"created": self.data[1].created})
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 403)

    def test_delete_requires_authentication(self):
        logging.disable(logging.CRITICAL)
        response = self.client.delete(self.url_get(0))
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 403)

    def test_patch(self):
        self.client.force_login(self.user)
        new_value = self.client.get(self.url_get(1)).json()["primary_livelihood_system"]
        logging.disable(logging.CRITICAL)
        response = self.client.patch(self.url_get(0), {"primary_livelihood_system": new_value})
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 200)
        response = self.client.get(self.url_get(0))
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.json(), dict)
        self.assertIn("primary_livelihood_system", response.json())
        self.assertEqual(response.json()["primary_livelihood_system"], new_value)

    def test_list_returns_all_records(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), self.num_records)

    def test_list_returns_filtered_data(self):
        response = self.client.get(
            self.url,
            {
                "id": self.data[0].id,
                "population_source": self.data[0].population_source,
                "population_estimate": self.data[0].population_estimate,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 1)

    def test_search(self):
        baseline = LivelihoodZoneBaselineFactory(population_source="Government statistics agency")
        response = self.client.get(
            self.url,
            {
                "search": baseline.population_source,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertGreater(len(response.json()), 0)
        self.assertEqual(len(response.json()), 1)
        self.assertEqual(response.json()[0]["population_source"], baseline.population_source)
        response = self.client.get(
            self.url,
            {
                "search": self.data[0].population_source + "xyz",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 0)

    def test_json(self):
        response = self.client.get(self.url, {"format": "json"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), self.num_records)

    def test_csv(self):
        response = self.client.get(self.url, {"format": "csv"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"][:8], "text/csv")
        try:
            content = "".join([s.decode("utf-8") for s in response.streaming_content])
        except AttributeError:
            content = response.content.decode("utf-8")
        df = pd.read_csv(StringIO(content)).fillna("")
        self.assertEqual(len(df), self.num_records)

    def test_html(self):
        response = self.client.get(self.url, {"format": "html"})
        self.assertEqual(response.status_code, 200)
        try:
            content = "".join([s.decode("utf-8") for s in response.streaming_content])
        except AttributeError:
            content = response.content
        df = pd.read_html(content)[0].fillna("")
        self.assertEqual(len(df), self.num_records + 1)

    def test_geojson_format(self):
        response = self.client.get(self.url, {"format": "geojson"})
        self.assertEqual(response.status_code, 200)
        # Ensure Content-Type is 'application/geo+json'
        self.assertEqual(response["Content-Type"], "application/geo+json")

        json_response = response.json()
        self.assertEqual(json_response["type"], "FeatureCollection")
        # Check if 'features' is present in the response
        self.assertIn("features", json_response)

        self.assertEqual(len(json_response["features"]), self.num_records)
        feature = json_response["features"][0]
        self.assertIn("geometry", feature)
        self.assertIn("properties", feature)

    def test_geojson_serves_simplified_geography(self):
        """
        GeoJSON serves the simplified geography rounded to 5 decimal places, falling back to the full geography for a
        baseline that has not been simplified yet.
        """
        full = MultiPolygon(Polygon(((0, 0), (1.123456789, 0), (1, 1), (0, 0))), srid=4326)
        simplified = MultiPolygon(Polygon(((0, 0), (2.123456789, 0), (2, 2), (0, 0))), srid=4326)
        LivelihoodZoneBaseline.objects.filter(pk=self.data[0].pk).update(
            geography=full, simplified_geography=simplified
        )
        LivelihoodZoneBaseline.objects.filter(pk=self.data[1].pk).update(geography=full)
        with CaptureQueriesContext(connection) as queries:
            response = self.client.get(self.url, {"format": "geojson"})
        self.assertEqual(response.status_code, 200)
        geometries = {feature["id"]: feature["geometry"] for feature in response.json()["features"]}
        self.assertEqual(geometries[self.data[0].pk]["coordinates"], [[[[0, 0], [2.12346, 0], [2, 2], [0, 0]]]])
        self.assertEqual(geometries[self.data[1].pk]["coordinates"], [[[[0, 0], [1.12346, 0], [1, 1], [0, 0]]]])
        self.assertIsNone(geometries[self.data[2].pk])

        # The fallback is loaded in the same query, so another unsimplified baseline doesn't add a query
        LivelihoodZoneBaseline.objects.filter(pk=self.data[2].pk).update(geography=full)
        with self.assertNumQueries(len(queries)):
            self.client.get(self.url, {"format": "geojson"})

    def test_filter_by_country(self):
        country = CountryFactory(
            iso3166a2="AA",
            iso3166a3="AAA",
            iso3166n3=911,
            iso_en_ro_name="A Country",
            iso_en_name="AA Country",
            name="AA Country",
        )
        LivelihoodZoneBaselineFactory(livelihood_zone__country=country)
        response = self.client.get(self.url, {"country": country.iso3166a2})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(json.loads(response.content)), 1)
        response = self.client.get(self.url, {"country": country.iso_en_ro_name})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(json.loads(response.content.decode("utf-8"))), 1)

    def test_population_estimate_range_filter(self):
        min_estimate = self.population_estimates[0]
        max_estimate = self.population_estimates[-1]

        # Test filtering with a range that should include all records
        response = self.client.get(
            self.url,
            {
                "population_estimate_min": min_estimate,
                "population_estimate_max": max_estimate,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data), self.num_records)

        # Test filtering for subset of the records
        second_smallest = self.population_estimates[1]
        second_largest = self.population_estimates[3]
        response = self.client.get(
            self.url,
            {
                "population_estimate_min": second_smallest,
                "population_estimate_max": second_largest,
            },
        )
        self.assertEqual(response.status_code, 200)
        filtered_records = [_response["population_estimate"] for _response in response.data]
        self.assertTrue(all(second_smallest <= r <= second_largest for r in filtered_records))

        # Test filtering with a range that excludes all records
        response = self.client.get(
            self.url,
            {
                "population_estimate_min": max_estimate + 1,
                "population_estimate_max": max_estimate + 1000,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data), 0)

    def test_filter_by_product(self):
        product = ClassifiedProductFactory(
            cpc="K0111",
            description_en="my product",
            common_name_en="common",
            kcals_per_unit=550,
            aliases=["test alias"],
        )
        ClassifiedProductFactory(cpc="K01111")
        baseline = LivelihoodZoneBaselineFactory()
        LivelihoodStrategyFactory(product=product, livelihood_zone_baseline=baseline)
        response = self.client.get(self.url, {"product": "K011"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(json.loads(response.content)), 1)
        # filter by cpc
        response = self.client.get(self.url, {"product": "K0111"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(json.loads(response.content)), 1)
        # filter by cpc startswith
        response = self.client.get(self.url, {"product": "K01111"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(json.loads(response.content)), 0)
        # filter by description icontains
        response = self.client.get(self.url, {"product": "my"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(json.loads(response.content.decode("utf-8"))), 1)
        # filter by description
        response = self.client.get(self.url, {"product": "my product"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(json.loads(response.content.decode("utf-8"))), 1)
        # filter by alias
        response = self.client.get(self.url, {"product": "test"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(json.loads(response.content.decode("utf-8"))), 1)

    def test_filter_by_wealth_characteristic(self):
        baseline = LivelihoodZoneBaselineFactory()
        wealth_characteristic = WealthCharacteristicFactory()
        WealthGroupCharacteristicValueFactory(
            wealth_group__livelihood_zone_baseline=baseline, wealth_characteristic=wealth_characteristic
        )
        response = self.client.get(self.url, {"wealth_characteristic": wealth_characteristic.code})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(json.loads(response.content.decode("utf-8"))), 1)
        response = self.client.get(self.url, {"wealth_characteristic": wealth_characteristic.name})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 1)

    def test_as_of_date_filter_returns_valid_baselines(self):
        """
        Test that the as_of_date filter returns only baselines valid as of the specified date.
        """
        today = datetime.date.today()

        # Baseline that expired in the past
        expired_baseline = LivelihoodZoneBaselineFactory(
            valid_from_date=today - datetime.timedelta(days=365),
            valid_to_date=today - datetime.timedelta(days=30),
        )

        # Baseline currently valid
        current_baseline = LivelihoodZoneBaselineFactory(
            valid_from_date=today - datetime.timedelta(days=30),
            valid_to_date=today + datetime.timedelta(days=365),
        )

        # Baseline that starts in the future (not yet valid)
        future_baseline = LivelihoodZoneBaselineFactory(
            valid_from_date=today + datetime.timedelta(days=30),
            valid_to_date=today + datetime.timedelta(days=365),
        )

        # Test default behavior (no as_of_date param) - should return all baselines
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        baseline_ids = [b["id"] for b in response.json()]
        self.assertIn(current_baseline.id, baseline_ids)
        self.assertIn(expired_baseline.id, baseline_ids)
        self.assertIn(future_baseline.id, baseline_ids)

        # Test with explicit as_of_date=today - should filter to current baselines
        response = self.client.get(self.url, {"as_of_date": today.isoformat()})
        self.assertEqual(response.status_code, 200)
        baseline_ids = [b["id"] for b in response.json()]
        self.assertIn(current_baseline.id, baseline_ids)
        self.assertNotIn(expired_baseline.id, baseline_ids)
        self.assertNotIn(future_baseline.id, baseline_ids)

        # Test with a past date when expired_baseline was still valid
        # current_baseline hadn't started yet, so it should be excluded
        past_date = today - datetime.timedelta(days=180)
        response = self.client.get(self.url, {"as_of_date": past_date.isoformat()})
        self.assertEqual(response.status_code, 200)
        baseline_ids = [b["id"] for b in response.json()]
        self.assertIn(expired_baseline.id, baseline_ids)
        self.assertNotIn(current_baseline.id, baseline_ids)  # hadn't started yet
        self.assertNotIn(future_baseline.id, baseline_ids)

        # Test with a future date when future_baseline will be valid
        future_date = today + datetime.timedelta(days=60)
        response = self.client.get(self.url, {"as_of_date": future_date.isoformat()})
        self.assertEqual(response.status_code, 200)
        baseline_ids = [b["id"] for b in response.json()]
        self.assertNotIn(expired_baseline.id, baseline_ids)
        self.assertIn(current_baseline.id, baseline_ids)
        self.assertIn(future_baseline.id, baseline_ids)

        # Baseline with null valid_from_date (valid from the beginning of time)
        baseline_no_from = LivelihoodZoneBaselineFactory(
            valid_from_date=None,
            valid_to_date=today + datetime.timedelta(days=365),
        )
        # Baseline with null valid_to_date (valid indefinitely)
        baseline_no_to = LivelihoodZoneBaselineFactory(
            valid_from_date=today - datetime.timedelta(days=365),
            valid_to_date=None,
        )
        # Baseline with both dates null (always valid)
        baseline_no_dates = LivelihoodZoneBaselineFactory(
            valid_from_date=None,
            valid_to_date=None,
        )
        # Test default behavior - all three should be returned
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        baseline_ids = [b["id"] for b in response.json()]
        self.assertIn(baseline_no_from.id, baseline_ids)
        self.assertIn(baseline_no_to.id, baseline_ids)
        self.assertIn(baseline_no_dates.id, baseline_ids)

    def test_conditional_request_headers(self):
        cache.clear()  # Clear cache to ensure clean state

        # Test that 200 response includes ETag, Last-Modified and Cache-Control headers
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertIn("ETag", response.headers)
        self.assertIn("Last-Modified", response.headers)
        self.assertIn("Cache-Control", response.headers)
        self.assertTrue(response.headers["ETag"].startswith('W/"'))  # Weak ETag format

        # Test If-None-Match returns 304 when not modified
        etag = response.headers["ETag"]
        cache.clear()
        response = self.client.get(self.url, HTTP_IF_NONE_MATCH=etag)
        self.assertEqual(response.status_code, 304)
        self.assertIn("Cache-Control", response.headers)

        # Test If-None-Match returns 200 when data is modified
        cache.clear()  # Clear cache before testing modified data
        baseline = self.data[0]
        baseline.population_source = "Updated source"
        baseline.save()
        response = self.client.get(self.url, HTTP_IF_NONE_MATCH=etag)
        self.assertEqual(response.status_code, 200)
        self.assertNotEqual(response.headers["ETag"], etag)

        # Test If-Modified-Since with future date returns 304
        cache.clear()
        future_date = http_date((now() + timedelta(days=1)).timestamp())
        response = self.client.get(self.url, HTTP_IF_MODIFIED_SINCE=future_date)
        self.assertEqual(response.status_code, 304)
        self.assertIn("Cache-Control", response.headers)


class LivelihoodZoneBaselineFacetedSearchViewTestCase(APITestCase):
    def setUp(self):
        self.livelihood_system1 = LivelihoodSystemFactory()
        self.baseline1 = LivelihoodZoneBaselineFactory(primary_livelihood_system=self.livelihood_system1)
        self.baseline2 = LivelihoodZoneBaselineFactory(primary_livelihood_system=self.livelihood_system1)
        self.baseline3 = LivelihoodZoneBaselineFactory()
        self.product1 = ClassifiedProductFactory(
            cpc="K0111",
            description_en="my test",
            common_name_en="common",
            kcals_per_unit=550,
            aliases=["test alias"],
        )
        self.product2 = ClassifiedProductFactory(
            cpc="L0111",
            description_en="my mukera",
            common_name_en="common mukera",
            kcals_per_unit=550,
        )
        LivelihoodStrategyFactory(
            product=self.product1,
            livelihood_zone_baseline=self.baseline1,
            strategy_type=LivelihoodStrategyType.FOOD_PURCHASE,
        )
        self.characteristic1 = WealthCharacteristicFactory(description_en="my test")
        self.characteristic2 = WealthCharacteristicFactory(description_en="my mukera", description_fr="my test")
        WealthGroupCharacteristicValueFactory(
            wealth_group__livelihood_zone_baseline=self.baseline1, wealth_characteristic=self.characteristic1
        )
        WealthGroupCharacteristicValueFactory(
            wealth_group__livelihood_zone_baseline=self.baseline2, wealth_characteristic=self.characteristic2
        )
        self.characteristic3 = WealthCharacteristicFactory()
        self.strategy = LivelihoodStrategyFactory(
            product=self.product1,
            livelihood_zone_baseline=self.baseline3,
            strategy_type=LivelihoodStrategyType.FOOD_PURCHASE,
        )
        self.baseline = LivelihoodZoneBaselineFactory(primary_livelihood_system=self.livelihood_system1)
        self.url = reverse("livelihood-zone-baseline-faceted-search")

    def test_search_with_product(self):
        # Test when search matches entries
        response = self.client.get(self.url, {"search": self.product1.description_en, "language": "en"})
        self.assertEqual(response.status_code, 200)
        search_data = response.data
        self.assertEqual(len(search_data["products"]), 1)
        self.assertEqual(search_data["products"][0]["count"], 2)  # 2 zones have this product
        # confirm the product value is correct
        self.assertEqual(search_data["products"][0]["value"], self.product1.cpc)
        # confirm livelihood_zone_baselines are present with correct data
        baselines = search_data["products"][0]["livelihood_zone_baselines"]
        self.assertEqual(len(baselines), 2)
        baseline_ids = {b["id"] for b in baselines}
        self.assertEqual(baseline_ids, {self.baseline1.id, self.baseline3.id})
        for b in baselines:
            self.assertIn("name", b)
            self.assertIn("livelihood_zone__code", b)
            self.assertIn("reference_year_end_date", b)
        # Apply the filters to the baseline
        baseline_url = reverse("livelihoodzonebaseline-list")
        response = self.client.get(
            baseline_url,
            {search_data["products"][0]["filter"]: search_data["products"][0]["value"]},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(json.loads(response.content)), 2)
        data = json.loads(response.content)
        self.assertTrue(any(d["name"] == self.baseline1.name for d in data))
        self.assertTrue(any(d["name"] == self.baseline3.name for d in data))
        self.assertFalse(any(d["name"] == self.baseline2.name for d in data))

        # Find the item matching characteristic1 (not relying on order)
        characteristic1_item = next(item for item in search_data["items"] if item["value"] == self.characteristic1.pk)
        response = self.client.get(
            baseline_url,
            {characteristic1_item["filter"]: characteristic1_item["value"]},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(json.loads(response.content)), 1)
        data = json.loads(response.content)
        self.assertTrue(any(d["name"] == self.baseline1.name for d in data))
        self.assertFalse(any(d["name"] == self.baseline2.name for d in data))
        self.assertFalse(any(d["name"] == self.baseline3.name for d in data))
        # Search by the second product
        response = self.client.get(
            self.url,
            {
                "search": self.product2.description_en,
            },
        )
        self.assertEqual(response.status_code, 200)
        search_data = response.data
        self.assertEqual(len(search_data["products"]), 0)

    def test_search_with_wealth_characterstics(self):
        # Test when search matches entries
        response = self.client.get(self.url, {"search": self.characteristic1.description_en})
        self.assertEqual(response.status_code, 200)
        data = response.data
        self.assertEqual(len(data["items"]), 2)
        self.assertEqual(data["items"][0]["count"], 1)  # 1 zone for this characteristic
        self.assertEqual(data["items"][1]["count"], 1)  # 1 zone for this characteristic
        # confirm livelihood_zone_baselines are present on each item
        for item in data["items"]:
            self.assertIn("livelihood_zone_baselines", item)
            self.assertEqual(len(item["livelihood_zone_baselines"]), 1)
            self.assertIn("id", item["livelihood_zone_baselines"][0])
            self.assertIn("name", item["livelihood_zone_baselines"][0])
            self.assertIn("livelihood_zone__code", item["livelihood_zone_baselines"][0])
            self.assertIn("reference_year_end_date", item["livelihood_zone_baselines"][0])
        # Search by the second characteristic
        response = self.client.get(
            self.url,
            {
                "search": self.characteristic2.description_en,
            },
        )
        self.assertEqual(response.status_code, 200)
        data = response.data
        self.assertEqual(len(data["items"]), 1)
        self.assertEqual(data["items"][0]["count"], 1)  # 1 zone for this characteristic
        # Search by the third characteristic
        response = self.client.get(
            self.url,
            {
                "search": self.characteristic3.description_en,
            },
        )
        data = response.data
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(data["items"]), 0)

    def test_search_with_livelihood_strategy_type(self):
        # Create products with "goat" in the name for partial match testing
        goat_product = ClassifiedProductFactory(
            cpc="L09901AA",
            description_en="Goats",
            common_name_en="Goat",
        )
        goat_meat_product = ClassifiedProductFactory(
            cpc="L09902AA",
            description_en="Goat Meat",
            common_name_en="Goat Meat",
        )
        goat_milk_product = ClassifiedProductFactory(
            cpc="L09903AA",
            description_en="Goat's Milk",
            common_name_en="Goat Milk",
        )
        # Create strategies linking products to baselines with specific strategy types
        LivelihoodStrategyFactory(
            product=goat_milk_product,
            livelihood_zone_baseline=self.baseline1,
            strategy_type=LivelihoodStrategyType.MILK_PRODUCTION,
        )
        LivelihoodStrategyFactory(
            product=goat_meat_product,
            livelihood_zone_baseline=self.baseline2,
            strategy_type=LivelihoodStrategyType.MEAT_PRODUCTION,
        )
        LivelihoodStrategyFactory(
            product=goat_product,
            livelihood_zone_baseline=self.baseline3,
            strategy_type=LivelihoodStrategyType.LIVESTOCK_SALE,
        )
        # Test that search "Milk" returns MilkProduction in livelihood_strategy_types facet
        response = self.client.get(self.url, {"search": "Milk"})
        self.assertEqual(response.status_code, 200)
        data = response.data
        self.assertIn("livelihood_strategy_types", data)
        strategy_type_results = data["livelihood_strategy_types"]
        milk_results = [r for r in strategy_type_results if r["value"] == "MilkProduction"]
        self.assertEqual(len(milk_results), 1)
        self.assertEqual(milk_results[0]["filter"], "strategy_type")
        self.assertEqual(milk_results[0]["value_label"], "Milk Production")
        self.assertEqual(milk_results[0]["count"], 1)
        # confirm livelihood_zone_baselines on strategy type result
        baselines = milk_results[0]["livelihood_zone_baselines"]
        self.assertEqual(len(baselines), 1)
        self.assertEqual(baselines[0]["id"], self.baseline1.id)
        self.assertIn("name", baselines[0])
        self.assertIn("livelihood_zone__code", baselines[0])
        self.assertIn("reference_year_end_date", baselines[0])

        # Test that search "goat" returns multiple goat-related products
        response = self.client.get(self.url, {"search": "goat", "language": "en"})
        self.assertEqual(response.status_code, 200)
        data = response.data
        product_results = data["products"]
        product_cpcs = {r["value"] for r in product_results}
        self.assertIn(goat_product.cpc, product_cpcs)
        self.assertIn(goat_meat_product.cpc, product_cpcs)
        self.assertIn(goat_milk_product.cpc, product_cpcs)
        self.assertEqual(len(product_results), 3)

        # Test that searching the French strategy type label "viande" matches MeatProduction
        response = self.client.get(self.url, {"search": "viande", "language": "fr"})
        self.assertEqual(response.status_code, 200)
        data = response.data
        strategy_type_results = data["livelihood_strategy_types"]
        meat_results = [r for r in strategy_type_results if r["value"] == "MeatProduction"]
        self.assertEqual(len(meat_results), 1)
        self.assertEqual(meat_results[0]["value_label"], "Production de viande")
        self.assertEqual(meat_results[0]["count"], 1)
        baselines = meat_results[0]["livelihood_zone_baselines"]
        self.assertEqual(len(baselines), 1)
        self.assertEqual(baselines[0]["id"], self.baseline2.id)

        # Test that searching "lait" with language=fr matches MilkProduction via French translation
        response = self.client.get(self.url, {"search": "lait", "language": "fr"})
        self.assertEqual(response.status_code, 200)
        data = response.data
        strategy_type_results = data["livelihood_strategy_types"]
        milk_results = [r for r in strategy_type_results if r["value"] == "MilkProduction"]
        self.assertEqual(len(milk_results), 1)
        self.assertEqual(milk_results[0]["value_label"], "Production laitière")
        self.assertEqual(milk_results[0]["count"], 1)

        # test taht strategy_type filter to baseline list endpoint
        baseline_url = reverse("livelihoodzonebaseline-list")
        response = self.client.get(baseline_url, {"strategy_type": "MilkProduction"})
        self.assertEqual(response.status_code, 200)
        baseline_data = json.loads(response.content)
        self.assertEqual(len(baseline_data), 1)
        self.assertEqual(baseline_data[0]["name"], self.baseline1.name)

    def test_search_with_multiple_words_zone(self):
        # "mali ml01" must find the zone because the zone search includes country name.
        mali = CountryFactory(iso3166a2="ML", iso_en_name="Mali")
        zone1 = LivelihoodZoneFactory(code="ML01", name_en="Pastoral Zone", country=mali)
        baseline1 = LivelihoodZoneBaselineFactory(livelihood_zone=zone1)

        zone2 = LivelihoodZoneFactory(code="ML02", name_en="Agropastoral Zone", country=mali)
        LivelihoodZoneBaselineFactory(livelihood_zone=zone2)

        # Both words together must find zone1 via country name + zone code
        response = self.client.get(self.url, {"search": "Mali ML01"})
        self.assertEqual(response.status_code, 200)
        zones = response.json()["zones"]
        self.assertEqual(len(zones), 1)
        self.assertEqual(len(zones[0]["livelihood_zone_baselines"]), 1)
        self.assertEqual(zones[0]["livelihood_zone_baselines"][0]["id"], baseline1.id)

        # All three words together must still find zone1 (code + country + zone name word)
        response = self.client.get(self.url, {"search": "Mali ML01 Pastoral"})
        self.assertEqual(response.status_code, 200)
        zones = response.json()["zones"]
        self.assertEqual(len(zones), 1)
        self.assertEqual(zones[0]["livelihood_zone_baselines"][0]["id"], baseline1.id)

        # Second word matches no zone code or country — must return nothing
        response = self.client.get(self.url, {"search": "Mali XY99"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()["zones"]), 0)

    def test_search_with_multiple_words_product(self):
        # multi-word product search should AND all terms, narrowing results compared to single-word
        zone = LivelihoodZoneFactory(code="TZ01", name_en="Test Zone")
        baseline = LivelihoodZoneBaselineFactory(livelihood_zone=zone)

        broad_product = ClassifiedProductFactory(description_en="Goat Live Animal", common_name_en="Goat")
        specific_product = ClassifiedProductFactory(description_en="Goat Milk Fresh", common_name_en="Goat Milk")
        LivelihoodStrategyFactory(
            product=broad_product,
            livelihood_zone_baseline=baseline,
            strategy_type=LivelihoodStrategyType.LIVESTOCK_SALE,
        )
        LivelihoodStrategyFactory(
            product=specific_product,
            livelihood_zone_baseline=baseline,
            strategy_type=LivelihoodStrategyType.MILK_PRODUCTION,
        )

        # "Goat" alone returns both products
        response = self.client.get(self.url, {"search": "Goat"})
        self.assertEqual(response.status_code, 200)
        product_cpcs = {item["value"] for item in response.data.get("products", [])}
        self.assertIn(broad_product.cpc, product_cpcs)
        self.assertIn(specific_product.cpc, product_cpcs)

        # "Goat Milk" narrows to only the milk product (AND: must contain both "Goat" and "Milk")
        response = self.client.get(self.url, {"search": "Goat Milk"})
        self.assertEqual(response.status_code, 200)
        product_cpcs = {item["value"] for item in response.data.get("products", [])}
        self.assertIn(specific_product.cpc, product_cpcs)
        self.assertNotIn(broad_product.cpc, product_cpcs)

        # "Goat Cheese" matches no product (no product has "Cheese" in any field)
        response = self.client.get(self.url, {"search": "Goat Cheese"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data.get("products", [])), 0)

    def test_search_with_code_prefix(self):
        mali = CountryFactory(iso3166a2="ML", iso_en_name="Mali")
        codes = ["ML01", "ML03", "ML03-ABC", "ML05", "ML05-BAN", "ML05-BAL"]
        baselines = {}
        for i, code in enumerate(codes):
            # Use neutral names/descriptions so matches can only come from the code
            neutral_text = {field: f"Zone {i}" for field in translation_fields("name")}
            neutral_text |= {field: f"Zone {i}" for field in translation_fields("description")}
            zone = LivelihoodZoneFactory(code=code, alternate_code=f"ALT{i}", country=mali, **neutral_text)
            baselines[code] = LivelihoodZoneBaselineFactory(livelihood_zone=zone).id

        expected_codes = {
            "ML": codes,
            "ml05": ["ML05", "ML05-BAN", "ML05-BAL"],
            "ML05-B": ["ML05-BAN", "ML05-BAL"],
            "ML05-BA": ["ML05-BAN", "ML05-BAL"],
            "ML03": ["ML03", "ML03-ABC"],
        }
        for search_term, expected in expected_codes.items():
            with self.subTest(search_term=search_term):
                response = self.client.get(self.url, {"search": search_term})
                self.assertEqual(response.status_code, 200)
                baseline_ids = {b["id"] for zone in response.data["zones"] for b in zone["livelihood_zone_baselines"]}
                self.assertEqual(baseline_ids, {baselines[code] for code in expected})

        # Factory text fields embed the CPC, so neutralize them to only match on the cpc itself
        product = ClassifiedProductFactory(
            cpc="P0222",
            scientific_name="Neutral",
            aliases=[],
            **{field: "Neutral" for field in translation_fields("description")},
            **{field: "Neutral" for field in translation_fields("common_name")},
        )
        LivelihoodStrategyFactory(
            product=product,
            livelihood_zone_baseline=self.baseline1,
            strategy_type=LivelihoodStrategyType.FOOD_PURCHASE,
        )
        response = self.client.get(self.url, {"search": "p022"})
        self.assertEqual(response.status_code, 200)
        self.assertIn(product.cpc, {item["value"] for item in response.data["products"]})

    def test_search_with_whitespace_only_term(self):
        response = self.client.get(self.url, {"search": "   "})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data.get("products"), [])
        self.assertEqual(response.data.get("zone_types"), [])
        self.assertEqual(response.data.get("zones"), [])
        self.assertEqual(response.data.get("items"), [])
        self.assertEqual(response.data.get("countries"), [])
        self.assertEqual(response.data.get("livelihood_strategy_types"), [])


class LivelihoodProductCategoryViewSetTestCase(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.num_records = 5
        cls.data = [LivelihoodProductCategoryFactory() for _ in range(cls.num_records)]
        cls.user = User.objects.create_superuser("test", "test@test.com", "password")

    def setUp(self):
        self.url = reverse("livelihoodproductcategory-list")
        self.url_get = lambda n: reverse("livelihoodproductcategory-detail", args=(self.data[n].pk,))

    def test_get_record(self):
        response = self.client.get(self.url_get(0))
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.json(), dict)
        expected_fields = (
            "id",
            "source_organization",
            "source_organization_name",
            "baseline_livelihood_activity",
            "livelihood_zone_baseline_label",
            "livelihood_zone",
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
        )
        self.assertCountEqual(
            response.json().keys(),
            expected_fields,
            "LivelihoodProductCategory: "
            f"Fields expected: {expected_fields}. "
            f"Fields found: {response.json().keys()}.",
        )

    def test_patch_requires_authentication(self):
        logging.disable(logging.CRITICAL)
        response = self.client.patch(self.url_get(0), {"created": self.data[1].created})
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 403)

    def test_delete_requires_authentication(self):
        logging.disable(logging.CRITICAL)
        response = self.client.delete(self.url_get(0))
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 403)

    def test_patch(self):
        self.client.force_login(self.user)
        new_value = self.client.get(self.url_get(1)).json()["basket"]
        logging.disable(logging.CRITICAL)
        response = self.client.patch(self.url_get(0), {"basket": new_value})
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 200)
        response = self.client.get(self.url_get(0))
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.json(), dict)
        self.assertIn("basket", response.json())
        self.assertEqual(response.json()["basket"], new_value)

    def test_patch_returns_recalculated_amounts(self):
        self.client.force_login(self.user)
        original = self.client.get(self.url_get(0)).json()
        new_percentage_allocation_to_basket = original["percentage_allocation_to_basket"] / 2
        response = self.client.patch(
            self.url_get(0), {"percentage_allocation_to_basket": new_percentage_allocation_to_basket}
        )
        self.assertEqual(response.status_code, 200)
        self.assertAlmostEqual(
            response.json()["allocated_percentage_kcals"],
            original["activity_percentage_kcals"] * new_percentage_allocation_to_basket,
        )
        self.assertAlmostEqual(
            response.json()["allocated_expenditure"],
            original["activity_expenditure"] * new_percentage_allocation_to_basket,
        )
        # The response matches the next GET
        self.assertEqual(response.json(), self.client.get(self.url_get(0)).json())

    def test_create_returns_calculated_amounts(self):
        self.client.force_login(self.user)
        activity = FoodPurchaseFactory(scenario=LivelihoodActivityScenario.BASELINE, wealth_group__community=None)
        response = self.client.post(
            self.url,
            {
                "baseline_livelihood_activity": activity.pk,
                "basket": LivelihoodProductCategory.ProductBasket.SURVIVAL_OTHER_FOOD,
                "percentage_allocation_to_basket": 0.5,
            },
        )
        self.assertEqual(response.status_code, 201, response.json())
        self.assertAlmostEqual(response.json()["activity_percentage_kcals"], activity.percentage_kcals)
        self.assertAlmostEqual(response.json()["allocated_percentage_kcals"], activity.percentage_kcals * 0.5)
        self.assertIsNotNone(response.json()["basket_percentage_kcals"])
        self.assertEqual(
            response.json(),
            self.client.get(reverse("livelihoodproductcategory-detail", args=(response.json()["id"],))).json(),
        )

    def test_list_returns_all_records(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), self.num_records)

    def test_list_returns_filtered_data(self):
        response = self.client.get(
            self.url,
            {
                "baseline_livelihood_activity": self.data[0].baseline_livelihood_activity.pk,
                "basket": self.data[0].basket,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 1)

    def test_json(self):
        response = self.client.get(self.url, {"format": "json"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), self.num_records)

    def test_csv(self):
        response = self.client.get(self.url, {"format": "csv"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"][:8], "text/csv")
        try:
            content = "".join([s.decode("utf-8") for s in response.streaming_content])
        except AttributeError:
            content = response.content.decode("utf-8")
        df = pd.read_csv(StringIO(content)).fillna("")
        self.assertEqual(len(df), self.num_records)

    def test_html(self):
        response = self.client.get(self.url, {"format": "html"})
        self.assertEqual(response.status_code, 200)
        try:
            content = "".join([s.decode("utf-8") for s in response.streaming_content])
        except AttributeError:
            content = response.content
        df = pd.read_html(content)[0].fillna("")
        self.assertEqual(len(df), self.num_records + 1)


class ThresholdComponentViewSetTestCase(APITestCase):
    """
    Tests for the ThresholdComponentViewSet, which returns the components of the Thresholds for each Wealth Group.
    """

    @classmethod
    def setUpTestData(cls):
        """
        Create a Baseline with Poor and Middle Wealth Groups and a Livelihood Product Category for each Basket.

        All the Livelihood Product Categories are for the Poor Wealth Group, so the Middle Wealth Group inherits them.
        """
        cls.baseline = LivelihoodZoneBaselineFactory()
        cls.poor_wealth_group = BaselineWealthGroupFactory(
            livelihood_zone_baseline=cls.baseline,
            wealth_group_category__code="P",
            average_household_size=5,
        )
        cls.middle_wealth_group = BaselineWealthGroupFactory(
            livelihood_zone_baseline=cls.baseline,
            wealth_group_category__code="M",
            average_household_size=8,
        )
        for basket, activity_factory, extra in [
            (1, FoodPurchaseFactory, {"product__kcals_per_unit": 3500}),
            (2, FoodPurchaseFactory, {}),
            (3, OtherPurchaseFactory, {}),
            (4, OtherPurchaseFactory, {}),
        ]:
            LivelihoodProductCategoryFactory(
                baseline_livelihood_activity=activity_factory(
                    livelihood_zone_baseline=cls.baseline,
                    wealth_group=cls.poor_wealth_group,
                    scenario=LivelihoodActivityScenario.BASELINE,
                    extra=extra,
                ),
                basket=basket,
                percentage_allocation_to_basket=0.5 if basket > 1 else 1,
            )
        # Another Baseline that should not be returned
        LivelihoodProductCategoryFactory()
        # Save the Baseline to force the calculation of annual_kcals_cost.
        cls.baseline.save()

    def setUp(self):
        self.url = reverse("thresholdcomponent-list")

    def test_fields(self):
        response = self.client.get(self.url, {"livelihood_zone_baseline": self.baseline.pk})
        self.assertEqual(response.status_code, 200)
        expected_fields = (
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
        )
        self.assertCountEqual(response.json()[0].keys(), expected_fields)

    def test_list(self):
        response = self.client.get(self.url, {"livelihood_zone_baseline": self.baseline.pk})
        self.assertEqual(response.status_code, 200)
        df = pd.DataFrame(response.json())
        # Each of the 4 Livelihood Product Categories contributes to the Thresholds for both Wealth Groups
        self.assertEqual(len(df), 8)
        self.assertEqual(df["livelihood_product_category"].nunique(), 4)
        self.assertEqual(
            df.groupby("wealth_group_category_name")["is_inherited"].all().to_dict(),
            {
                self.poor_wealth_group.wealth_group_category.name: False,
                self.middle_wealth_group.wealth_group_category.name: True,
            },
        )
        self.assertEqual(set(df["source_wealth_group"]), {self.poor_wealth_group.pk})
        totals = df.groupby("wealth_group")["basket_percentage_kcals"].sum()
        for wealth_group in [self.poor_wealth_group, self.middle_wealth_group]:
            with self.subTest(wealth_group=wealth_group.wealth_group_category_id):
                self.assertAlmostEqual(
                    totals[wealth_group.pk],
                    wealth_group._get_livelihoods_protection_threshold_as_percentage_kcals(),
                )

    def test_wealth_group_category(self):
        response = self.client.get(
            self.url, {"livelihood_zone_baseline": self.baseline.pk, "wealth_group_category": "M"}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 4)
        for record in response.json():
            self.assertEqual(record["wealth_group"], self.middle_wealth_group.pk)
            self.assertEqual(record["wealth_group_category"], "M")
            self.assertEqual(record["wealth_group_category_name"], self.middle_wealth_group.wealth_group_category.name)
            self.assertEqual(
                record["wealth_group_category_short_name"], self.middle_wealth_group.wealth_group_category.short_name
            )
            self.assertEqual(record["source_wealth_group"], self.poor_wealth_group.pk)
            self.assertEqual(record["source_wealth_group_category"], "P")
            self.assertEqual(
                record["source_wealth_group_category_name"], self.poor_wealth_group.wealth_group_category.name
            )
            self.assertEqual(
                record["source_wealth_group_category_short_name"],
                self.poor_wealth_group.wealth_group_category.short_name,
            )
            self.assertTrue(record["is_inherited"])

    def test_wealth_group(self):
        response = self.client.get(self.url, {"wealth_group": self.poor_wealth_group.pk})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 4)
        for record in response.json():
            self.assertEqual(record["wealth_group"], self.poor_wealth_group.pk)
            self.assertFalse(record["is_inherited"])

    def test_is_inherited(self):
        response = self.client.get(self.url, {"livelihood_zone_baseline": self.baseline.pk, "is_inherited": "true"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual({record["wealth_group"] for record in response.json()}, {self.middle_wealth_group.pk})

    def test_basket(self):
        response = self.client.get(self.url, {"livelihood_zone_baseline": self.baseline.pk, "basket": 4})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 2)
        self.assertEqual({record["basket"] for record in response.json()}, {4})

    def test_survival_baskets(self):
        response = self.client.get(self.url, {"livelihood_zone_baseline": self.baseline.pk, "basket": [1, 2, 3]})
        self.assertEqual(response.status_code, 200)
        df = pd.DataFrame(response.json())
        self.assertEqual(len(df), 6)
        totals = df.groupby("wealth_group")["basket_percentage_kcals"].sum()
        for wealth_group in [self.poor_wealth_group, self.middle_wealth_group]:
            with self.subTest(wealth_group=wealth_group.wealth_group_category_id):
                self.assertAlmostEqual(
                    totals[wealth_group.pk],
                    wealth_group._get_survival_threshold_as_percentage_kcals(),
                )

    def test_retrieve_not_available(self):
        with self.assertRaises(NoReverseMatch):
            reverse("thresholdcomponent-detail", args=[1])

    def test_csv(self):
        response = self.client.get(self.url, {"livelihood_zone_baseline": self.baseline.pk, "format": "csv"})
        self.assertEqual(response.status_code, 200)
        try:
            content = "".join([s.decode("utf-8") for s in response.streaming_content])
        except AttributeError:
            content = response.content.decode("utf-8")
        df = pd.read_csv(StringIO(content))
        self.assertEqual(len(df), 8)


class CommunityViewSetTestCase(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.num_records = 5
        cls.data = [CommunityFactory() for _ in range(cls.num_records)]
        cls.user = User.objects.create_superuser("test", "test@test.com", "password")

    def setUp(self):
        self.url = reverse("community-list")
        self.url_get = lambda n: reverse("community-detail", args=(self.data[n].pk,))

    def test_get_record(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url_get(0))
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.json(), dict)
        expected_fields = (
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
        )
        self.assertCountEqual(
            response.json().keys(),
            expected_fields,
            f"Community: Fields expected: {expected_fields}. Fields found: {response.json().keys()}.",
        )

    def test_patch_requires_authentication(self):
        logging.disable(logging.CRITICAL)
        response = self.client.patch(self.url_get(0), {"created": self.data[1].created})
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 403)

    def test_delete_requires_authentication(self):
        logging.disable(logging.CRITICAL)
        response = self.client.delete(self.url_get(0))
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 403)

    def test_patch(self):
        self.client.force_login(self.user)
        new_value = self.client.get(self.url_get(1)).json()["code"]
        logging.disable(logging.CRITICAL)
        response = self.client.patch(self.url_get(0), {"code": new_value})
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 200)
        response = self.client.get(self.url_get(0))
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.json(), dict)
        self.assertIn("code", response.json())
        self.assertEqual(response.json()["code"], new_value)

    def test_list_returns_all_records(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), self.num_records)

    def test_list_returns_filtered_data(self):
        self.client.force_login(self.user)
        response = self.client.get(
            self.url,
            {
                "name": self.data[0].name,
                "full_name": self.data[0].full_name,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 1)

    def test_search(self):
        self.client.force_login(self.user)
        response = self.client.get(
            self.url,
            {
                "search": self.data[0].code,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertGreater(len(response.json()), 0)
        self.assertLess(len(response.json()), self.num_records)
        response = self.client.get(
            self.url,
            {
                "search": self.data[0].code + "xyz",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 0)

    def test_json(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"format": "json"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), self.num_records)

    def test_csv(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"format": "csv"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"][:8], "text/csv")
        try:
            content = "".join([s.decode("utf-8") for s in response.streaming_content])
        except AttributeError:
            content = response.content.decode("utf-8")
        df = pd.read_csv(StringIO(content)).fillna("")
        self.assertEqual(len(df), self.num_records)

    def test_html(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"format": "html"})
        self.assertEqual(response.status_code, 200)
        try:
            content = "".join([s.decode("utf-8") for s in response.streaming_content])
        except AttributeError:
            content = response.content
        df = pd.read_html(content)[0].fillna("")
        self.assertEqual(len(df), self.num_records + 1)


class WealthGroupViewSetTestCase(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.num_records = 5
        cls.data = [WealthGroupFactory() for _ in range(cls.num_records)]
        cls.user = User.objects.create_superuser("test", "test@test.com", "password")

    def setUp(self):
        self.url = reverse("wealthgroup-list")
        self.url_get = lambda n: reverse("wealthgroup-detail", args=(self.data[n].pk,))

    def test_get_requires_authentication(self):
        logging.disable(logging.CRITICAL)
        response = self.client.get(self.url_get(0))
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 403)

    def test_list_requires_authentication(self):
        logging.disable(logging.CRITICAL)
        response = self.client.get(self.url)
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 403)

    def test_get_record(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url_get(0))
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.json(), dict)
        expected_fields = (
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
        )
        self.assertCountEqual(
            response.json().keys(),
            expected_fields,
            f"WealthGroup: Fields expected: {expected_fields}. Fields found: {response.json().keys()}.",
        )

    def test_patch_requires_authentication(self):
        logging.disable(logging.CRITICAL)
        response = self.client.patch(self.url_get(0), {"created": self.data[1].created})
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 403)

    def test_delete_requires_authentication(self):
        logging.disable(logging.CRITICAL)
        response = self.client.delete(self.url_get(0))
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 403)

    def test_patch(self):
        self.client.force_login(self.user)
        new_value = self.client.get(self.url_get(1)).json()["percentage_of_households"]
        logging.disable(logging.CRITICAL)
        response = self.client.patch(self.url_get(0), {"percentage_of_households": new_value})
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 200)
        response = self.client.get(self.url_get(0))
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.json(), dict)
        self.assertIn("percentage_of_households", response.json())
        self.assertEqual(response.json()["percentage_of_households"], new_value)

    def test_list_returns_all_records(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), self.num_records)

    def test_list_returns_filtered_data(self):
        self.client.force_login(self.user)
        response = self.client.get(
            self.url,
            {
                "livelihood_zone_baseline": self.data[0].livelihood_zone_baseline.pk,
                "community": self.data[0].community.pk,
                "wealth_group_category": self.data[0].wealth_group_category.pk,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 1)

    def test_json(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"format": "json"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), self.num_records)

    def test_csv(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"format": "csv"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"][:8], "text/csv")
        try:
            content = "".join([s.decode("utf-8") for s in response.streaming_content])
        except AttributeError:
            content = response.content.decode("utf-8")
        df = pd.read_csv(StringIO(content)).fillna("")
        self.assertEqual(len(df), self.num_records)

    def test_html(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"format": "html"})
        self.assertEqual(response.status_code, 200)
        try:
            content = "".join([s.decode("utf-8") for s in response.streaming_content])
        except AttributeError:
            content = response.content
        df = pd.read_html(content)[0].fillna("")
        self.assertEqual(len(df), self.num_records + 1)


class BaselineWealthGroupViewSetTestCase(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.num_records = 5
        cls.data = [BaselineWealthGroupFactory() for _ in range(cls.num_records)]
        cls.user = User.objects.create_superuser("test", "test@test.com", "password")

    def setUp(self):
        self.url = reverse("baselinewealthgroup-list")
        self.url_get = lambda n: reverse("baselinewealthgroup-detail", args=(self.data[n].pk,))

    def test_get_record(self):
        response = self.client.get(self.url_get(0))
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.json(), dict)
        expected_fields = (
            "id",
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
            "percentage_of_households",
            "average_household_size",
            "household_annual_kcals_cost",
            "survival_threshold_as_percentage_kcals",
            "survival_threshold_as_cash",
            "livelihoods_protection_threshold_as_percentage_kcals",
            "livelihoods_protection_threshold_as_cash",
            "population_source",
            "percentage_of_population",
            "population_estimate",
        )
        self.assertCountEqual(
            response.json().keys(),
            expected_fields,
            f"BaselineWealthGroup: Fields expected: {expected_fields}. Fields found: {response.json().keys()}.",
        )

    def test_wealth_group_population_estimate(self):
        response = self.client.get(self.url_get(0))
        self.assertEqual(response.status_code, 200)
        record = self.data[0]
        data = response.json()
        self.assertEqual(data["population_source"], record.livelihood_zone_baseline.population_source)
        self.assertAlmostEqual(data["percentage_of_population"], record.percentage_of_households)
        # Postgres ROUND(numeric) rounds halves away from zero but Python's round() rounds halves to even,
        # so compare to the unrounded value rather than reimplementing the database rounding.
        expected_population_estimate = float(
            record.percentage_of_households * record.livelihood_zone_baseline.population_estimate
        )
        self.assertAlmostEqual(data["population_estimate"], expected_population_estimate, delta=0.5)

    def test_wealth_group_population_estimate_matches_lias_example(self):

        population_estimate = 1000000
        livelihood_zone_baseline = LivelihoodZoneBaselineFactory(population_estimate=population_estimate)
        wealth_group_inputs = {
            "VP": {
                "wealth_group_category__code": "VP",
                "wealth_group_category__name_en": "Very poor",
                "percentage_of_households": 0.37,
                "average_household_size": 8,
            },
            "P": {
                "wealth_group_category__code": "P",
                "wealth_group_category__name_en": "Poor",
                "percentage_of_households": 0.28,
                "average_household_size": 10,
            },
            "M": {
                "wealth_group_category__code": "M",
                "wealth_group_category__name_en": "Middle",
                "percentage_of_households": 0.20,
                "average_household_size": 20,
            },
            "BO": {
                "wealth_group_category__code": "BO",
                "wealth_group_category__name_en": "Better off",
                "percentage_of_households": 0.15,
                "average_household_size": 30,
            },
        }
        wealth_groups = {
            code: BaselineWealthGroupFactory(
                livelihood_zone_baseline=livelihood_zone_baseline,
                **inputs,
            )
            for code, inputs in wealth_group_inputs.items()
        }
        baseline_average_household_size = sum(
            inputs["percentage_of_households"] * inputs["average_household_size"]
            for inputs in wealth_group_inputs.values()
        ) / sum(inputs["percentage_of_households"] for inputs in wealth_group_inputs.values())

        for code, inputs in wealth_group_inputs.items():
            expected_percentage_of_population = (
                inputs["percentage_of_households"] * inputs["average_household_size"] / baseline_average_household_size
            )
            expected_population_estimate = round(population_estimate * expected_percentage_of_population)

            response = self.client.get(reverse("baselinewealthgroup-detail", args=(wealth_groups[code].pk,)))
            data = response.json()
            self.assertAlmostEqual(
                data["percentage_of_population"],
                expected_percentage_of_population,
                msg=(
                    f"Wealth Group {code}: expected percentage_of_population "
                    f"{expected_percentage_of_population}, got {data['percentage_of_population']}"
                ),
            )
            self.assertEqual(
                data["population_estimate"],
                expected_population_estimate,
                f"Wealth Group {code}: expected population_estimate {expected_population_estimate}, "
                f"got {data['population_estimate']}",
            )

        # The percentages across all Wealth Groups for a Livelihood Zone Baseline must sum to 100% of the population.
        total_percentage_of_population = sum(
            self.client.get(reverse("baselinewealthgroup-detail", args=(wealth_group.pk,))).json()[
                "percentage_of_population"
            ]
            for wealth_group in wealth_groups.values()
        )
        self.assertAlmostEqual(total_percentage_of_population, 1.0)

        annotated_wealth_groups = WealthGroup.objects.with_percentage_of_population().filter(
            livelihood_zone_baseline=livelihood_zone_baseline,
            community__isnull=True,
        )
        for code, expected_percentage_of_population in (
            (
                code,
                inputs["percentage_of_households"]
                * inputs["average_household_size"]
                / baseline_average_household_size,
            )
            for code, inputs in wealth_group_inputs.items()
        ):
            self.assertAlmostEqual(
                annotated_wealth_groups.get(pk=wealth_groups[code].pk).percentage_of_population,
                expected_percentage_of_population,
            )

        annotated_baseline = LivelihoodZoneBaseline.objects.with_baseline_average_household_size().get(
            pk=livelihood_zone_baseline.pk
        )
        self.assertAlmostEqual(
            annotated_baseline.baseline_average_household_size,
            baseline_average_household_size,
        )

    def test_patch_requires_authentication(self):
        logging.disable(logging.CRITICAL)
        response = self.client.patch(self.url_get(0), {"created": self.data[1].created})
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 403)

    def test_delete_requires_authentication(self):
        logging.disable(logging.CRITICAL)
        response = self.client.delete(self.url_get(0))
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 403)

    def test_patch(self):
        self.client.force_login(self.user)
        new_value = self.client.get(self.url_get(1)).json()["percentage_of_households"]
        logging.disable(logging.CRITICAL)
        response = self.client.patch(self.url_get(0), {"percentage_of_households": new_value})
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 200)
        response = self.client.get(self.url_get(0))
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.json(), dict)
        self.assertIn("percentage_of_households", response.json())
        self.assertEqual(response.json()["percentage_of_households"], new_value)

    def test_list_returns_all_records(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), self.num_records)

    def test_list_returns_filtered_data(self):
        response = self.client.get(
            self.url,
            {
                "livelihood_zone_baseline": self.data[0].livelihood_zone_baseline.pk,
                "wealth_group_category": self.data[0].wealth_group_category.pk,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 1)

    def test_json(self):
        response = self.client.get(self.url, {"format": "json"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), self.num_records)

    def test_csv(self):
        response = self.client.get(self.url, {"format": "csv"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"][:8], "text/csv")
        try:
            content = "".join([s.decode("utf-8") for s in response.streaming_content])
        except AttributeError:
            content = response.content.decode("utf-8")
        df = pd.read_csv(StringIO(content)).fillna("")
        self.assertEqual(len(df), self.num_records)

    def test_html(self):
        response = self.client.get(self.url, {"format": "html"})
        self.assertEqual(response.status_code, 200)
        try:
            content = "".join([s.decode("utf-8") for s in response.streaming_content])
        except AttributeError:
            content = response.content
        df = pd.read_html(content)[0].fillna("")
        self.assertEqual(len(df), self.num_records + 1)

    def test_filter_by_country(self):
        country = CountryFactory(
            iso3166a2="AA",
            iso3166a3="AAA",
            iso3166n3=911,
            iso_en_ro_name="A Country",
            iso_en_name="AA Country",
            name="AA Country",
        )
        BaselineWealthGroupFactory(livelihood_zone_baseline__livelihood_zone__country=country)
        response = self.client.get(self.url, {"country": country.iso3166a2})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(json.loads(response.content)), 1)
        response = self.client.get(self.url, {"country": country.iso_en_ro_name})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(json.loads(response.content.decode("utf-8"))), 1)


class CommunityWealthGroupViewSetTestCase(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.num_records = 5
        cls.data = [CommunityWealthGroupFactory() for _ in range(cls.num_records)]
        cls.user = User.objects.create_superuser("test", "test@test.com", "password")

    def setUp(self):
        self.url = reverse("communitywealthgroup-list")
        self.url_get = lambda n: reverse("communitywealthgroup-detail", args=(self.data[n].pk,))

    def test_get_record(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url_get(0))
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.json(), dict)
        expected_fields = (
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
        )
        self.assertCountEqual(
            response.json().keys(),
            expected_fields,
            "CommunityWealthGroup: "
            f"Fields expected: {expected_fields}. "
            f"Fields found: {response.json().keys()}.",
        )

    def test_patch_requires_authentication(self):
        logging.disable(logging.CRITICAL)
        response = self.client.patch(self.url_get(0), {"created": self.data[1].created})
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 403)

    def test_delete_requires_authentication(self):
        logging.disable(logging.CRITICAL)
        response = self.client.delete(self.url_get(0))
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 403)

    def test_patch(self):
        self.client.force_login(self.user)
        new_value = self.client.get(self.url_get(1)).json()["percentage_of_households"]
        logging.disable(logging.CRITICAL)
        response = self.client.patch(self.url_get(0), {"percentage_of_households": new_value})
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 200)
        response = self.client.get(self.url_get(0))
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.json(), dict)
        self.assertIn("percentage_of_households", response.json())
        self.assertEqual(response.json()["percentage_of_households"], new_value)

    def test_list_returns_all_records(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), self.num_records)

    def test_list_returns_filtered_data(self):
        self.client.force_login(self.user)
        response = self.client.get(
            self.url,
            {
                "livelihood_zone_baseline": self.data[0].livelihood_zone_baseline.pk,
                "wealth_group_category": self.data[0].wealth_group_category.pk,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 1)

    def test_json(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"format": "json"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), self.num_records)

    def test_csv(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"format": "csv"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"][:8], "text/csv")
        try:
            content = "".join([s.decode("utf-8") for s in response.streaming_content])
        except AttributeError:
            content = response.content.decode("utf-8")
        df = pd.read_csv(StringIO(content)).fillna("")
        self.assertEqual(len(df), self.num_records)

    def test_html(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"format": "html"})
        self.assertEqual(response.status_code, 200)
        try:
            content = "".join([s.decode("utf-8") for s in response.streaming_content])
        except AttributeError:
            content = response.content
        df = pd.read_html(content)[0].fillna("")
        self.assertEqual(len(df), self.num_records + 1)

    def test_filter_by_country(self):
        self.client.force_login(self.user)
        country = CountryFactory(
            iso3166a2="AA",
            iso3166a3="AAA",
            iso3166n3=911,
            iso_en_ro_name="A Country",
            iso_en_name="AA Country",
            name="AA Country",
        )
        CommunityWealthGroupFactory(community__livelihood_zone_baseline__livelihood_zone__country=country)
        response = self.client.get(self.url, {"country": country.iso3166a2})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(json.loads(response.content)), 1)
        response = self.client.get(self.url, {"country": country.iso_en_ro_name})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(json.loads(response.content.decode("utf-8"))), 1)


class WealthGroupCharacteristicValueViewSetTestCase(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.num_records = 5
        cls.data = [WealthGroupCharacteristicValueFactory() for _ in range(cls.num_records)]
        cls.user = User.objects.create_superuser("test", "test@test.com", "password")

    def setUp(self):
        self.url = reverse("wealthgroupcharacteristicvalue-list")
        self.url_get = lambda n: reverse("wealthgroupcharacteristicvalue-detail", args=(self.data[n].pk,))

    def test_get_record(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url_get(0))
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.json(), dict)
        expected_fields = (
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
        )
        self.assertCountEqual(
            response.json().keys(),
            expected_fields,
            "WealthGroupCharacteristicValue: "
            f"Fields expected: {expected_fields}. "
            f"Fields found: {response.json().keys()}.",
        )

    def test_patch_requires_authentication(self):
        logging.disable(logging.CRITICAL)
        response = self.client.patch(self.url_get(0), {"created": self.data[1].created})
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 403)

    def test_delete_requires_authentication(self):
        logging.disable(logging.CRITICAL)
        response = self.client.delete(self.url_get(0))
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 403)

    def test_patch_validation(self):
        self.client.force_login(self.user)
        new_value = self.client.get(self.url_get(0)).json()["max_value"] + 0.1
        logging.disable(logging.CRITICAL)
        response = self.client.patch(self.url_get(0), {"value": new_value})
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 400)

    def test_patch(self):
        self.client.force_login(self.user)
        new_value = self.client.get(self.url_get(0)).json()["min_value"] + 0.1
        logging.disable(logging.CRITICAL)
        response = self.client.patch(self.url_get(0), {"value": new_value})
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 200)
        response = self.client.get(self.url_get(0))
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.json(), dict)
        self.assertIn("value", response.json())
        self.assertEqual(response.json()["value"], new_value)

    def test_list_returns_all_records(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), self.num_records)

    def test_list_returns_filtered_data(self):
        self.client.force_login(self.user)
        response = self.client.get(
            self.url,
            {
                "wealth_group": self.data[0].wealth_group.pk,
                "wealth_characteristic": self.data[0].wealth_characteristic.pk,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 1)

    def test_json(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"format": "json"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), self.num_records)

    def test_csv(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"format": "csv"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"][:8], "text/csv")
        try:
            content = "".join([s.decode("utf-8") for s in response.streaming_content])
        except AttributeError:
            content = response.content.decode("utf-8")
        df = pd.read_csv(StringIO(content)).fillna("")
        self.assertEqual(len(df), self.num_records)

    def test_html(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"format": "html"})
        self.assertEqual(response.status_code, 200)
        try:
            content = "".join([s.decode("utf-8") for s in response.streaming_content])
        except AttributeError:
            content = response.content
        df = pd.read_html(content)[0].fillna("")
        self.assertEqual(len(df), self.num_records + 1)

    def test_filter_by_country(self):
        self.client.force_login(self.user)
        country = CountryFactory(
            iso3166a2="AA",
            iso3166a3="AAA",
            iso3166n3=911,
            iso_en_ro_name="A Country",
            iso_en_name="AA Country",
            name="AA Country",
        )
        WealthGroupCharacteristicValueFactory(wealth_group__livelihood_zone_baseline__livelihood_zone__country=country)
        response = self.client.get(self.url, {"country": country.iso3166a2})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(json.loads(response.content)), 1)
        response = self.client.get(self.url, {"country": country.iso_en_ro_name})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(json.loads(response.content.decode("utf-8"))), 1)

    def test_filter_by_product(self):
        self.client.force_login(self.user)
        parent = ClassifiedProductFactory(cpc="K011")
        product = ClassifiedProductFactory(
            cpc="K0111",
            description_en="my product",
            common_name_en="common",
            kcals_per_unit=550,
            parent=parent,
            aliases=["test alias"],
        )
        ClassifiedProductFactory(cpc="K01111")
        characteristic1 = WealthCharacteristicFactory(
            code="IOO", description_en="item one ownership", has_product=True
        )
        WealthGroupCharacteristicValueFactory(wealth_characteristic=characteristic1, product=product)
        response = self.client.get(self.url, {"product": "K011"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(json.loads(response.content)), 1)
        # filter by cpc
        response = self.client.get(self.url, {"product": "K0111"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(json.loads(response.content)), 1)
        # filter by cpc startswith
        response = self.client.get(self.url, {"product": "K01111"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(json.loads(response.content)), 0)
        # filter by description icontains
        response = self.client.get(self.url, {"product": "my"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(json.loads(response.content.decode("utf-8"))), 1)
        # filter by description
        response = self.client.get(self.url, {"product": "my product"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(json.loads(response.content.decode("utf-8"))), 1)
        # filter by alias
        response = self.client.get(self.url, {"product": "test"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(json.loads(response.content.decode("utf-8"))), 1)


class BaselineWealthGroupCharacteristicValueViewSetTestCase(APITestCase):

    @classmethod
    def setUpTestData(cls):
        cls.baseline = LivelihoodZoneBaselineFactory()

        cls.very_poor_wg = WealthGroupCategoryFactory(code="VP", name_en="Very Poor")
        cls.poor_wg = WealthGroupCategoryFactory(code="P", name_en="Poor")

        cls.baseline_wg_vp = BaselineWealthGroupFactory(
            livelihood_zone_baseline=cls.baseline,
            wealth_group_category=cls.very_poor_wg,
        )
        cls.baseline_wg_p = BaselineWealthGroupFactory(
            livelihood_zone_baseline=cls.baseline,
            wealth_group_category=cls.poor_wg,
        )

        # Create community wealth groups (should be excluded)
        cls.community = CommunityFactory(livelihood_zone_baseline=cls.baseline)
        cls.community_wg = CommunityWealthGroupFactory(
            livelihood_zone_baseline=cls.baseline,
            wealth_group_category=cls.very_poor_wg,
            community=cls.community,
        )
        # Create characteristic group
        cls.population_group = CharacteristicGroupFactory(code="Population", name_en="Population")
        # Create wealth characteristics
        cls.char_with_group = WealthCharacteristicFactory(
            code="household size",
            name_en="Household size",
            characteristic_group=cls.population_group,
        )
        cls.char_without_group = WealthCharacteristicFactory(
            code="other",
            name_en="Other characteristic",
            characteristic_group=None,
        )
        # Create characteristic values for baseline wealth groups (with values)
        cls.value_baseline_vp = WealthGroupCharacteristicValueFactory(
            wealth_group=cls.baseline_wg_vp,
            wealth_characteristic=cls.char_with_group,
            value=5,
            min_value=4,
            max_value=6,
        )
        cls.value_baseline_p = WealthGroupCharacteristicValueFactory(
            wealth_group=cls.baseline_wg_p,
            wealth_characteristic=cls.char_with_group,
            value=6,
            min_value=5,
            max_value=7,
        )

        # Create characteristic value for community wealth group (should be excluded)
        cls.value_community = WealthGroupCharacteristicValueFactory(
            wealth_group=cls.community_wg,
            wealth_characteristic=cls.char_with_group,
            value=3,
        )

    def setUp(self):
        self.url = reverse("baselinewealthgroupcharacteristicvalue-list")

    def test_only_baseline_wealth_groups_included(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        results = response.json()
        baseline_ids = {self.value_baseline_vp.id, self.value_baseline_p.id}
        returned_ids = {r["id"] for r in results}

        # All baseline records should be present
        self.assertTrue(baseline_ids.issubset(returned_ids))
        # Community record should not be present
        self.assertNotIn(self.value_community.id, returned_ids)

    def test_filter_by_livelihood_zone_baseline(self):
        # Create another baseline with its own data
        other_baseline = LivelihoodZoneBaselineFactory()
        other_wg = BaselineWealthGroupFactory(
            livelihood_zone_baseline=other_baseline,
            wealth_group_category=self.very_poor_wg,
        )
        WealthGroupCharacteristicValueFactory(
            wealth_group=other_wg,
            wealth_characteristic=self.char_with_group,
            value=10,
        )
        # Filter by our original baseline
        response = self.client.get(self.url, {"livelihood_zone_baseline": self.baseline.pk})
        self.assertEqual(response.status_code, 200)
        results = response.json()
        # Should only have our 2 original baseline records
        self.assertEqual(len([r for r in results if r["livelihood_zone_baseline"] == self.baseline.pk]), 2)

    def test_filter_has_value_true(self):
        # Create another baseline with its own data
        other_baseline = LivelihoodZoneBaselineFactory()
        other_wg = BaselineWealthGroupFactory(
            livelihood_zone_baseline=other_baseline,
            wealth_group_category=self.very_poor_wg,
        )
        WealthGroupCharacteristicValueFactory(
            wealth_group=other_wg,
            wealth_characteristic=self.char_with_group,
            value=0,
            min_value=None,
            max_value=None,
        )
        response = self.client.get(self.url, {"has_value": "true"})
        self.assertEqual(response.status_code, 200)
        results = response.json()
        # Should include records with values
        returned_ids = {r["id"] for r in results}
        self.assertIn(self.value_baseline_vp.id, returned_ids)
        self.assertIn(self.value_baseline_p.id, returned_ids)
        self.assertNotIn(other_baseline.id, returned_ids)

    def test_response_fields(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        results = response.json()
        if len(results) > 0:
            expected_fields = {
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
            }
            self.assertEqual(set(results[0].keys()), expected_fields)


class LivelihoodStrategyViewSetTestCase(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.num_records = 5
        cls.data = [LivelihoodStrategyFactory() for _ in range(cls.num_records)]
        cls.user = User.objects.create_superuser("test", "test@test.com", "password")

    def setUp(self):
        self.url = reverse("livelihoodstrategy-list")
        self.url_get = lambda n: reverse("livelihoodstrategy-detail", args=(self.data[n].pk,))

    def test_get_record(self):
        response = self.client.get(self.url_get(0))
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.json(), dict)
        expected_fields = (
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
        )
        self.assertCountEqual(
            response.json().keys(),
            expected_fields,
            f"LivelihoodStrategy: Fields expected: {expected_fields}. Fields found: {response.json().keys()}.",
        )

    def test_patch_requires_authentication(self):
        logging.disable(logging.CRITICAL)
        response = self.client.patch(self.url_get(0), {"created": self.data[1].created})
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 403)

    def test_delete_requires_authentication(self):
        logging.disable(logging.CRITICAL)
        response = self.client.delete(self.url_get(0))
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 403)

    def test_patch(self):
        self.client.force_login(self.user)
        new_value = self.client.get(self.url_get(1)).json()["strategy_type"]
        logging.disable(logging.CRITICAL)
        response = self.client.patch(self.url_get(0), {"strategy_type": new_value})
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 200)
        response = self.client.get(self.url_get(0))
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.json(), dict)
        self.assertIn("strategy_type", response.json())
        self.assertEqual(response.json()["strategy_type"], new_value)

    def test_list_returns_all_records(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), self.num_records)

    def test_list_returns_filtered_data(self):
        response = self.client.get(
            self.url,
            {
                "id": self.data[0].id,
                "additional_identifier": self.data[0].additional_identifier,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 1)

    def test_search(self):
        response = self.client.get(
            self.url,
            {
                "search": self.data[0].strategy_type,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertGreater(len(response.json()), 0)
        self.assertLess(len(response.json()), self.num_records)
        response = self.client.get(
            self.url,
            {
                "search": self.data[0].strategy_type + "xyz",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 0)

    def test_json(self):
        response = self.client.get(self.url, {"format": "json"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), self.num_records)

    def test_csv(self):
        response = self.client.get(self.url, {"format": "csv"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"][:8], "text/csv")
        try:
            content = "".join([s.decode("utf-8") for s in response.streaming_content])
        except AttributeError:
            content = response.content.decode("utf-8")
        df = pd.read_csv(StringIO(content)).fillna("")
        self.assertEqual(len(df), self.num_records)

    def test_html(self):
        response = self.client.get(self.url, {"format": "html"})
        self.assertEqual(response.status_code, 200)
        try:
            content = "".join([s.decode("utf-8") for s in response.streaming_content])
        except AttributeError:
            content = response.content
        df = pd.read_html(content)[0].fillna("")
        self.assertEqual(len(df), self.num_records + 1)

    def test_search_by_zone_code_and_year(self):
        baseline = LivelihoodZoneBaselineFactory()
        strategy = LivelihoodStrategyFactory(livelihood_zone_baseline=baseline)
        zone_code = baseline.livelihood_zone.code
        ref_year = baseline.reference_year_end_date.year
        response = self.client.get(self.url, {"search": f"{zone_code} {ref_year}"})
        self.assertEqual(response.status_code, 200)
        ids = [r["id"] for r in response.json()]
        self.assertIn(strategy.pk, ids)

    def test_filter_by_country(self):
        country = CountryFactory(
            iso3166a2="AA",
            iso3166a3="AAA",
            iso3166n3=911,
            iso_en_ro_name="A Country",
            iso_en_name="AA Country",
            name="AA Country",
        )
        LivelihoodStrategyFactory(livelihood_zone_baseline__livelihood_zone__country=country)
        response = self.client.get(self.url, {"country": country.iso3166a2})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(json.loads(response.content)), 1)
        response = self.client.get(self.url, {"country": country.iso_en_ro_name})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(json.loads(response.content.decode("utf-8"))), 1)

    def test_filter_by_product(self):
        parent = ClassifiedProductFactory(cpc="K011")
        product = ClassifiedProductFactory(
            cpc="K0111",
            description_en="my product",
            common_name_en="common",
            kcals_per_unit=550,
            parent=parent,
            aliases=["test alias"],
        )
        ClassifiedProductFactory(cpc="K01111")
        LivelihoodStrategyFactory(product=product)
        response = self.client.get(self.url, {"product": "K011"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(json.loads(response.content)), 1)
        # filter by cpc
        response = self.client.get(self.url, {"product": "K0111"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(json.loads(response.content)), 1)
        # filter by cpc startswith
        response = self.client.get(self.url, {"product": "K01111"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(json.loads(response.content)), 0)
        # filter by description icontains
        response = self.client.get(self.url, {"product": "my"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(json.loads(response.content.decode("utf-8"))), 1)
        # filter by description
        response = self.client.get(self.url, {"product": "my product"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(json.loads(response.content.decode("utf-8"))), 1)
        # filter by alias
        response = self.client.get(self.url, {"product": "test"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(json.loads(response.content.decode("utf-8"))), 1)

    def test_filter_by_cpc(self):
        parent = ClassifiedProductFactory(cpc="K011")
        product = ClassifiedProductFactory(
            cpc="K0111",
            description_en="my product",
            common_name_en="common",
            kcals_per_unit=550,
            parent=parent,
        )
        ClassifiedProductFactory(cpc="K01111")
        LivelihoodStrategyFactory(product=product)
        # test filter by cpc exact match
        response = self.client.get(self.url, {"cpc": "K0111"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(json.loads(response.content)), 1)
        # test filter by cpc startswith
        response = self.client.get(self.url, {"cpc": "K01"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(json.loads(response.content)), 1)
        # test filter by cpc lowercase/case in-sensitive
        response = self.client.get(self.url, {"cpc": "k0111"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(json.loads(response.content.decode("utf-8"))), 1)
        # test filter by product not having a strategy
        response = self.client.get(self.url, {"cpc": "K01111"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(json.loads(response.content.decode("utf-8"))), 0)


class KeyParameterViewSetTestCase(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.num_records = 5
        cls.data = [
            KeyParameterFactory(
                livelihood_strategy=LivelihoodStrategyFactory(additional_identifier=f"alpha-{index}"),
                monitor_quantity=index % 2 == 0,
                monitor_price=index % 2 == 1,
            )
            for index in range(cls.num_records)
        ]
        cls.user = User.objects.create_superuser("test", "test@test.com", "password")

    def setUp(self):
        self.url = reverse("keyparameter-list")
        self.url_get = lambda n: reverse("keyparameter-detail", args=(self.data[n].pk,))

    def test_get_record(self):
        response = self.client.get(self.url_get(0))
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.json(), dict)
        expected_fields = (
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
        )
        self.assertCountEqual(
            response.json().keys(),
            expected_fields,
            f"KeyParameter: Fields expected: {expected_fields}. Fields found: {response.json().keys()}.",
        )

    def test_patch_requires_authentication(self):
        logging.disable(logging.CRITICAL)
        response = self.client.patch(self.url_get(0), {"monitor_quantity": False})
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 403)

    def test_delete_requires_authentication(self):
        logging.disable(logging.CRITICAL)
        response = self.client.delete(self.url_get(0))
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 403)

    def test_patch(self):
        self.client.force_login(self.user)
        response = self.client.patch(self.url_get(0), {"monitor_quantity": False})
        self.assertEqual(response.status_code, 200)
        response = self.client.get(self.url_get(0))
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.json(), dict)
        self.assertIn("monitor_quantity", response.json())
        self.assertFalse(response.json()["monitor_quantity"])

    def test_list_returns_all_records(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), self.num_records)

    def test_list_returns_filtered_data(self):
        response = self.client.get(
            self.url,
            {"monitor_quantity": self.data[0].monitor_quantity},
        )
        self.assertEqual(response.status_code, 200)
        self.assertGreater(len(response.json()), 0)
        self.assertLess(len(response.json()), self.num_records)

    def test_filter_by_livelihood_zone_baseline(self):
        baseline = LivelihoodZoneBaselineFactory()
        other_baseline = LivelihoodZoneBaselineFactory()
        matching_key_parameter = KeyParameterFactory(
            livelihood_strategy=LivelihoodStrategyFactory(livelihood_zone_baseline=baseline)
        )
        KeyParameterFactory(livelihood_strategy=LivelihoodStrategyFactory(livelihood_zone_baseline=other_baseline))

        response = self.client.get(self.url, {"livelihood_zone_baseline": baseline.pk})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 1)
        self.assertEqual(response.json()[0]["id"], matching_key_parameter.id)
        self.assertEqual(response.json()[0]["livelihood_zone_baseline"], baseline.pk)

    def test_filter_by_livelihood_zone(self):
        zone = LivelihoodZoneFactory()
        other_zone = LivelihoodZoneFactory()
        baseline = LivelihoodZoneBaselineFactory(livelihood_zone=zone)
        other_baseline = LivelihoodZoneBaselineFactory(livelihood_zone=other_zone)
        matching_key_parameter = KeyParameterFactory(
            livelihood_strategy=LivelihoodStrategyFactory(livelihood_zone_baseline=baseline)
        )
        KeyParameterFactory(livelihood_strategy=LivelihoodStrategyFactory(livelihood_zone_baseline=other_baseline))

        response = self.client.get(self.url, {"livelihood_zone": zone.pk})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 1)
        self.assertEqual(response.json()[0]["id"], matching_key_parameter.id)
        self.assertEqual(response.json()[0]["livelihood_zone"], zone.pk)

    def test_search(self):
        response = self.client.get(
            self.url,
            {
                "search": self.data[0].livelihood_strategy.additional_identifier,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 1)
        self.assertEqual(response.json()[0]["id"], self.data[0].id)

    def test_post_create(self):
        self.client.force_login(self.user)
        strategy = LivelihoodStrategyFactory(additional_identifier="create-key-parameter")
        payload = {
            "livelihood_strategy": strategy.pk,
            "monitor_quantity": True,
            "monitor_price": False,
        }

        response = self.client.post(self.url, payload)

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["livelihood_strategy"], strategy.pk)
        self.assertTrue(response.json()["monitor_quantity"])
        self.assertFalse(response.json()["monitor_price"])
        self.assertTrue(
            KeyParameter.objects.filter(
                livelihood_strategy=strategy,
                monitor_quantity=True,
                monitor_price=False,
            ).exists()
        )

    def test_browsable_api_uses_input_for_livelihood_strategy(self):
        self.client.force_login(self.user)

        response = self.client.get(self.url, HTTP_ACCEPT="text/html")

        self.assertEqual(response.status_code, 200)
        soup = BeautifulSoup(response.content, "html.parser")
        field = soup.find(attrs={"name": "livelihood_strategy"})
        self.assertIsNotNone(field)
        self.assertEqual(field.name, "input")


class LivelihoodActivityViewSetTestCase(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.num_records = 5
        cls.data = [LivelihoodActivityFactory() for _ in range(cls.num_records)]
        cls.user = User.objects.create_superuser("test", "test@test.com", "password")

    def setUp(self):
        self.url = reverse("livelihoodactivity-list")
        self.url_get = lambda n: reverse("livelihoodactivity-detail", args=(self.data[n].pk,))

    def test_get_record(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url_get(0))
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.json(), dict)
        expected_fields = (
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
            "scenario",
            "scenario_label",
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
            "household_labor_provider",
            "household_labor_provider_label",
            "extra",
        )
        self.assertCountEqual(
            response.json().keys(),
            expected_fields,
            f"LivelihoodActivity: Fields expected: {expected_fields}. Fields found: {response.json().keys()}.",
        )
        self.assertEqual(response.json()["extra"], self.data[0].extra)

    def test_patch_requires_authentication(self):
        logging.disable(logging.CRITICAL)
        response = self.client.patch(self.url_get(0), {"created": self.data[1].created})
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 403)

    def test_delete_requires_authentication(self):
        logging.disable(logging.CRITICAL)
        response = self.client.delete(self.url_get(0))
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 403)

    def test_patch(self):
        self.client.force_login(self.user)
        new_value = self.client.get(self.url_get(1)).json()["scenario"]
        logging.disable(logging.CRITICAL)
        response = self.client.patch(self.url_get(0), {"scenario": new_value})
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 200)
        response = self.client.get(self.url_get(0))
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.json(), dict)
        self.assertIn("scenario", response.json())
        self.assertEqual(response.json()["scenario"], new_value)

    def test_list_returns_all_records(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), self.num_records)

    def test_list_returns_filtered_data(self):
        self.client.force_login(self.user)
        response = self.client.get(
            self.url,
            {
                "id": self.data[0].id,
                "quantity_produced": self.data[0].quantity_produced,
                "quantity_sold": self.data[0].quantity_sold,
                "quantity_other_uses": self.data[0].quantity_other_uses,
                "quantity_consumed": self.data[0].quantity_consumed,
                "price": self.data[0].price,
                "income": self.data[0].income,
                "expenditure": self.data[0].expenditure,
                "kcals_consumed": self.data[0].kcals_consumed,
                "percentage_kcals": self.data[0].percentage_kcals,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 1)

    def test_search(self):
        self.client.force_login(self.user)
        response = self.client.get(
            self.url,
            {
                "search": self.data[0].scenario,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertGreater(len(response.json()), 0)
        self.assertLess(len(response.json()), self.num_records)
        response = self.client.get(
            self.url,
            {
                "search": self.data[0].scenario + "xyz",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 0)

    def test_search_by_zone_code_prefix(self):
        zone_code = self.data[0].livelihood_zone_baseline.livelihood_zone.code
        # Zones whose code or alternate code starts with the term match, e.g. ML02 and ML02-TAR.
        code_prefix_activity = LivelihoodActivityFactory(
            livelihood_zone_baseline__livelihood_zone__code=f"{zone_code}-TAR"
        )
        alternate_code_prefix_zone = self.data[1].livelihood_zone_baseline.livelihood_zone
        alternate_code_prefix_zone.alternate_code = f"{zone_code.lower()} alt"
        alternate_code_prefix_zone.save()
        # A zone that only contains the term elsewhere in its alternate code does not.
        non_prefix_zone = self.data[2].livelihood_zone_baseline.livelihood_zone
        non_prefix_zone.alternate_code = f"OLD-{zone_code}"
        non_prefix_zone.save()
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"search": zone_code})
        self.assertEqual(response.status_code, 200)
        self.assertCountEqual(
            [row["id"] for row in response.json()], [self.data[0].id, self.data[1].id, code_prefix_activity.id]
        )
        # Terms shorter than 4 characters don't restrict the zones.
        response = self.client.get(self.url, {"search": zone_code[:3]})
        self.assertEqual(response.status_code, 200)
        self.assertIn(self.data[2].id, [row["id"] for row in response.json()])

    def test_json(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"format": "json"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), self.num_records)

    def test_csv(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"format": "csv"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"][:8], "text/csv")
        try:
            content = "".join([s.decode("utf-8") for s in response.streaming_content])
        except AttributeError:
            content = response.content.decode("utf-8")
        df = pd.read_csv(StringIO(content)).fillna("")
        self.assertEqual(len(df), self.num_records)

    def test_html(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"format": "html"})
        self.assertEqual(response.status_code, 200)
        try:
            content = "".join([s.decode("utf-8") for s in response.streaming_content])
        except AttributeError:
            content = response.content
        df = pd.read_html(content)[0].fillna("")
        self.assertEqual(len(df), self.num_records + 1)

    def test_search_by_zone_code_and_year(self):
        self.client.force_login(self.user)
        baseline = LivelihoodZoneBaselineFactory()
        activity = LivelihoodActivityFactory(livelihood_zone_baseline=baseline)
        zone_code = baseline.livelihood_zone.code
        ref_year = baseline.reference_year_end_date.year
        response = self.client.get(self.url, {"search": f"{zone_code} {ref_year}"})
        self.assertEqual(response.status_code, 200)
        ids = [r["id"] for r in response.json()]
        self.assertIn(activity.pk, ids)

    def test_filter_by_country(self):
        self.client.force_login(self.user)
        country = CountryFactory(
            iso3166a2="AA",
            iso3166a3="AAA",
            iso3166n3=911,
            iso_en_ro_name="A Country",
            iso_en_name="AA Country",
            name="AA Country",
        )
        LivelihoodActivityFactory(livelihood_zone_baseline__livelihood_zone__country=country)
        response = self.client.get(self.url, {"country": country.iso3166a2})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(json.loads(response.content)), 1)
        response = self.client.get(self.url, {"country": country.iso_en_ro_name})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(json.loads(response.content.decode("utf-8"))), 1)

    def test_filter_by_product(self):
        self.client.force_login(self.user)
        parent = ClassifiedProductFactory(cpc="K011")
        product = ClassifiedProductFactory(
            cpc="K0111",
            description_en="my product",
            common_name_en="common",
            kcals_per_unit=550,
            parent=parent,
            aliases=["test"],
        )
        LivelihoodActivityFactory(livelihood_strategy__product=product)
        response = self.client.get(self.url, {"product": "K011"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(json.loads(response.content)), 1)
        # filter by cpc
        response = self.client.get(self.url, {"product": "K0111"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(json.loads(response.content)), 1)
        # filter by cpc startswith
        response = self.client.get(self.url, {"product": "K01111"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(json.loads(response.content)), 0)
        # filter by description icontains
        response = self.client.get(self.url, {"product": "my"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(json.loads(response.content.decode("utf-8"))), 1)
        # filter by description
        response = self.client.get(self.url, {"product": "my product"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(json.loads(response.content.decode("utf-8"))), 1)
        # filter by alias
        response = self.client.get(self.url, {"product": "test"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(json.loads(response.content.decode("utf-8"))), 1)

    def test_filter_by_cpc(self):
        self.client.force_login(self.user)
        parent = ClassifiedProductFactory(cpc="K011")
        product = ClassifiedProductFactory(
            cpc="K0111",
            description_en="my product",
            common_name_en="common",
            kcals_per_unit=550,
            parent=parent,
        )
        ClassifiedProductFactory(cpc="K01111")
        LivelihoodActivityFactory(livelihood_strategy__product=product)
        # test filter by cpc exact match
        response = self.client.get(self.url, {"cpc": "K0111"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(json.loads(response.content)), 1)
        # test filter by cpc startswith
        response = self.client.get(self.url, {"cpc": "K01"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(json.loads(response.content)), 1)
        # test filter by cpc lowercase/case in-sensitive
        response = self.client.get(self.url, {"cpc": "k0111"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(json.loads(response.content.decode("utf-8"))), 1)
        # test filter by product not having a strategy
        response = self.client.get(self.url, {"cpc": "K01111"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(json.loads(response.content.decode("utf-8"))), 0)


class BaselineLivelihoodActivityViewSetTestCase(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.num_records = 5
        cls.data = [BaselineLivelihoodActivityFactory() for _ in range(cls.num_records)]
        cls.user = User.objects.create_superuser("test", "test@test.com", "password")

    def setUp(self):
        self.url = reverse("baselinelivelihoodactivity-list")
        self.url_get = lambda n: reverse("baselinelivelihoodactivity-detail", args=(self.data[n].pk,))

    def test_get_record(self):
        response = self.client.get(self.url_get(0))
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.json(), dict)
        expected_fields = (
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
            "household_labor_provider",
            "household_labor_provider_label",
            "scenario",
            "scenario_label",
            "wealth_group",
            "wealth_group_label",
            "wealth_group_category",
            "wealth_group_category_name",
            "wealth_group_category_short_name",
            "wealth_group_category_description",
            "wealth_group_percentage_of_households",
            "wealth_group_average_household_size",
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
            "extra",
        )
        self.assertCountEqual(
            response.json().keys(),
            expected_fields,
            "BaselineLivelihoodActivity: "
            f"Fields expected: {expected_fields}. "
            f"Fields found: {response.json().keys()}.",
        )

    def test_patch_requires_authentication(self):
        logging.disable(logging.CRITICAL)
        response = self.client.patch(self.url_get(0), {"created": self.data[1].created})
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 403)

    def test_delete_requires_authentication(self):
        logging.disable(logging.CRITICAL)
        response = self.client.delete(self.url_get(0))
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 403)

    def test_patch(self):
        self.client.force_login(self.user)
        new_value = self.client.get(self.url_get(1)).json()["scenario"]
        logging.disable(logging.CRITICAL)
        response = self.client.patch(self.url_get(0), {"scenario": new_value})
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 200)
        response = self.client.get(self.url_get(0))
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.json(), dict)
        self.assertIn("scenario", response.json())
        self.assertEqual(response.json()["scenario"], new_value)

    def test_list_returns_all_records(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), self.num_records)

    def test_list_returns_filtered_data(self):
        response = self.client.get(
            self.url,
            {
                "id": self.data[0].id,
                "quantity_produced": self.data[0].quantity_produced,
                "quantity_sold": self.data[0].quantity_sold,
                "quantity_other_uses": self.data[0].quantity_other_uses,
                "quantity_consumed": self.data[0].quantity_consumed,
                "price": self.data[0].price,
                "income": self.data[0].income,
                "expenditure": self.data[0].expenditure,
                "kcals_consumed": self.data[0].kcals_consumed,
                "percentage_kcals": self.data[0].percentage_kcals,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 1)

    def test_search(self):
        response = self.client.get(
            self.url,
            {
                "search": self.data[0].scenario,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertGreater(len(response.json()), 0)
        response = self.client.get(
            self.url,
            {
                "search": self.data[0].scenario + "xyz",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 0)

    def test_json(self):
        response = self.client.get(self.url, {"format": "json"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), self.num_records)

    def test_csv(self):
        response = self.client.get(self.url, {"format": "csv"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"][:8], "text/csv")
        try:
            content = "".join([s.decode("utf-8") for s in response.streaming_content])
        except AttributeError:
            content = response.content.decode("utf-8")
        df = pd.read_csv(StringIO(content)).fillna("")
        self.assertEqual(len(df), self.num_records)

    def test_csv_columns_align_when_season_is_missing(self):
        """
        Test that CSV columns line up when only some activities have a Season.

        The season fields are omitted from the serialized data for activities
        without a Season, e.g. FoodPurchase, so the CSV must still contain empty
        values for those fields.
        """
        crop_production = BaselineLivelihoodActivityFactory(strategy_type=LivelihoodStrategyType.CROP_PRODUCTION)
        food_purchase = BaselineLivelihoodActivityFactory(
            strategy_type=LivelihoodStrategyType.FOOD_PURCHASE,
            livelihood_strategy__season=None,
        )
        response = self.client.get(self.url, {"format": "csv"})
        self.assertEqual(response.status_code, 200)
        content = response.content.decode("utf-8-sig")
        rows = list(csv.reader(StringIO(content)))
        self.assertIn("season", rows[0])
        for row in rows[1:]:
            self.assertEqual(len(row), len(rows[0]))
        rows = {row["id"]: row for row in csv.DictReader(StringIO(content))}
        self.assertEqual(rows[str(crop_production.pk)]["strategy_type"], LivelihoodStrategyType.CROP_PRODUCTION)
        self.assertEqual(rows[str(crop_production.pk)]["season"], str(crop_production.livelihood_strategy.season.pk))
        self.assertEqual(rows[str(food_purchase.pk)]["strategy_type"], LivelihoodStrategyType.FOOD_PURCHASE)
        self.assertEqual(rows[str(food_purchase.pk)]["season"], "")
        self.assertEqual(rows[str(food_purchase.pk)]["season_name"], "")
        self.assertEqual(rows[str(food_purchase.pk)]["product"], food_purchase.livelihood_strategy.product.pk)

    def test_csv_columns_are_serializer_fields(self):
        """
        Test that the CSV columns are the serializer fields, even if no row has a value for some of them.

        An extract that only contains activities without a Season, e.g. FoodPurchase,
        must still contain the season columns, so that all extracts have the same layout.
        """
        food_purchase = BaselineLivelihoodActivityFactory(
            strategy_type=LivelihoodStrategyType.FOOD_PURCHASE,
            livelihood_strategy__season=None,
        )
        response = self.client.get(
            self.url, {"format": "csv", "livelihood_zone_baseline": food_purchase.livelihood_zone_baseline.pk}
        )
        self.assertEqual(response.status_code, 200)
        rows = list(csv.reader(StringIO(response.content.decode("utf-8-sig"))))
        self.assertEqual(rows[0], BaselineLivelihoodActivitySerializer.Meta.fields)
        self.assertEqual(len(rows), 2)
        row = dict(zip(rows[0], rows[1]))
        self.assertEqual(row["id"], str(food_purchase.pk))
        self.assertEqual(row["season"], "")

    def test_csv_empty_has_header(self):
        """
        Test that a CSV extract with no rows still contains the header row.
        """
        livelihood_zone_baseline = LivelihoodZoneBaselineFactory()
        response = self.client.get(
            self.url, {"format": "csv", "livelihood_zone_baseline": livelihood_zone_baseline.pk}
        )
        self.assertEqual(response.status_code, 200)
        rows = list(csv.reader(StringIO(response.content.decode("utf-8-sig"))))
        self.assertEqual(rows, [BaselineLivelihoodActivitySerializer.Meta.fields])

    def test_csv_error(self):
        """
        Test that a CSV error response contains the error, rather than the serializer fields.
        """
        with self.assertLogs("django.request", level="WARNING"):
            response = self.client.get(reverse("baselinelivelihoodactivity-detail", args=(0,)), {"format": "csv"})
        self.assertEqual(response.status_code, 404)
        rows = list(csv.reader(StringIO(response.content.decode("utf-8-sig"))))
        self.assertEqual(rows[0], ["detail"])

    def test_html(self):
        response = self.client.get(self.url, {"format": "html"})
        self.assertEqual(response.status_code, 200)
        try:
            content = "".join([s.decode("utf-8") for s in response.streaming_content])
        except AttributeError:
            content = response.content
        df = pd.read_html(content)[0].fillna("")
        self.assertEqual(len(df), self.num_records + 1)

    def test_filter_by_country(self):
        country = CountryFactory(
            iso3166a2="AA",
            iso3166a3="AAA",
            iso3166n3=911,
            iso_en_ro_name="A Country",
            iso_en_name="AA Country",
            name="AA Country",
        )
        BaselineLivelihoodActivityFactory(livelihood_zone_baseline__livelihood_zone__country=country)
        response = self.client.get(self.url, {"country": country.iso3166a2})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(json.loads(response.content)), 1)
        response = self.client.get(self.url, {"country": country.iso_en_ro_name})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(json.loads(response.content.decode("utf-8"))), 1)


class ResponseLivelihoodActivityViewSetTestCase(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.num_records = 5
        cls.data = [ResponseLivelihoodActivityFactory() for _ in range(cls.num_records)]
        cls.user = User.objects.create_superuser("test", "test@test.com", "password")

    def setUp(self):
        self.url = reverse("responselivelihoodactivity-list")
        self.url_get = lambda n: reverse("responselivelihoodactivity-detail", args=(self.data[n].pk,))

    def test_get_record(self):
        response = self.client.get(self.url_get(0))
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.json(), dict)
        expected_fields = (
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
            "household_labor_provider",
            "household_labor_provider_label",
            "scenario",
            "scenario_label",
            "wealth_group",
            "wealth_group_label",
            "wealth_group_category",
            "wealth_group_category_name",
            "wealth_group_category_short_name",
            "wealth_group_category_description",
            "wealth_group_percentage_of_households",
            "wealth_group_average_household_size",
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
            "extra",
        )
        self.assertCountEqual(
            response.json().keys(),
            expected_fields,
            "ResponseLivelihoodActivity: "
            f"Fields expected: {expected_fields}. "
            f"Fields found: {response.json().keys()}.",
        )

    def test_patch_requires_authentication(self):
        logging.disable(logging.CRITICAL)
        response = self.client.patch(self.url_get(0), {"created": self.data[1].created})
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 403)

    def test_delete_requires_authentication(self):
        logging.disable(logging.CRITICAL)
        response = self.client.delete(self.url_get(0))
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 403)

    def test_patch(self):
        self.client.force_login(self.user)
        new_value = self.client.get(self.url_get(1)).json()["scenario"]
        logging.disable(logging.CRITICAL)
        response = self.client.patch(self.url_get(0), {"scenario": new_value})
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 200)
        response = self.client.get(self.url_get(0))
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.json(), dict)
        self.assertIn("scenario", response.json())
        self.assertEqual(response.json()["scenario"], new_value)

    def test_list_returns_all_records(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), self.num_records)

    def test_list_returns_filtered_data(self):
        response = self.client.get(
            self.url,
            {
                "id": self.data[0].id,
                "quantity_produced": self.data[0].quantity_produced,
                "quantity_sold": self.data[0].quantity_sold,
                "quantity_other_uses": self.data[0].quantity_other_uses,
                "quantity_consumed": self.data[0].quantity_consumed,
                "price": self.data[0].price,
                "income": self.data[0].income,
                "expenditure": self.data[0].expenditure,
                "kcals_consumed": self.data[0].kcals_consumed,
                "percentage_kcals": self.data[0].percentage_kcals,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 1)

    def test_search(self):
        response = self.client.get(
            self.url,
            {
                "search": self.data[0].strategy_type,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertGreater(len(response.json()), 0)
        self.assertLess(len(response.json()), self.num_records)
        response = self.client.get(
            self.url,
            {
                "search": self.data[0].strategy_type + "xyz",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 0)

    def test_json(self):
        response = self.client.get(self.url, {"format": "json"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), self.num_records)

    def test_csv(self):
        response = self.client.get(self.url, {"format": "csv"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"][:8], "text/csv")
        try:
            content = "".join([s.decode("utf-8") for s in response.streaming_content])
        except AttributeError:
            content = response.content.decode("utf-8")
        df = pd.read_csv(StringIO(content)).fillna("")
        self.assertEqual(len(df), self.num_records)

    def test_html(self):
        response = self.client.get(self.url, {"format": "html"})
        self.assertEqual(response.status_code, 200)
        try:
            content = "".join([s.decode("utf-8") for s in response.streaming_content])
        except AttributeError:
            content = response.content
        df = pd.read_html(content)[0].fillna("")
        self.assertEqual(len(df), self.num_records + 1)

    def test_filter_by_country(self):
        country = CountryFactory(
            iso3166a2="AA",
            iso3166a3="AAA",
            iso3166n3=911,
            iso_en_ro_name="A Country",
            iso_en_name="AA Country",
            name="AA Country",
        )
        ResponseLivelihoodActivityFactory(livelihood_zone_baseline__livelihood_zone__country=country)
        response = self.client.get(self.url, {"country": country.iso3166a2})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(json.loads(response.content)), 1)
        response = self.client.get(self.url, {"country": country.iso_en_ro_name})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(json.loads(response.content.decode("utf-8"))), 1)


class MilkProductionViewSetTestCase(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.num_records = 5
        cls.data = [MilkProductionFactory() for _ in range(cls.num_records)]
        cls.user = User.objects.create_superuser("test", "test@test.com", "password")

    def setUp(self):
        self.url = reverse("milkproduction-list")
        self.url_get = lambda n: reverse("milkproduction-detail", args=(self.data[n].pk,))

    def test_get_record(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url_get(0))
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.json(), dict)
        expected_fields = (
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
            "household_labor_provider",
            "household_labor_provider_label",
            "scenario",
            "scenario_label",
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
            "milking_animals",
            "lactation_days",
            "daily_production",
            "type_of_milk_sold_or_other_uses",
            "extra",
        )
        self.assertCountEqual(
            response.json().keys(),
            expected_fields,
            f"MilkProduction: Fields expected: {expected_fields}. Fields found: {response.json().keys()}.",
        )

    def test_patch_requires_authentication(self):
        logging.disable(logging.CRITICAL)
        response = self.client.patch(self.url_get(0), {"created": self.data[1].created})
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 403)

    def test_delete_requires_authentication(self):
        logging.disable(logging.CRITICAL)
        response = self.client.delete(self.url_get(0))
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 403)

    def test_patch(self):
        self.client.force_login(self.user)
        new_value = self.client.get(self.url_get(1)).json()["scenario"]
        logging.disable(logging.CRITICAL)
        response = self.client.patch(self.url_get(0), {"scenario": new_value})
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 200)
        response = self.client.get(self.url_get(0))
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.json(), dict)
        self.assertIn("scenario", response.json())
        self.assertEqual(response.json()["scenario"], new_value)

    def test_list_returns_all_records(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), self.num_records)

    def test_list_returns_filtered_data(self):
        self.client.force_login(self.user)
        response = self.client.get(
            self.url,
            {
                "id": self.data[0].id,
                "quantity_produced": self.data[0].quantity_produced,
                "quantity_sold": self.data[0].quantity_sold,
                "quantity_other_uses": self.data[0].quantity_other_uses,
                "quantity_consumed": self.data[0].quantity_consumed,
                "price": self.data[0].price,
                "income": self.data[0].income,
                "percentage_kcals": self.data[0].percentage_kcals,
                "milking_animals": self.data[0].milking_animals,
                "lactation_days": self.data[0].lactation_days,
                "daily_production": self.data[0].daily_production,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 1)

    def test_search(self):
        self.client.force_login(self.user)
        response = self.client.get(
            self.url,
            {
                "search": self.data[0].scenario,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertGreater(len(response.json()), 0)
        self.assertLess(len(response.json()), self.num_records)
        response = self.client.get(
            self.url,
            {
                "search": self.data[0].scenario + "xyz",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 0)

    def test_json(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"format": "json"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), self.num_records)

    def test_csv(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"format": "csv"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"][:8], "text/csv")
        try:
            content = "".join([s.decode("utf-8") for s in response.streaming_content])
        except AttributeError:
            content = response.content.decode("utf-8")
        df = pd.read_csv(StringIO(content)).fillna("")
        self.assertEqual(len(df), self.num_records)

    def test_html(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"format": "html"})
        self.assertEqual(response.status_code, 200)
        try:
            content = "".join([s.decode("utf-8") for s in response.streaming_content])
        except AttributeError:
            content = response.content
        df = pd.read_html(content)[0].fillna("")
        self.assertEqual(len(df), self.num_records + 1)


class ButterProductionViewSetTestCase(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.num_records = 5
        cls.data = [ButterProductionFactory() for _ in range(cls.num_records)]
        cls.user = User.objects.create_superuser("test", "test@test.com", "password")

    def setUp(self):
        self.url = reverse("butterproduction-list")
        self.url_get = lambda n: reverse("butterproduction-detail", args=(self.data[n].pk,))

    def test_get_record(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url_get(0))
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.json(), dict)
        expected_fields = (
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
            "household_labor_provider",
            "household_labor_provider_label",
            "scenario",
            "scenario_label",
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
            "extra",
        )
        self.assertCountEqual(
            response.json().keys(),
            expected_fields,
            f"ButterProduction: Fields expected: {expected_fields}. Fields found: {response.json().keys()}.",
        )

    def test_patch_requires_authentication(self):
        logging.disable(logging.CRITICAL)
        response = self.client.patch(self.url_get(0), {"created": self.data[1].created})
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 403)

    def test_delete_requires_authentication(self):
        logging.disable(logging.CRITICAL)
        response = self.client.delete(self.url_get(0))
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 403)

    def test_patch(self):
        self.client.force_login(self.user)
        new_value = self.client.get(self.url_get(1)).json()["scenario"]
        logging.disable(logging.CRITICAL)
        response = self.client.patch(self.url_get(0), {"scenario": new_value})
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 200)
        response = self.client.get(self.url_get(0))
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.json(), dict)
        self.assertIn("scenario", response.json())
        self.assertEqual(response.json()["scenario"], new_value)

    def test_list_returns_all_records(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), self.num_records)

    def test_list_returns_filtered_data(self):
        self.client.force_login(self.user)
        response = self.client.get(
            self.url,
            {
                "id": self.data[0].id,
                "quantity_produced": self.data[0].quantity_produced,
                "quantity_sold": self.data[0].quantity_sold,
                "quantity_other_uses": self.data[0].quantity_other_uses,
                "quantity_consumed": self.data[0].quantity_consumed,
                "price": self.data[0].price,
                "income": self.data[0].income,
                "percentage_kcals": self.data[0].percentage_kcals,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 1)

    def test_search(self):
        self.client.force_login(self.user)
        response = self.client.get(
            self.url,
            {
                "search": self.data[0].scenario,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertGreater(len(response.json()), 0)
        self.assertLess(len(response.json()), self.num_records)
        response = self.client.get(
            self.url,
            {
                "search": self.data[0].scenario + "xyz",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 0)

    def test_json(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"format": "json"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), self.num_records)

    def test_csv(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"format": "csv"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"][:8], "text/csv")
        try:
            content = "".join([s.decode("utf-8") for s in response.streaming_content])
        except AttributeError:
            content = response.content.decode("utf-8")
        df = pd.read_csv(StringIO(content)).fillna("")
        self.assertEqual(len(df), self.num_records)

    def test_html(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"format": "html"})
        self.assertEqual(response.status_code, 200)
        try:
            content = "".join([s.decode("utf-8") for s in response.streaming_content])
        except AttributeError:
            content = response.content
        df = pd.read_html(content)[0].fillna("")
        self.assertEqual(len(df), self.num_records + 1)


class MeatProductionViewSetTestCase(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.num_records = 5
        cls.data = [MeatProductionFactory() for _ in range(cls.num_records)]
        cls.user = User.objects.create_superuser("test", "test@test.com", "password")

    def setUp(self):
        self.url = reverse("meatproduction-list")
        self.url_get = lambda n: reverse("meatproduction-detail", args=(self.data[n].pk,))

    def test_get_record(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url_get(0))
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.json(), dict)
        expected_fields = (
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
            "household_labor_provider",
            "household_labor_provider_label",
            "scenario",
            "scenario_label",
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
            "animals_slaughtered",
            "carcass_weight",
            "extra",
        )
        self.assertCountEqual(
            response.json().keys(),
            expected_fields,
            f"MeatProduction: Fields expected: {expected_fields}. Fields found: {response.json().keys()}.",
        )

    def test_patch_requires_authentication(self):
        logging.disable(logging.CRITICAL)
        response = self.client.patch(self.url_get(0), {"created": self.data[1].created})
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 403)

    def test_delete_requires_authentication(self):
        logging.disable(logging.CRITICAL)
        response = self.client.delete(self.url_get(0))
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 403)

    def test_patch(self):
        self.client.force_login(self.user)
        new_value = self.client.get(self.url_get(1)).json()["scenario"]
        logging.disable(logging.CRITICAL)
        response = self.client.patch(self.url_get(0), {"scenario": new_value})
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 200)
        response = self.client.get(self.url_get(0))
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.json(), dict)
        self.assertIn("scenario", response.json())
        self.assertEqual(response.json()["scenario"], new_value)

    def test_list_returns_all_records(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), self.num_records)

    def test_list_returns_filtered_data(self):
        self.client.force_login(self.user)
        response = self.client.get(
            self.url,
            {
                "id": self.data[0].id,
                "quantity_produced": self.data[0].quantity_produced,
                "quantity_sold": self.data[0].quantity_sold,
                "price": self.data[0].price,
                "income": self.data[0].income,
                "kcals_consumed": self.data[0].kcals_consumed,
                "percentage_kcals": self.data[0].percentage_kcals,
                "animals_slaughtered": self.data[0].animals_slaughtered,
                "carcass_weight": self.data[0].carcass_weight,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 1)

    def test_search(self):
        self.client.force_login(self.user)
        response = self.client.get(
            self.url,
            {
                "search": self.data[0].scenario,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertGreater(len(response.json()), 0)
        self.assertLess(len(response.json()), self.num_records)
        response = self.client.get(
            self.url,
            {
                "search": self.data[0].scenario + "xyz",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 0)

    def test_json(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"format": "json"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), self.num_records)

    def test_csv(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"format": "csv"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"][:8], "text/csv")
        try:
            content = "".join([s.decode("utf-8") for s in response.streaming_content])
        except AttributeError:
            content = response.content.decode("utf-8")
        df = pd.read_csv(StringIO(content)).fillna("")
        self.assertEqual(len(df), self.num_records)

    def test_html(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"format": "html"})
        self.assertEqual(response.status_code, 200)
        try:
            content = "".join([s.decode("utf-8") for s in response.streaming_content])
        except AttributeError:
            content = response.content
        df = pd.read_html(content)[0].fillna("")
        self.assertEqual(len(df), self.num_records + 1)


class LivestockSalesViewSetTestCase(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.num_records = 5
        cls.data = [LivestockSaleFactory() for _ in range(cls.num_records)]
        cls.user = User.objects.create_superuser("test", "test@test.com", "password")

    def setUp(self):
        self.url = reverse("livestocksale-list")
        self.url_get = lambda n: reverse("livestocksale-detail", args=(self.data[n].pk,))

    def test_get_record(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url_get(0))
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.json(), dict)
        expected_fields = (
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
            "household_labor_provider",
            "household_labor_provider_label",
            "scenario",
            "scenario_label",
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
            "extra",
        )
        self.assertCountEqual(
            response.json().keys(),
            expected_fields,
            f"LivestockSales: Fields expected: {expected_fields}. Fields found: {response.json().keys()}.",
        )

    def test_patch_requires_authentication(self):
        logging.disable(logging.CRITICAL)
        response = self.client.patch(self.url_get(0), {"created": self.data[1].created})
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 403)

    def test_delete_requires_authentication(self):
        logging.disable(logging.CRITICAL)
        response = self.client.delete(self.url_get(0))
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 403)

    def test_patch(self):
        self.client.force_login(self.user)
        new_value = self.client.get(self.url_get(1)).json()["scenario"]
        logging.disable(logging.CRITICAL)
        response = self.client.patch(self.url_get(0), {"scenario": new_value})
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 200)
        response = self.client.get(self.url_get(0))
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.json(), dict)
        self.assertIn("scenario", response.json())
        self.assertEqual(response.json()["scenario"], new_value)

    def test_list_returns_all_records(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), self.num_records)

    def test_list_returns_filtered_data(self):
        self.client.force_login(self.user)
        response = self.client.get(
            self.url,
            {
                "id": self.data[0].id,
                "quantity_sold": self.data[0].quantity_sold,
                "price": self.data[0].price,
                "income": self.data[0].income,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 1)

    def test_search(self):
        self.client.force_login(self.user)
        response = self.client.get(
            self.url,
            {
                "search": self.data[0].scenario,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertGreater(len(response.json()), 0)
        self.assertLess(len(response.json()), self.num_records)
        response = self.client.get(
            self.url,
            {
                "search": self.data[0].scenario + "xyz",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 0)

    def test_json(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"format": "json"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), self.num_records)

    def test_csv(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"format": "csv"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"][:8], "text/csv")
        try:
            content = "".join([s.decode("utf-8") for s in response.streaming_content])
        except AttributeError:
            content = response.content.decode("utf-8")
        df = pd.read_csv(StringIO(content)).fillna("")
        self.assertEqual(len(df), self.num_records)

    def test_html(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"format": "html"})
        self.assertEqual(response.status_code, 200)
        try:
            content = "".join([s.decode("utf-8") for s in response.streaming_content])
        except AttributeError:
            content = response.content
        df = pd.read_html(content)[0].fillna("")
        self.assertEqual(len(df), self.num_records + 1)


class CropProductionViewSetTestCase(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.num_records = 5
        cls.data = [CropProductionFactory() for _ in range(cls.num_records)]
        cls.user = User.objects.create_superuser("test", "test@test.com", "password")

    def setUp(self):
        self.url = reverse("cropproduction-list")
        self.url_get = lambda n: reverse("cropproduction-detail", args=(self.data[n].pk,))

    def test_get_record(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url_get(0))
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.json(), dict)
        expected_fields = (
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
            "household_labor_provider",
            "household_labor_provider_label",
            "scenario",
            "scenario_label",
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
            "extra",
        )
        self.assertCountEqual(
            response.json().keys(),
            expected_fields,
            f"CropProduction: Fields expected: {expected_fields}. Fields found: {response.json().keys()}.",
        )

    def test_patch_requires_authentication(self):
        logging.disable(logging.CRITICAL)
        response = self.client.patch(self.url_get(0), {"created": self.data[1].created})
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 403)

    def test_delete_requires_authentication(self):
        logging.disable(logging.CRITICAL)
        response = self.client.delete(self.url_get(0))
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 403)

    def test_patch(self):
        self.client.force_login(self.user)
        new_value = self.client.get(self.url_get(1)).json()["scenario"]
        logging.disable(logging.CRITICAL)
        response = self.client.patch(self.url_get(0), {"scenario": new_value})
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 200)
        response = self.client.get(self.url_get(0))
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.json(), dict)
        self.assertIn("scenario", response.json())
        self.assertEqual(response.json()["scenario"], new_value)

    def test_list_returns_all_records(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), self.num_records)

    def test_list_returns_filtered_data(self):
        self.client.force_login(self.user)
        response = self.client.get(
            self.url,
            {
                "id": self.data[0].id,
                "quantity_produced": self.data[0].quantity_produced,
                "quantity_sold": self.data[0].quantity_sold,
                "quantity_other_uses": self.data[0].quantity_other_uses,
                "price": self.data[0].price,
                "income": self.data[0].income,
                "kcals_consumed": self.data[0].kcals_consumed,
                "percentage_kcals": self.data[0].percentage_kcals,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 1)

    def test_search(self):
        self.client.force_login(self.user)
        response = self.client.get(
            self.url,
            {
                "search": self.data[0].scenario,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertGreater(len(response.json()), 0)
        self.assertLess(len(response.json()), self.num_records)
        response = self.client.get(
            self.url,
            {
                "search": self.data[0].scenario + "xyz",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 0)

    def test_json(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"format": "json"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), self.num_records)

    def test_csv(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"format": "csv"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"][:8], "text/csv")
        try:
            content = "".join([s.decode("utf-8") for s in response.streaming_content])
        except AttributeError:
            content = response.content.decode("utf-8")
        df = pd.read_csv(StringIO(content)).fillna("")
        self.assertEqual(len(df), self.num_records)

    def test_html(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"format": "html"})
        self.assertEqual(response.status_code, 200)
        try:
            content = "".join([s.decode("utf-8") for s in response.streaming_content])
        except AttributeError:
            content = response.content
        df = pd.read_html(content)[0].fillna("")
        self.assertEqual(len(df), self.num_records + 1)


class FoodPurchaseViewSetTestCase(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.num_records = 5
        cls.data = [FoodPurchaseFactory() for _ in range(cls.num_records)]
        cls.user = User.objects.create_superuser("test", "test@test.com", "password")

    def setUp(self):
        self.url = reverse("foodpurchase-list")
        self.url_get = lambda n: reverse("foodpurchase-detail", args=(self.data[n].pk,))

    def test_get_record(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url_get(0))
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.json(), dict)
        expected_fields = (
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
            "household_labor_provider",
            "household_labor_provider_label",
            "scenario",
            "scenario_label",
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
            "unit_multiple",
            "months_per_year",
            "times_per_month",
            "times_per_year",
            "extra",
        )
        self.assertCountEqual(
            response.json().keys(),
            expected_fields,
            f"FoodPurchase: Fields expected: {expected_fields}. Fields found: {response.json().keys()}.",
        )

    def test_patch_requires_authentication(self):
        logging.disable(logging.CRITICAL)
        response = self.client.patch(self.url_get(0), {"created": self.data[1].created})
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 403)

    def test_delete_requires_authentication(self):
        logging.disable(logging.CRITICAL)
        response = self.client.delete(self.url_get(0))
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 403)

    def test_patch(self):
        self.client.force_login(self.user)
        new_value = self.client.get(self.url_get(1)).json()["scenario"]
        logging.disable(logging.CRITICAL)
        response = self.client.patch(self.url_get(0), {"scenario": new_value})
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 200)
        response = self.client.get(self.url_get(0))
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.json(), dict)
        self.assertIn("scenario", response.json())
        self.assertEqual(response.json()["scenario"], new_value)

    def test_list_returns_all_records(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), self.num_records)

    def test_list_returns_filtered_data(self):
        self.client.force_login(self.user)
        response = self.client.get(
            self.url,
            {
                "id": self.data[0].id,
                "quantity_purchased": self.data[0].quantity_purchased,
                "price": self.data[0].price,
                "expenditure": self.data[0].expenditure,
                "kcals_consumed": self.data[0].kcals_consumed,
                "percentage_kcals": self.data[0].percentage_kcals,
                "unit_multiple": self.data[0].unit_multiple,
                "times_per_year": self.data[0].times_per_year,
                "times_per_month": self.data[0].times_per_month,
                "months_per_year": self.data[0].months_per_year,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 1)

    def test_search(self):
        self.client.force_login(self.user)
        response = self.client.get(
            self.url,
            {
                "search": self.data[0].scenario,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertGreater(len(response.json()), 0)
        self.assertLess(len(response.json()), self.num_records)
        response = self.client.get(
            self.url,
            {
                "search": self.data[0].scenario + "xyz",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 0)

    def test_json(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"format": "json"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), self.num_records)

    def test_csv(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"format": "csv"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"][:8], "text/csv")
        try:
            content = "".join([s.decode("utf-8") for s in response.streaming_content])
        except AttributeError:
            content = response.content.decode("utf-8")
        df = pd.read_csv(StringIO(content)).fillna("")
        self.assertEqual(len(df), self.num_records)

    def test_html(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"format": "html"})
        self.assertEqual(response.status_code, 200)
        try:
            content = "".join([s.decode("utf-8") for s in response.streaming_content])
        except AttributeError:
            content = response.content
        df = pd.read_html(content)[0].fillna("")
        self.assertEqual(len(df), self.num_records + 1)


class PaymentInKindViewSetTestCase(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.num_records = 5
        cls.data = [PaymentInKindFactory() for _ in range(cls.num_records)]
        cls.user = User.objects.create_superuser("test", "test@test.com", "password")

    def setUp(self):
        self.url = reverse("paymentinkind-list")
        self.url_get = lambda n: reverse("paymentinkind-detail", args=(self.data[n].pk,))

    def test_get_record(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url_get(0))
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.json(), dict)
        expected_fields = (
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
            "household_labor_provider",
            "household_labor_provider_label",
            "scenario",
            "scenario_label",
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
            "payment_product",
            "payment_product_common_name",
            "payment_product_description",
            "payment_per_time",
            "people_per_household",
            "times_per_month",
            "months_per_year",
            "extra",
        )
        self.assertCountEqual(
            response.json().keys(),
            expected_fields,
            f"PaymentInKind: Fields expected: {expected_fields}. Fields found: {response.json().keys()}.",
        )

    def test_patch_requires_authentication(self):
        logging.disable(logging.CRITICAL)
        response = self.client.patch(self.url_get(0), {"created": self.data[1].created})
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 403)

    def test_delete_requires_authentication(self):
        logging.disable(logging.CRITICAL)
        response = self.client.delete(self.url_get(0))
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 403)

    def test_patch(self):
        self.client.force_login(self.user)
        new_value = self.client.get(self.url_get(1)).json()["scenario"]
        logging.disable(logging.CRITICAL)
        response = self.client.patch(self.url_get(0), {"scenario": new_value})
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 200)
        response = self.client.get(self.url_get(0))
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.json(), dict)
        self.assertIn("scenario", response.json())
        self.assertEqual(response.json()["scenario"], new_value)

    def test_list_returns_all_records(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), self.num_records)

    def test_list_returns_filtered_data(self):
        self.client.force_login(self.user)
        response = self.client.get(
            self.url,
            {
                "id": self.data[0].id,
                "quantity_produced": self.data[0].quantity_produced,
                "quantity_sold": self.data[0].quantity_sold,
                "price": self.data[0].price,
                "income": self.data[0].income,
                "expenditure": self.data[0].expenditure,
                "kcals_consumed": self.data[0].kcals_consumed,
                "percentage_kcals": self.data[0].percentage_kcals,
                "payment_per_time": self.data[0].payment_per_time,
                "people_per_household": self.data[0].people_per_household,
                "times_per_month": self.data[0].times_per_month,
                "months_per_year": self.data[0].months_per_year,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 1)

    def test_search(self):
        self.client.force_login(self.user)
        response = self.client.get(
            self.url,
            {
                "search": self.data[0].scenario,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertGreater(len(response.json()), 0)
        self.assertLess(len(response.json()), self.num_records)
        response = self.client.get(
            self.url,
            {
                "search": self.data[0].scenario + "xyz",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 0)

    def test_json(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"format": "json"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), self.num_records)

    def test_csv(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"format": "csv"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"][:8], "text/csv")
        try:
            content = "".join([s.decode("utf-8") for s in response.streaming_content])
        except AttributeError:
            content = response.content.decode("utf-8")
        df = pd.read_csv(StringIO(content)).fillna("")
        self.assertEqual(len(df), self.num_records)

    def test_html(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"format": "html"})
        self.assertEqual(response.status_code, 200)
        try:
            content = "".join([s.decode("utf-8") for s in response.streaming_content])
        except AttributeError:
            content = response.content
        df = pd.read_html(content)[0].fillna("")
        self.assertEqual(len(df), self.num_records + 1)

    def test_filter_by_country(self):
        self.client.force_login(self.user)
        country = CountryFactory(
            iso3166a2="AA",
            iso3166a3="AAA",
            iso3166n3=911,
            iso_en_ro_name="A Country",
            iso_en_name="AA Country",
            name="AA Country",
        )
        PaymentInKindFactory(livelihood_zone_baseline__livelihood_zone__country=country)
        response = self.client.get(self.url, {"country": country.iso3166a2})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 1)
        response = self.client.get(self.url, {"country": country.iso_en_ro_name})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 1)

    def test_filter_by_livelihood_zone(self):
        self.client.force_login(self.user)
        livelihood_zone = LivelihoodZoneFactory(code="MW01")
        PaymentInKindFactory(livelihood_zone_baseline__livelihood_zone=livelihood_zone)
        response = self.client.get(self.url, {"livelihood_zone": "MW01"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 1)
        # Case-insensitive match
        response = self.client.get(self.url, {"livelihood_zone": "mw01"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 1)


class ReliefGiftsOtherViewSetTestCase(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.num_records = 5
        cls.data = [ReliefGiftOtherFactory() for _ in range(cls.num_records)]
        cls.user = User.objects.create_superuser("test", "test@test.com", "password")

    def setUp(self):
        self.url = reverse("reliefgiftother-list")
        self.url_get = lambda n: reverse("reliefgiftother-detail", args=(self.data[n].pk,))

    def test_get_record(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url_get(0))
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.json(), dict)
        expected_fields = (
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
            "household_labor_provider",
            "household_labor_provider_label",
            "scenario",
            "scenario_label",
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
            "unit_multiple",
            "months_per_year",
            "times_per_month",
            "times_per_year",
            "extra",
        )
        self.assertCountEqual(
            response.json().keys(),
            expected_fields,
            f"ReliefGiftsOther: Fields expected: {expected_fields}. Fields found: {response.json().keys()}.",
        )

    def test_patch_requires_authentication(self):
        logging.disable(logging.CRITICAL)
        response = self.client.patch(self.url_get(0), {"created": self.data[1].created})
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 403)

    def test_delete_requires_authentication(self):
        logging.disable(logging.CRITICAL)
        response = self.client.delete(self.url_get(0))
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 403)

    def test_patch(self):
        self.client.force_login(self.user)
        new_value = self.client.get(self.url_get(1)).json()["scenario"]
        logging.disable(logging.CRITICAL)
        response = self.client.patch(self.url_get(0), {"scenario": new_value})
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 200)
        response = self.client.get(self.url_get(0))
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.json(), dict)
        self.assertIn("scenario", response.json())
        self.assertEqual(response.json()["scenario"], new_value)

    def test_list_returns_all_records(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), self.num_records)

    def test_list_returns_filtered_data(self):
        self.client.force_login(self.user)
        response = self.client.get(
            self.url,
            {
                "id": self.data[0].id,
                "quantity_produced": self.data[0].quantity_produced,
                "price": self.data[0].price,
                "income": self.data[0].income,
                "kcals_consumed": self.data[0].kcals_consumed,
                "percentage_kcals": self.data[0].percentage_kcals,
                "unit_multiple": self.data[0].unit_multiple,
                "times_per_year": self.data[0].times_per_year,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 1)

    def test_search(self):
        self.client.force_login(self.user)
        response = self.client.get(
            self.url,
            {
                "search": self.data[0].scenario,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertGreater(len(response.json()), 0)
        self.assertLess(len(response.json()), self.num_records)
        response = self.client.get(
            self.url,
            {
                "search": self.data[0].scenario + "xyz",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 0)

    def test_json(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"format": "json"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), self.num_records)

    def test_csv(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"format": "csv"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"][:8], "text/csv")
        try:
            content = "".join([s.decode("utf-8") for s in response.streaming_content])
        except AttributeError:
            content = response.content.decode("utf-8")
        df = pd.read_csv(StringIO(content)).fillna("")
        self.assertEqual(len(df), self.num_records)

    def test_html(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"format": "html"})
        self.assertEqual(response.status_code, 200)
        try:
            content = "".join([s.decode("utf-8") for s in response.streaming_content])
        except AttributeError:
            content = response.content
        df = pd.read_html(content)[0].fillna("")
        self.assertEqual(len(df), self.num_records + 1)


class FishingViewSetTestCase(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.num_records = 5
        cls.data = [FishingFactory() for _ in range(cls.num_records)]
        cls.user = User.objects.create_superuser("test", "test@test.com", "password")

    def setUp(self):
        self.url = reverse("fishing-list")
        self.url_get = lambda n: reverse("fishing-detail", args=(self.data[n].pk,))

    def test_get_record(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url_get(0))
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.json(), dict)
        expected_fields = (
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
            "household_labor_provider",
            "household_labor_provider_label",
            "scenario",
            "scenario_label",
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
            "extra",
        )
        self.assertCountEqual(
            response.json().keys(),
            expected_fields,
            f"Fishing: Fields expected: {expected_fields}. Fields found: {response.json().keys()}.",
        )

    def test_patch_requires_authentication(self):
        logging.disable(logging.CRITICAL)
        response = self.client.patch(self.url_get(0), {"created": self.data[1].created})
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 403)

    def test_delete_requires_authentication(self):
        logging.disable(logging.CRITICAL)
        response = self.client.delete(self.url_get(0))
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 403)

    def test_patch(self):
        self.client.force_login(self.user)
        new_value = self.client.get(self.url_get(1)).json()["scenario"]
        logging.disable(logging.CRITICAL)
        response = self.client.patch(self.url_get(0), {"scenario": new_value})
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 200)
        response = self.client.get(self.url_get(0))
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.json(), dict)
        self.assertIn("scenario", response.json())
        self.assertEqual(response.json()["scenario"], new_value)

    def test_list_returns_all_records(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), self.num_records)

    def test_list_returns_filtered_data(self):
        self.client.force_login(self.user)
        response = self.client.get(
            self.url,
            {
                "id": self.data[0].id,
                "quantity_produced": self.data[0].quantity_produced,
                "quantity_sold": self.data[0].quantity_sold,
                "quantity_other_uses": self.data[0].quantity_other_uses,
                "price": self.data[0].price,
                "income": self.data[0].income,
                "kcals_consumed": self.data[0].kcals_consumed,
                "percentage_kcals": self.data[0].percentage_kcals,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 1)

    def test_search(self):
        self.client.force_login(self.user)
        response = self.client.get(
            self.url,
            {
                "search": self.data[0].scenario,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertGreater(len(response.json()), 0)
        self.assertLess(len(response.json()), self.num_records)
        response = self.client.get(
            self.url,
            {
                "search": self.data[0].scenario + "xyz",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 0)

    def test_json(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"format": "json"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), self.num_records)

    def test_csv(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"format": "csv"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"][:8], "text/csv")
        try:
            content = "".join([s.decode("utf-8") for s in response.streaming_content])
        except AttributeError:
            content = response.content.decode("utf-8")
        df = pd.read_csv(StringIO(content)).fillna("")
        self.assertEqual(len(df), self.num_records)

    def test_html(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"format": "html"})
        self.assertEqual(response.status_code, 200)
        try:
            content = "".join([s.decode("utf-8") for s in response.streaming_content])
        except AttributeError:
            content = response.content
        df = pd.read_html(content)[0].fillna("")
        self.assertEqual(len(df), self.num_records + 1)


class HuntingViewSetTestCase(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.num_records = 5
        cls.data = [HuntingFactory() for _ in range(cls.num_records)]
        cls.user = User.objects.create_superuser("test", "test@test.com", "password")

    def setUp(self):
        self.url = reverse("hunting-list")
        self.url_get = lambda n: reverse("hunting-detail", args=(self.data[n].pk,))

    def test_get_record(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url_get(0))
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.json(), dict)
        expected_fields = (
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
            "household_labor_provider",
            "household_labor_provider_label",
            "scenario",
            "scenario_label",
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
            "extra",
        )
        self.assertCountEqual(
            response.json().keys(),
            expected_fields,
            f"Hunting: Fields expected: {expected_fields}. Fields found: {response.json().keys()}.",
        )

    def test_patch_requires_authentication(self):
        logging.disable(logging.CRITICAL)
        response = self.client.patch(self.url_get(0), {"created": self.data[1].created})
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 403)

    def test_delete_requires_authentication(self):
        logging.disable(logging.CRITICAL)
        response = self.client.delete(self.url_get(0))
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 403)

    def test_patch(self):
        self.client.force_login(self.user)
        new_value = self.client.get(self.url_get(1)).json()["scenario"]
        logging.disable(logging.CRITICAL)
        response = self.client.patch(self.url_get(0), {"scenario": new_value})
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 200)
        response = self.client.get(self.url_get(0))
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.json(), dict)
        self.assertIn("scenario", response.json())
        self.assertEqual(response.json()["scenario"], new_value)

    def test_list_returns_all_records(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), self.num_records)

    def test_list_returns_filtered_data(self):
        self.client.force_login(self.user)
        response = self.client.get(
            self.url,
            {
                "id": self.data[0].id,
                "quantity_produced": self.data[0].quantity_produced,
                "quantity_sold": self.data[0].quantity_sold,
                "quantity_other_uses": self.data[0].quantity_other_uses,
                "price": self.data[0].price,
                "income": self.data[0].income,
                "kcals_consumed": self.data[0].kcals_consumed,
                "percentage_kcals": self.data[0].percentage_kcals,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 1)

    def test_search(self):
        self.client.force_login(self.user)
        response = self.client.get(
            self.url,
            {
                "search": self.data[0].scenario,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertGreater(len(response.json()), 0)
        self.assertLess(len(response.json()), self.num_records)
        response = self.client.get(
            self.url,
            {
                "search": self.data[0].scenario + "xyz",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 0)

    def test_json(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"format": "json"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), self.num_records)

    def test_csv(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"format": "csv"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"][:8], "text/csv")
        try:
            content = "".join([s.decode("utf-8") for s in response.streaming_content])
        except AttributeError:
            content = response.content.decode("utf-8")
        df = pd.read_csv(StringIO(content)).fillna("")
        self.assertEqual(len(df), self.num_records)

    def test_html(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"format": "html"})
        self.assertEqual(response.status_code, 200)
        try:
            content = "".join([s.decode("utf-8") for s in response.streaming_content])
        except AttributeError:
            content = response.content
        df = pd.read_html(content)[0].fillna("")
        self.assertEqual(len(df), self.num_records + 1)


class WildFoodGatheringViewSetTestCase(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.num_records = 5
        cls.data = [WildFoodGatheringFactory() for _ in range(cls.num_records)]
        cls.user = User.objects.create_superuser("test", "test@test.com", "password")

    def setUp(self):
        self.url = reverse("wildfoodgathering-list")
        self.url_get = lambda n: reverse("wildfoodgathering-detail", args=(self.data[n].pk,))

    def test_get_record(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url_get(0))
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.json(), dict)
        expected_fields = (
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
            "household_labor_provider",
            "household_labor_provider_label",
            "scenario",
            "scenario_label",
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
            "extra",
        )
        self.assertCountEqual(
            response.json().keys(),
            expected_fields,
            f"WildFoodGathering: Fields expected: {expected_fields}. Fields found: {response.json().keys()}.",
        )

    def test_patch_requires_authentication(self):
        logging.disable(logging.CRITICAL)
        response = self.client.patch(self.url_get(0), {"created": self.data[1].created})
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 403)

    def test_delete_requires_authentication(self):
        logging.disable(logging.CRITICAL)
        response = self.client.delete(self.url_get(0))
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 403)

    def test_patch(self):
        self.client.force_login(self.user)
        new_value = self.client.get(self.url_get(1)).json()["scenario"]
        logging.disable(logging.CRITICAL)
        response = self.client.patch(self.url_get(0), {"scenario": new_value})
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 200)
        response = self.client.get(self.url_get(0))
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.json(), dict)
        self.assertIn("scenario", response.json())
        self.assertEqual(response.json()["scenario"], new_value)

    def test_list_returns_all_records(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), self.num_records)

    def test_list_returns_filtered_data(self):
        self.client.force_login(self.user)
        response = self.client.get(
            self.url,
            {
                "id": self.data[0].id,
                "quantity_produced": self.data[0].quantity_produced,
                "quantity_sold": self.data[0].quantity_sold,
                "quantity_other_uses": self.data[0].quantity_other_uses,
                "price": self.data[0].price,
                "income": self.data[0].income,
                "kcals_consumed": self.data[0].kcals_consumed,
                "percentage_kcals": self.data[0].percentage_kcals,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 1)

    def test_search(self):
        self.client.force_login(self.user)
        response = self.client.get(
            self.url,
            {
                "search": self.data[0].scenario,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertGreater(len(response.json()), 0)
        self.assertLess(len(response.json()), self.num_records)
        response = self.client.get(
            self.url,
            {
                "search": self.data[0].scenario + "xyz",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 0)

    def test_json(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"format": "json"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), self.num_records)

    def test_csv(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"format": "csv"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"][:8], "text/csv")
        try:
            content = "".join([s.decode("utf-8") for s in response.streaming_content])
        except AttributeError:
            content = response.content.decode("utf-8")
        df = pd.read_csv(StringIO(content)).fillna("")
        self.assertEqual(len(df), self.num_records)

    def test_html(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"format": "html"})
        self.assertEqual(response.status_code, 200)
        try:
            content = "".join([s.decode("utf-8") for s in response.streaming_content])
        except AttributeError:
            content = response.content
        df = pd.read_html(content)[0].fillna("")
        self.assertEqual(len(df), self.num_records + 1)


class OtherCashIncomeViewSetTestCase(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.num_records = 5
        cls.data = [OtherCashIncomeFactory() for _ in range(cls.num_records)]
        cls.user = User.objects.create_superuser("test", "test@test.com", "password")

    def setUp(self):
        self.url = reverse("othercashincome-list")
        self.url_get = lambda n: reverse("othercashincome-detail", args=(self.data[n].pk,))

    def test_get_record(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url_get(0))
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.json(), dict)
        expected_fields = (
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
            "household_labor_provider",
            "household_labor_provider_label",
            "scenario",
            "scenario_label",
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
            "payment_per_time",
            "people_per_household",
            "times_per_month",
            "months_per_year",
            "times_per_year",
            "extra",
        )
        self.assertCountEqual(
            response.json().keys(),
            expected_fields,
            f"OtherCashIncome: Fields expected: {expected_fields}. Fields found: {response.json().keys()}.",
        )

    def test_patch_requires_authentication(self):
        logging.disable(logging.CRITICAL)
        response = self.client.patch(self.url_get(0), {"created": self.data[1].created})
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 403)

    def test_delete_requires_authentication(self):
        logging.disable(logging.CRITICAL)
        response = self.client.delete(self.url_get(0))
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 403)

    def test_patch(self):
        self.client.force_login(self.user)
        new_value = self.client.get(self.url_get(1)).json()["scenario"]
        logging.disable(logging.CRITICAL)
        response = self.client.patch(self.url_get(0), {"scenario": new_value})
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 200)
        response = self.client.get(self.url_get(0))
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.json(), dict)
        self.assertIn("scenario", response.json())
        self.assertEqual(response.json()["scenario"], new_value)

    def test_list_returns_all_records(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), self.num_records)

    def test_list_returns_filtered_data(self):
        self.client.force_login(self.user)
        response = self.client.get(
            self.url,
            {
                "id": self.data[0].id,
                "price": self.data[0].price,
                "income": self.data[0].income,
                "payment_per_time": self.data[0].payment_per_time,
                "people_per_household": self.data[0].people_per_household,
                "times_per_month": self.data[0].times_per_month,
                "months_per_year": self.data[0].months_per_year,
                "times_per_year": self.data[0].times_per_year,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 1)

    def test_search(self):
        self.client.force_login(self.user)
        response = self.client.get(
            self.url,
            {
                "search": self.data[0].scenario,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertGreater(len(response.json()), 0)
        self.assertLess(len(response.json()), self.num_records)
        response = self.client.get(
            self.url,
            {
                "search": self.data[0].scenario + "xyz",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 0)

    def test_json(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"format": "json"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), self.num_records)

    def test_csv(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"format": "csv"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"][:8], "text/csv")
        try:
            content = "".join([s.decode("utf-8") for s in response.streaming_content])
        except AttributeError:
            content = response.content.decode("utf-8")
        df = pd.read_csv(StringIO(content)).fillna("")
        self.assertEqual(len(df), self.num_records)

    def test_html(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"format": "html"})
        self.assertEqual(response.status_code, 200)
        try:
            content = "".join([s.decode("utf-8") for s in response.streaming_content])
        except AttributeError:
            content = response.content
        df = pd.read_html(content)[0].fillna("")
        self.assertEqual(len(df), self.num_records + 1)


class OtherPurchasesViewSetTestCase(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.num_records = 5
        cls.data = [OtherPurchaseFactory() for _ in range(cls.num_records)]
        cls.user = User.objects.create_superuser("test", "test@test.com", "password")

    def setUp(self):
        self.url = reverse("otherpurchase-list")
        self.url_get = lambda n: reverse("otherpurchase-detail", args=(self.data[n].pk,))

    def test_get_record(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url_get(0))
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.json(), dict)
        expected_fields = (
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
            "household_labor_provider",
            "household_labor_provider_label",
            "scenario",
            "scenario_label",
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
            "unit_multiple",
            "times_per_month",
            "months_per_year",
            "extra",
        )
        self.assertCountEqual(
            response.json().keys(),
            expected_fields,
            f"OtherPurchases: Fields expected: {expected_fields}. Fields found: {response.json().keys()}.",
        )

    def test_patch_requires_authentication(self):
        logging.disable(logging.CRITICAL)
        response = self.client.patch(self.url_get(0), {"created": self.data[1].created})
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 403)

    def test_delete_requires_authentication(self):
        logging.disable(logging.CRITICAL)
        response = self.client.delete(self.url_get(0))
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 403)

    def test_patch(self):
        self.client.force_login(self.user)
        new_value = self.client.get(self.url_get(1)).json()["scenario"]
        logging.disable(logging.CRITICAL)
        response = self.client.patch(self.url_get(0), {"scenario": new_value})
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 200)
        response = self.client.get(self.url_get(0))
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.json(), dict)
        self.assertIn("scenario", response.json())
        self.assertEqual(response.json()["scenario"], new_value)

    def test_list_returns_all_records(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), self.num_records)

    def test_list_returns_filtered_data(self):
        self.client.force_login(self.user)
        response = self.client.get(
            self.url,
            {
                "id": self.data[0].id,
                "price": self.data[0].price,
                "expenditure": self.data[0].expenditure,
                "unit_multiple": self.data[0].unit_multiple,
                "times_per_month": self.data[0].times_per_month,
                "months_per_year": self.data[0].months_per_year,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 1)

    def test_search(self):
        self.client.force_login(self.user)
        response = self.client.get(
            self.url,
            {
                "search": self.data[0].scenario,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertGreater(len(response.json()), 0)
        self.assertLess(len(response.json()), self.num_records)
        response = self.client.get(
            self.url,
            {
                "search": self.data[0].scenario + "xyz",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 0)

    def test_json(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"format": "json"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), self.num_records)

    def test_csv(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"format": "csv"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"][:8], "text/csv")
        try:
            content = "".join([s.decode("utf-8") for s in response.streaming_content])
        except AttributeError:
            content = response.content.decode("utf-8")
        df = pd.read_csv(StringIO(content)).fillna("")
        self.assertEqual(len(df), self.num_records)

    def test_html(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"format": "html"})
        self.assertEqual(response.status_code, 200)
        try:
            content = "".join([s.decode("utf-8") for s in response.streaming_content])
        except AttributeError:
            content = response.content
        df = pd.read_html(content)[0].fillna("")
        self.assertEqual(len(df), self.num_records + 1)


class LivelihoodActivitySummaryViewSetTestCase(APITestCase):
    PRODUCT_DEFINITIONS = (
        ("R01122", "Maize (corn), other", "Maize/corn grain"),
        ("R01142", "Sorghum, other", "Sorghum grain"),
        ("R01520", "Cassava", "Cassava"),
        ("L02111", "Cattle", "Cattle"),
        ("S86119", "Other support services to crop production", "Other cropping inputs"),
        ("S86121", "Farm animal husbandry services on inputs owned by others", "Livestock care"),
        ("S88537", "Stone cutting, shaping and finishing services", "Stone cutting"),
        ("P34510", "Wood charcoal", "Charcoal Sales"),
    )
    WEALTH_GROUP_CATEGORIES = [
        {
            "wealth_group_category__code": "VP",
            "wealth_group_category__name_en": "Very poor",
            "wealth_group_category__ordering": 1,
        },
        {
            "wealth_group_category__code": "P",
            "wealth_group_category__name_en": "Poor",
            "wealth_group_category__ordering": 2,
        },
    ]

    @classmethod
    def setUpTestData(cls):
        cls.wealth_group = None
        for cpc, description_en, common_name_en in cls.PRODUCT_DEFINITIONS:
            product = ClassifiedProductFactory(
                cpc=cpc,
                description_en=f"{description_en} description",
                common_name_en=common_name_en,
            )
            for code in ["ML01", "ML02"]:
                zone = LivelihoodZoneFactory(code=code)
                for reference_year in [2011, 2025]:
                    baseline = LivelihoodZoneBaselineFactory(
                        livelihood_zone=zone, reference_year_end_date=datetime.date(reference_year, 9, 30)
                    )
                    # Create communities
                    for community_code in range(2):
                        community = CommunityFactory(
                            livelihood_zone_baseline=baseline, name=f"Community {community_code}"
                        )
                        # Create community wealth groups and activities
                        for wealth_group_category in cls.WEALTH_GROUP_CATEGORIES:
                            wealth_group = CommunityWealthGroupFactory(
                                livelihood_zone_baseline=baseline, community=community, **wealth_group_category
                            )
                            cls._create_livelihood_activities(wealth_group, product)
                    # Create baseline wealth groups and activities
                    for wealth_group_category in cls.WEALTH_GROUP_CATEGORIES:
                        wealth_group = BaselineWealthGroupFactory(
                            livelihood_zone_baseline=baseline,
                            **wealth_group_category,
                        )
                        cls._create_livelihood_activities(wealth_group, product)
                        # Save the first wealth group for further use in test cases.
                        if not cls.wealth_group:
                            cls.wealth_group = wealth_group
        cls.activity_df = cls._get_activity_df(
            LivelihoodActivity.objects.filter(
                livelihood_zone_baseline__livelihood_zone__code__in=["ML01", "ML02"],
            )
        )
        cls.url = reverse("livelihoodactivitysummary-list")

    @classmethod
    def _create_livelihood_activities(cls, wealth_group, product):
        # Response Livelihood Activities are always Baseline-level
        scenarios = (
            LivelihoodActivityScenario.values if not wealth_group.community else [LivelihoodActivityScenario.BASELINE]
        )
        for scenario in scenarios:
            if product.cpc in ["R01122", "R01142", "R01520"]:
                CropProductionFactory(
                    livelihood_zone_baseline=wealth_group.livelihood_zone_baseline,
                    wealth_group=wealth_group,
                    livelihood_strategy__product=product,
                    scenario=scenario,
                )
            elif product.cpc in ["L02111"]:
                LivestockSaleFactory(
                    livelihood_zone_baseline=wealth_group.livelihood_zone_baseline,
                    wealth_group=wealth_group,
                    livelihood_strategy__product=product,
                    scenario=scenario,
                )
            elif product.cpc in ["S86119", "S86121"]:
                OtherPurchaseFactory(
                    livelihood_zone_baseline=wealth_group.livelihood_zone_baseline,
                    wealth_group=wealth_group,
                    livelihood_strategy__product=product,
                    scenario=scenario,
                )
            elif product.cpc in ["S88537", "P34510"]:
                OtherCashIncomeFactory(
                    livelihood_zone_baseline=wealth_group.livelihood_zone_baseline,
                    wealth_group=wealth_group,
                    livelihood_strategy__product=product,
                    scenario=scenario,
                )

    @classmethod
    def _get_activity_df(cls, queryset: QuerySet) -> pd.DataFrame:
        percentage_of_population = (
            WealthGroup.objects.with_percentage_of_population()
            .filter(pk=OuterRef("wealth_group_id"))
            .values("percentage_of_population")
        )
        baseline_average_household_size = (
            LivelihoodZoneBaseline.objects.with_baseline_average_household_size()
            .filter(pk=OuterRef("livelihood_zone_baseline_id"))
            .values("baseline_average_household_size")
        )
        activity_df = pd.DataFrame(
            queryset.filter(
                # The LivelihoodActivitySummaryViewSet only aggregates Baseline-level LivelihoodActivities.
                wealth_group__community__isnull=True,
            )
            .annotate(
                livelihood_zone=F("livelihood_zone_baseline__livelihood_zone__code"),
                livelihood_zone_baseline_name=F("livelihood_zone_baseline__name_en"),
                reference_year_end_date=F("livelihood_zone_baseline__reference_year_end_date"),
                product=F("livelihood_strategy__product__cpc"),
                wealth_group_category=F("wealth_group__wealth_group_category__code"),
                wealth_group_category_ordering=F("wealth_group__wealth_group_category__ordering"),
                percentage_of_households=F("wealth_group__percentage_of_households"),
                average_household_size=F("wealth_group__average_household_size"),
                percentage_of_population=Subquery(percentage_of_population, output_field=FloatField()),
                baseline_average_household_size=Subquery(baseline_average_household_size, output_field=FloatField()),
                total_income_as_percentage_kcals=ExpressionWrapper(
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
                    ),
                    output_field=FloatField(),
                ),
                total_income_as_cash=ExpressionWrapper(
                    # Calories from Food Purchase aren't included in total income.
                    # Cash Income is included and is counted as the percentage of
                    # the cost of 100% kcals that it could buy. If we also
                    # included the Food Purchase kcals we would be double-counting.
                    (
                        Case(
                            When(strategy_type=Value(LivelihoodStrategyType.FOOD_PURCHASE), then=0.0),
                            default=Coalesce(F("percentage_kcals"), 0.0),
                        )
                        * F("wealth_group__average_household_size")
                        * F("wealth_group__livelihood_zone_baseline___annual_kcals_cost")
                    )
                    + Coalesce(F("income"), 0.0),
                    output_field=FloatField(),
                ),
            )
            .values()
        )
        activity_df["livelihood_zone_baseline"] = activity_df["livelihood_zone_baseline_id"]
        activity_df["reference_year_end_date"] = activity_df["reference_year_end_date"].apply(lambda x: x.isoformat())
        return activity_df

    @classmethod
    def _get_expected(
        cls,
        full_df: pd.DataFrame,
        fields: list,
        slice_condition: pd.Series | None = None,
        filter_condition: pd.Series | None = None,
    ) -> pd.DataFrame:
        """
        Calculate expected aggregates using all wealth groups as the weighting basis.
        """
        df = full_df.copy() if filter_condition is None else full_df.loc[filter_condition].copy()
        if slice_condition is not None:
            df = df.loc[slice_condition].copy()
        # If the response is summarizing across multiple wealth groups then simply summing the indicators is not
        # correct because it doesn't account for differences in the `percentage_of_households` in each wealth group.
        # For example, the BO Wealth Group may receive income from Livestock Production while other Wealth Groups do
        # not. But assuming that the average household receives 25% of the BO Livestock Production income is not
        # accurate if the BO wealth group only make up a small percentage of the total households.
        if (
            "wealth_group_category" not in fields
            and full_df.groupby(fields + ["wealth_group_category"]).ngroups > full_df.groupby(fields).ngroups
        ):
            # Exclude P-FHH households from the baseline-level summary because their data is a subset of the data for
            # the P wealth group and we don't want to double-count.
            full_df = full_df[full_df["wealth_group_category"] != "P-FHH"].copy()
            df = df[df["wealth_group_category"] != "P-FHH"].copy()
            # Make sure baseline and wealth group are included in the groups, preserving the existin order.
            wealth_group_fields = list(dict.fromkeys([*fields, "livelihood_zone_baseline", "wealth_group_category"]))
            df = (
                df.groupby(wealth_group_fields)
                .agg(
                    kcals_consumed=("kcals_consumed", "sum"),
                    income=("income", "sum"),
                    expenditure=("expenditure", "sum"),
                    percentage_kcals=("percentage_kcals", "sum"),
                    total_income_as_percentage_kcals=("total_income_as_percentage_kcals", "sum"),
                    total_income_as_cash=("total_income_as_cash", "sum"),
                    percentage_of_households=("percentage_of_households", "first"),
                    percentage_of_population=("percentage_of_population", "first"),
                )
                .reset_index()
            )
            weights = (
                full_df.groupby(["livelihood_zone_baseline", "wealth_group_category"])
                .agg(
                    percentage_of_households=("percentage_of_households", "first"),
                    percentage_of_population=("percentage_of_population", "first"),
                )
                .reset_index()
            )
            weights["household_weight"] = weights["percentage_of_households"] / weights.groupby(
                "livelihood_zone_baseline"
            )["percentage_of_households"].transform("sum")
            weights["population_weight"] = weights["percentage_of_population"] / weights.groupby(
                "livelihood_zone_baseline"
            )["percentage_of_population"].transform("sum")
            df = df.merge(
                weights[
                    [
                        "livelihood_zone_baseline",
                        "wealth_group_category",
                        "household_weight",
                        "population_weight",
                    ]
                ],
                on=["livelihood_zone_baseline", "wealth_group_category"],
                how="left",
                validate="many_to_one",
            )
            for indicator in ("kcals_consumed", "income", "expenditure", "total_income_as_cash"):
                df[indicator] = df[indicator] * df["household_weight"]
            for indicator in ("percentage_kcals", "total_income_as_percentage_kcals"):
                df[indicator] = df[indicator] * df["population_weight"]

        expected = df.groupby(fields).agg(
            kcals_consumed=("kcals_consumed", "sum"),
            income=("income", "sum"),
            expenditure=("expenditure", "sum"),
            percentage_kcals=("percentage_kcals", "sum"),
            total_income_as_percentage_kcals=("total_income_as_percentage_kcals", "sum"),
            total_income_as_cash=("total_income_as_cash", "sum"),
        )
        return expected

    def _check_row_totals(self, row, expected_row, expect_slices: bool):
        """
        Check row-level aggregates and whether slice aggregates are present.
        """
        self.assertAlmostEqual(
            row["kcals_consumed_sum_row"], expected_row["kcals_consumed"], msg="Mismatch in kcals_consumed_sum_row"
        )
        self.assertAlmostEqual(row["income_sum_row"], expected_row["income"], msg="Mismatch in income_sum_row")
        self.assertAlmostEqual(
            row["expenditure_sum_row"], expected_row["expenditure"], msg="Mismatch in expenditure_sum_row"
        )
        self.assertAlmostEqual(
            row["percentage_kcals_sum_row"],
            expected_row["percentage_kcals"],
            msg="Mismatch in percentage_kcals_sum_row",
        )
        if row["total_income_as_percentage_kcals_row"]:
            # Don't test total income if we didn't create enough data to calculate it, such as the product categories.
            self.assertAlmostEqual(
                row["total_income_as_percentage_kcals_row"],
                expected_row["total_income_as_percentage_kcals"],
                msg="Mismatch in total_income_as_percentage_kcals_row",
            )
        if row["total_income_as_cash_row"]:
            # Don't test total income if we didn't create enough data to calculate it, such as the product categories.
            self.assertAlmostEqual(
                row["total_income_as_cash_row"],
                expected_row["total_income_as_cash"],
                msg="Mismatch in total_income_as_cash_row",
            )
        for field_name in (
            "kcals_consumed_sum_slice",
            "income_sum_slice",
            "expenditure_sum_slice",
            "kcals_consumed_sum_slice_percentage_of_row",
            "income_sum_slice_percentage_of_row",
            "expenditure_sum_slice_percentage_of_row",
        ):
            assertion = self.assertIn if expect_slices else self.assertNotIn
            assertion(field_name, row)

    def _check_row_against_expected_slices(self, row, fields, expected, expected_slice):
        expected_row = expected.loc[*[row[field] for field in fields]]
        try:
            expected_slice_row = expected_slice.loc[*[row[field] for field in fields]]
        except KeyError:
            expected_slice_row = {
                "kcals_consumed": 0,
                "income": 0,
                "expenditure": 0,
                "percentage_kcals": 0,
                "total_income_as_percentage_kcals": 0,
                "total_income_as_cash": 0,
            }
        self._check_row_totals(row, expected_row, expect_slices=True)
        self.assertAlmostEqual(
            row["kcals_consumed_sum_slice"],
            expected_slice_row["kcals_consumed"],
            msg="Mismatch in kcals_consumed_sum_slice",
        )
        self.assertAlmostEqual(
            row["income_sum_slice"], expected_slice_row["income"], msg="Mismatch in income_sum_slice"
        )
        self.assertAlmostEqual(
            row["expenditure_sum_slice"],
            expected_slice_row["expenditure"],
            msg="Mismatch in expenditure_sum_slice",
        )
        self.assertAlmostEqual(
            row["total_income_as_percentage_kcals_slice"],
            expected_slice_row["total_income_as_percentage_kcals"],
            msg="Mismatch in total_income_as_percentage_kcals_slice",
        )
        self.assertAlmostEqual(
            row["total_income_as_cash_slice"],
            expected_slice_row["total_income_as_cash"],
            msg="Mismatch in total_income_as_cash_slice",
        )
        if expected_row["kcals_consumed"] == 0:
            self.assertEqual(row["kcals_consumed_sum_slice_percentage_of_row"], 0)
        else:
            self.assertAlmostEqual(
                row["kcals_consumed_sum_slice_percentage_of_row"],
                (expected_slice_row["kcals_consumed"] / expected_row["kcals_consumed"]) * 100,
            )
        if expected_row["income"] == 0:
            self.assertEqual(row["income_sum_slice_percentage_of_row"], 0)
        else:
            self.assertAlmostEqual(
                row["income_sum_slice_percentage_of_row"],
                (expected_slice_row["income"] / expected_row["income"]) * 100,
            )
        if expected_row["expenditure"] == 0:
            self.assertEqual(row["expenditure_sum_slice_percentage_of_row"], 0)
        else:
            self.assertAlmostEqual(
                row["expenditure_sum_slice_percentage_of_row"],
                (expected_slice_row["expenditure"] / expected_row["expenditure"]) * 100,
            )

    def test_summary_contains_all_rows(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), len(self.activity_df))

    def test_summary_contains_all_fields(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertGreater(len(response.json()), 0)
        expected_fields = {
            "country",
            "source_organization_name",
            "livelihood_zone",
            "livelihood_zone_baseline_name",
            "reference_year_start_date",
            "reference_year_end_date",
            "valid_from_date",
            "valid_to_date",
            "primary_livelihood_system",
            "livelihood_zone_baseline_description",
            "product",
            "product_common_name",
            "season_name",
            "season_ordering",
            "additional_identifier",
            "strategy_type",
            "wealth_group_category",
            "wealth_group_category_name",
            "wealth_group_category_short_name",
            "wealth_group_category_ordering",
            "percentage_of_households",
            "percentage_of_population",
            "average_household_size",
            "currency",
            "population_source",
            "population_estimate",
            "scenario",
            "id",
            "season",
            "livelihood_strategy",
            "wealth_group",
            "livelihood_zone_baseline",
            "source_organization",
            "iso3166a2",
            "kcals_consumed_sum_row",
            "income_sum_row",
            "expenditure_sum_row",
            "percentage_kcals_sum_row",
            "total_income_as_percentage_kcals_row",
            "total_income_as_cash_row",
        }
        for field in expected_fields:
            self.assertIn(field, response.json()[0], f"Expected field '{field}' not found in response.")

    def test_summary_uses_filters(self):
        response = self.client.get(self.url, {"scenario": LivelihoodActivityScenario.BASELINE})
        self.assertLess(
            len(self.activity_df[self.activity_df["scenario"] == LivelihoodActivityScenario.BASELINE]),
            len(self.activity_df),
        )
        self.assertGreaterEqual(
            len(self.activity_df[self.activity_df["scenario"] == LivelihoodActivityScenario.BASELINE]), 1
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            len(response.json()),
            len(self.activity_df[self.activity_df["scenario"] == LivelihoodActivityScenario.BASELINE]),
        )

    def test_summary_returns_actual_percentage_kcals_for_wealth_groups(self):
        fields = ["livelihood_zone", "reference_year_end_date", "scenario", "wealth_group_category"]
        expected = self._get_expected(self.activity_df, fields)
        response = self.client.get(self.url, {"fields": ",".join(fields)})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), len(expected))
        for row in response.json():
            expected_row = expected.loc[*[row[field] for field in fields]]
            self._check_row_totals(row, expected_row, expect_slices=False)

    def test_summary_returns_row_aggregates_per_baseline_and_scenario(self):
        fields = ["livelihood_zone", "reference_year_end_date", "scenario"]
        expected = self._get_expected(self.activity_df, fields)
        response = self.client.get(self.url, {"fields": ",".join(fields)})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), len(expected))
        for row in response.json():
            expected_row = expected.loc[*[row[field] for field in fields]]
            self._check_row_totals(row, expected_row, expect_slices=False)

    def test_weighted_average_for_different_activity_counts(self):
        fields = ["livelihood_zone", "reference_year_end_date", "scenario"]
        baseline = LivelihoodZoneBaselineFactory()
        vp_wealth_group = BaselineWealthGroupFactory(
            livelihood_zone_baseline=baseline,
            wealth_group_category__code="VP",
            wealth_group_category__name_en="Very poor",
            percentage_of_households=0.25,
            average_household_size=5,
        )
        p_wealth_group = BaselineWealthGroupFactory(
            livelihood_zone_baseline=baseline,
            wealth_group_category__code="P",
            wealth_group_category__name_en="Poor",
            percentage_of_households=0.25,
            average_household_size=5,
        )
        CropProductionFactory(
            livelihood_zone_baseline=baseline,
            wealth_group=vp_wealth_group,
            scenario=LivelihoodActivityScenario.BASELINE,
            quantity_sold=10,
            price=10,
            livelihood_strategy__additional_identifier="VP activity",
        )
        for identifier in ("P activity one", "P activity two"):
            CropProductionFactory(
                livelihood_zone_baseline=baseline,
                wealth_group=p_wealth_group,
                scenario=LivelihoodActivityScenario.BASELINE,
                quantity_sold=10,
                price=10,
                livelihood_strategy__additional_identifier=identifier,
            )

        fields = ["livelihood_zone_baseline", "scenario"]
        activity_df = self._get_activity_df(LivelihoodActivity.objects.filter(livelihood_zone_baseline=baseline))
        expected = self._get_expected(activity_df, fields)
        # Confirm that _get_expected accounts for the different activity counts correctly
        # (100 * 0.25) + (100 * 0.25 + 100 * 0.25) / (0.25 + 0.25)
        self.assertEqual(expected.iloc[0]["income"], 150)
        response = self.client.get(
            self.url,
            {
                "fields": ",".join(fields),
                "livelihood_zone_baseline": baseline.pk,
                "scenario": LivelihoodActivityScenario.BASELINE,
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 1)
        row = response.json()[0]
        expected_row = expected.iloc[0]
        self._check_row_totals(row, expected_row, expect_slices=False)

    def test_weighted_average_for_wealth_group_specific_activities(self):
        """
        Verify group-specific activities are totalled correctly.
        """
        baseline = LivelihoodZoneBaselineFactory()
        vp_wealth_group = BaselineWealthGroupFactory(
            livelihood_zone_baseline=baseline,
            wealth_group_category__code="VP",
            wealth_group_category__name_en="Very poor",
            percentage_of_households=0.2,
            average_household_size=5,
        )
        p_wealth_group = BaselineWealthGroupFactory(
            livelihood_zone_baseline=baseline,
            wealth_group_category__code="P",
            wealth_group_category__name_en="Poor",
            percentage_of_households=0.4,
            average_household_size=5,
        )
        m_wealth_group = BaselineWealthGroupFactory(
            livelihood_zone_baseline=baseline,
            wealth_group_category__code="M",
            wealth_group_category__name_en="Middle",
            percentage_of_households=0.2,
            average_household_size=5,
        )
        for wealth_group, identifier in (
            (vp_wealth_group, "VP crop activity"),
            (p_wealth_group, "P crop activity"),
            (m_wealth_group, "M crop activity"),
        ):
            CropProductionFactory(
                livelihood_zone_baseline=baseline,
                wealth_group=wealth_group,
                scenario=LivelihoodActivityScenario.BASELINE,
                quantity_sold=10,
                price=10,
                livelihood_strategy__additional_identifier=identifier,
            )
        LivestockSaleFactory(
            livelihood_zone_baseline=baseline,
            wealth_group=m_wealth_group,
            scenario=LivelihoodActivityScenario.BASELINE,
            quantity_sold=1,
            price=150,
            livelihood_strategy__additional_identifier="M livestock sale activity",
        )

        fields = ["livelihood_zone_baseline", "scenario"]
        activity_df = self._get_activity_df(LivelihoodActivity.objects.filter(livelihood_zone_baseline=baseline))
        expected = self._get_expected(activity_df, fields)
        # (100 * 0.2 + 100 * 0.4 + (100 + 150) * 0.2) / (0.2 + 0.4 + 0.2)
        self.assertAlmostEqual(expected.iloc[0]["income"], 137.5)
        response = self.client.get(
            self.url,
            {
                "fields": ",".join(fields),
                "livelihood_zone_baseline": baseline.pk,
                "scenario": LivelihoodActivityScenario.BASELINE,
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 1)
        row = response.json()[0]
        expected_row = expected.iloc[0]
        self._check_row_totals(row, expected_row, expect_slices=False)

        # Slices should still use the baseline denominator, not the denominator
        # of the wealth groups with activities that match the slice.
        expected_slice = self._get_expected(
            activity_df,
            fields,
            activity_df["strategy_type"] == LivelihoodStrategyType.LIVESTOCK_SALE,
        )
        # 150 * 0.2 / (0.2 + 0.4 + 0.2)
        self.assertAlmostEqual(expected_slice.iloc[0]["income"], 37.5)
        response = self.client.get(
            self.url,
            {
                "fields": ",".join(fields),
                "livelihood_zone_baseline": baseline.pk,
                "scenario": LivelihoodActivityScenario.BASELINE,
                "slice_by_strategy_type": ["LivestockSale"],
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 1)
        row = response.json()[0]
        self._check_row_against_expected_slices(row, fields, expected, expected_slice)

        # Filtering by strategy_type should still use the baseline denominator, not the denominator
        # of the wealth groups with activities that match the strategy type.
        expected = self._get_expected(
            activity_df,
            fields,
            filter_condition=activity_df["strategy_type"] == LivelihoodStrategyType.LIVESTOCK_SALE,
        )
        # (150 * 0.2) / (0.2 + 0.4 + 0.2)
        self.assertAlmostEqual(expected.iloc[0]["income"], 37.5)
        response = self.client.get(
            self.url,
            {
                "fields": ",".join(fields),
                "livelihood_zone_baseline": baseline.pk,
                "scenario": LivelihoodActivityScenario.BASELINE,
                "strategy_type": ["LivestockSale"],
            },
        )
        self.assertEqual(response.status_code, 200)
        for row in response.json():
            expected_row = expected.loc[*[row[field] for field in fields]]
            self._check_row_totals(row, expected_row, expect_slices=False)

        # Grouping by strategy_type should still use the baseline denominator, not the denominator
        # of the wealth groups with activities that match the strategy type.
        fields = ["livelihood_zone_baseline", "scenario", "strategy_type"]
        expected = self._get_expected(activity_df, fields)
        # M is the only group selling livestock, but VP and P remain in the baseline denominator.
        # 150 * 0.2 / (0.2 + 0.4 + 0.2)
        self.assertAlmostEqual(
            expected.xs(LivelihoodStrategyType.LIVESTOCK_SALE, level="strategy_type").iloc[0]["income"], 37.5
        )
        response = self.client.get(
            self.url,
            {
                "fields": ",".join(fields),
                "livelihood_zone_baseline": baseline.pk,
                "scenario": LivelihoodActivityScenario.BASELINE,
            },
        )
        self.assertEqual(response.status_code, 200)
        for row in response.json():
            expected_row = expected.loc[*[row[field] for field in fields]]
            self._check_row_totals(row, expected_row, expect_slices=False)

    def test_summary_excludes_p_fhh(self):
        baseline = LivelihoodZoneBaselineFactory()
        vp_wealth_group = BaselineWealthGroupFactory(
            livelihood_zone_baseline=baseline,
            wealth_group_category__code="VP",
            percentage_of_households=0.2,
            average_household_size=5,
        )
        p_wealth_group = BaselineWealthGroupFactory(
            livelihood_zone_baseline=baseline,
            wealth_group_category__code="P",
            percentage_of_households=0.3,
            average_household_size=7,
        )
        p_fhh_wealth_group = BaselineWealthGroupFactory(
            livelihood_zone_baseline=baseline,
            wealth_group_category__code="P-FHH",
            wealth_group_category__name_en="Poor female-headed",
            wealth_group_category__ordering=3,
            percentage_of_households=0.1,
            average_household_size=6,
        )
        m_wealth_group = BaselineWealthGroupFactory(
            livelihood_zone_baseline=baseline,
            wealth_group_category__code="M",
            wealth_group_category__name_en="Middle",
            wealth_group_category__ordering=4,
            percentage_of_households=0.3,
            average_household_size=8,
        )
        CropProductionFactory(
            livelihood_zone_baseline=baseline,
            wealth_group=vp_wealth_group,
            scenario=LivelihoodActivityScenario.BASELINE,
            quantity_sold=5,
            price=8,
        )
        CropProductionFactory(
            livelihood_zone_baseline=baseline,
            wealth_group=p_wealth_group,
            scenario=LivelihoodActivityScenario.BASELINE,
            quantity_sold=10,
            price=10,
        )
        CropProductionFactory(
            livelihood_zone_baseline=baseline,
            wealth_group=p_fhh_wealth_group,
            scenario=LivelihoodActivityScenario.BASELINE,
            quantity_sold=8,
            price=9,
        )
        CropProductionFactory(
            livelihood_zone_baseline=baseline,
            wealth_group=m_wealth_group,
            scenario=LivelihoodActivityScenario.BASELINE,
            quantity_sold=15,
            price=10,
        )

        # Wealth group-level summary includes all wealth groups
        response = self.client.get(
            self.url,
            {
                "fields": "livelihood_zone_baseline,scenario,wealth_group_category",
                "livelihood_zone_baseline": baseline.pk,
                "scenario": LivelihoodActivityScenario.BASELINE,
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 4)
        data = {item["wealth_group_category"]: item for item in response.json()}
        self.assertEqual(data["VP"]["income_sum_row"], 40)
        self.assertEqual(data["P"]["income_sum_row"], 100)
        self.assertEqual(data["P-FHH"]["income_sum_row"], 72)

        # Wealth group-level summary without wealth_group_category includes all wealth groups
        response = self.client.get(
            self.url,
            {
                "fields": "livelihood_zone_baseline,scenario,wealth_group_category_name",
                "livelihood_zone_baseline": baseline.pk,
                "scenario": LivelihoodActivityScenario.BASELINE,
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 4)
        data = {item["wealth_group_category_name"]: item for item in response.json()}
        self.assertEqual(data["Very poor"]["income_sum_row"], 40)
        self.assertEqual(data["Poor"]["income_sum_row"], 100)
        self.assertEqual(data["Poor female-headed"]["income_sum_row"], 72)
        self.assertEqual(data["Middle"]["income_sum_row"], 150)

        # Filtered Wealth group-level summary includes requested wealth groups
        response = self.client.get(
            self.url,
            {
                "fields": "livelihood_zone_baseline,scenario,wealth_group_category",
                "livelihood_zone_baseline": baseline.pk,
                "scenario": LivelihoodActivityScenario.BASELINE,
                "wealth_group_category": ["P", "P-FHH"],
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 2)
        data = {item["wealth_group_category"]: item for item in response.json()}
        self.assertEqual(data["P"]["income_sum_row"], 100)
        self.assertEqual(data["P-FHH"]["income_sum_row"], 72)

        # Filtered single category Baseline group-level summary includes requested wealth group and unweighted activities
        response = self.client.get(
            self.url,
            {
                "fields": "livelihood_zone_baseline,scenario",
                "livelihood_zone_baseline": baseline.pk,
                "scenario": LivelihoodActivityScenario.BASELINE,
                "wealth_group_category": ["VP"],
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 1)
        self.assertEqual(response.json()[0]["income_sum_row"], 40)

        # Filtered single category plus P-FHH Baseline group-level summary includes requested wealth group only and unweighted activities
        response = self.client.get(
            self.url,
            {
                "fields": "livelihood_zone_baseline,scenario",
                "livelihood_zone_baseline": baseline.pk,
                "scenario": LivelihoodActivityScenario.BASELINE,
                "wealth_group_category": ["P", "P-FHH"],
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 1)
        self.assertEqual(response.json()[0]["income_sum_row"], 100)

        # Filtered multiple category Baseline group-level summary uses weighted activities
        response = self.client.get(
            self.url,
            {
                "fields": "livelihood_zone_baseline,scenario",
                "livelihood_zone_baseline": baseline.pk,
                "scenario": LivelihoodActivityScenario.BASELINE,
                "wealth_group_category": ["VP", "P"],
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 1)
        # The expected income sum for the combined wealth groups should reflect the weighted aggregation.
        # (40 * 0.2) + (100 * 0.3) / (0.2 + 0.3) = 8 + 30 / 0.5 = 38 / 0.5 = 76
        self.assertEqual(response.json()[0]["income_sum_row"], 76)

        # Unfiltered multiple category Baseline group-level summary uses weighted activities
        response = self.client.get(
            self.url,
            {
                "fields": "livelihood_zone_baseline,scenario",
                "livelihood_zone_baseline": baseline.pk,
                "scenario": LivelihoodActivityScenario.BASELINE,
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 1)
        # The expected income sum for the combined wealth groups should reflect the weighted aggregation.
        # (40 * 0.2) + (100 * 0.3) + (150 * 0.3) / (0.2 + 0.3 + 0.3) = 8 + 30 + 45 / 0.8 = 83 / 0.8 = 103.75
        self.assertEqual(response.json()[0]["income_sum_row"], 103.75)

    def test_summary_treats_food_purchase_kcals_as_zero_in_total_income_aggregates(self):
        food_purchase = FoodPurchaseFactory(
            livelihood_zone_baseline=self.wealth_group.livelihood_zone_baseline,
            wealth_group=self.wealth_group,
            scenario=LivelihoodActivityScenario.BASELINE,
            livelihood_strategy__product__cpc="R01122",
        )

        response = self.client.get(
            self.url,
            {
                "fields": "livelihood_zone_baseline,scenario",
                "livelihood_zone_baseline": self.wealth_group.livelihood_zone_baseline.pk,
                "scenario": LivelihoodActivityScenario.BASELINE,
                "strategy_type": LivelihoodStrategyType.FOOD_PURCHASE,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 1)
        row = response.json()[0]
        self.assertEqual(row["livelihood_zone_baseline"], food_purchase.livelihood_zone_baseline_id)
        self.assertEqual(row["scenario"], food_purchase.scenario)
        self.assertEqual(row["total_income_as_cash_row"], 0, row)
        self.assertEqual(row["total_income_as_percentage_kcals_row"], 0, row)

    def test_summary_supports_product_slices(self):
        fields = ["livelihood_zone_baseline", "scenario"]
        expected = self._get_expected(self.activity_df, fields)
        expected_slice = self._get_expected(self.activity_df, fields, self.activity_df["product"] == "R01122")
        response = self.client.get(self.url, {"fields": ",".join(fields), "slice_by_product": "R01122"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), len(expected))
        for row in response.json():
            with self.subTest(row=row):
                self._check_row_against_expected_slices(row, fields, expected, expected_slice)

    def test_summary_supports_multiple_product_slices(self):
        fields = ["livelihood_zone_baseline", "scenario"]
        expected = self._get_expected(self.activity_df, fields)
        expected_slice = self._get_expected(
            self.activity_df,
            fields,
            self.activity_df["product"].isin(["R01122", "R01520"]),
        )
        response = self.client.get(self.url, {"fields": ",".join(fields), "slice_by_product": ["R01122", "R01520"]})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), len(expected))
        for row in response.json():
            with self.subTest(row=row):
                self._check_row_against_expected_slices(row, fields, expected, expected_slice)

    def test_summary_supports_strategy_type_slices(self):
        fields = ["livelihood_zone_baseline", "scenario"]
        expected = self._get_expected(self.activity_df, fields)
        expected_slice = self._get_expected(
            self.activity_df,
            fields,
            self.activity_df["strategy_type"] == "CropProduction",
        )
        response = self.client.get(self.url, {"fields": ",".join(fields), "slice_by_strategy_type": "CropProduction"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), len(expected))
        for row in response.json():
            with self.subTest(row=row):
                self._check_row_against_expected_slices(row, fields, expected, expected_slice)

    def test_summary_supports_multiple_strategy_type_slices(self):
        fields = ["livelihood_zone_baseline", "scenario"]
        expected = self._get_expected(self.activity_df, fields)
        expected_slice = self._get_expected(
            self.activity_df,
            fields,
            self.activity_df["strategy_type"].isin(["CropProduction", "OtherCashIncome"]),
        )
        response = self.client.get(
            self.url, {"fields": ",".join(fields), "slice_by_strategy_type": ["CropProduction", "OtherCashIncome"]}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), len(expected))
        for row in response.json():
            with self.subTest(row=row):
                self._check_row_against_expected_slices(row, fields, expected, expected_slice)

    def test_ordering(self):
        fields = ["wealth_group_category_ordering", "strategy_type", "reference_year_end_date"]
        expected = (
            self.activity_df.groupby(fields)
            .size()
            .reset_index()[fields]
            .sort_values(
                by=["wealth_group_category_ordering", "strategy_type", "reference_year_end_date"],
                ascending=[True, True, False],
            )
            .to_dict("records")
        )
        response = self.client.get(
            self.url,
            {
                "fields": ",".join(fields),
                "ordering": "wealth_group_category_ordering,strategy_type,-reference_year_end_date",
            },
        )
        self.assertEqual(response.status_code, 200)
        response_rows = [{field: row[field] for field in fields} for row in response.json()]
        self.assertEqual(response_rows, expected)

    def test_summary_supports_combined_product_and_strategy_type_slices(self):
        fields = ["livelihood_zone_baseline", "scenario"]
        expected = self._get_expected(self.activity_df, fields)
        expected_slice = self._get_expected(
            self.activity_df,
            fields,
            (self.activity_df["product"] == "R01122") & (self.activity_df["strategy_type"] == "CropProduction"),
        )
        response = self.client.get(
            self.url,
            {"fields": ",".join(fields), "slice_by_product": "R01122", "slice_by_strategy_type": "CropProduction"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), len(expected))
        for row in response.json():
            with self.subTest(row=row):
                self._check_row_against_expected_slices(row, fields, expected, expected_slice)

    def test_summary_supports_multiple_combined_product_and_strategy_type_slices(self):
        fields = ["livelihood_zone_baseline", "scenario"]
        expected = self._get_expected(self.activity_df, fields)
        expected_slice = self._get_expected(
            self.activity_df,
            fields,
            (self.activity_df["product"].isin(["R01122", "L02111"]))
            & (self.activity_df["strategy_type"].isin(["CropProduction", "LivestockSale"])),
        )
        response = self.client.get(
            self.url,
            {
                "fields": ",".join(fields),
                "slice_by_product": ["R01122", "L02111"],
                "slice_by_strategy_type": ["CropProduction", "LivestockSale"],
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), len(expected))
        for row in response.json():
            with self.subTest(row=row):
                self._check_row_against_expected_slices(row, fields, expected, expected_slice)

    def test_min_max_row_filter(self):
        fields = ["livelihood_zone_baseline", "scenario", "wealth_group_category"]
        expected = self._get_expected(self.activity_df, fields)
        target_row = expected[expected["kcals_consumed"] > 0].sample(n=1).iloc[0]
        min_value = target_row["kcals_consumed"] - 1
        max_value = target_row["kcals_consumed"] + 1
        matched_rows = expected[
            (expected["kcals_consumed"] >= min_value) & (expected["kcals_consumed"] <= max_value)
        ].reset_index()
        response = self.client.get(
            self.url,
            {
                "fields": ",".join(fields),
                "min_kcals_consumed_sum_row": min_value,
                "max_kcals_consumed_sum_row": max_value,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), len(matched_rows))
        for row in response.json():
            self.assertIn(row["livelihood_zone_baseline"], list(matched_rows["livelihood_zone_baseline"]))
            self.assertIn(row["scenario"], list(matched_rows["scenario"]))
            self.assertIn(row["kcals_consumed_sum_row"], list(matched_rows["kcals_consumed"]))

    def test_min_max_slice_filter(self):
        fields = ["livelihood_zone_baseline", "scenario", "wealth_group_category"]
        expected_slice = self._get_expected(
            self.activity_df,
            fields,
            (self.activity_df["product"] == "R01122") & (self.activity_df["strategy_type"] == "CropProduction"),
        )
        target_row = expected_slice[expected_slice["income"] > 0].sample(n=1).iloc[0]
        min_value = target_row["income"] - 1
        max_value = target_row["income"] + 1
        matched_rows = expected_slice[
            (expected_slice["income"] >= min_value) & (expected_slice["income"] <= max_value)
        ].reset_index()
        response = self.client.get(
            self.url,
            {
                "fields": ",".join(fields),
                "slice_by_product": "R01122",
                "slice_by_strategy_type": "CropProduction",
                "min_income_sum_slice": min_value,
                "max_income_sum_slice": max_value,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), len(matched_rows))
        for row in response.json():
            self.assertIn(row["livelihood_zone_baseline"], list(matched_rows["livelihood_zone_baseline"]))
            self.assertIn(row["scenario"], list(matched_rows["scenario"]))
            self.assertIn(row["income_sum_slice"], list(matched_rows["income"]))

    def test_min_only_slice_filter(self):
        fields = ["livelihood_zone_baseline", "scenario", "wealth_group_category"]
        expected_slice = self._get_expected(
            self.activity_df,
            fields,
            (self.activity_df["product"] == "R01122") & (self.activity_df["strategy_type"] == "CropProduction"),
        )
        target_row = expected_slice[expected_slice["income"] > 0].sample(n=1).iloc[0]
        min_value = target_row["income"] - 1
        matched_rows = expected_slice[(expected_slice["income"] >= min_value)].reset_index()
        response = self.client.get(
            self.url,
            {
                "fields": ",".join(fields),
                "slice_by_product": "R01122",
                "slice_by_strategy_type": "CropProduction",
                "min_income_sum_slice": min_value,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), len(matched_rows))
        for row in response.json():
            self.assertIn(row["livelihood_zone_baseline"], list(matched_rows["livelihood_zone_baseline"]))
            self.assertIn(row["scenario"], list(matched_rows["scenario"]))
            self.assertIn(row["income_sum_slice"], list(matched_rows["income"]))

    def test_min_max_percentage_filter(self):
        fields = ["livelihood_zone_baseline", "scenario", "wealth_group_category"]
        expected = self._get_expected(self.activity_df, fields)
        expected_slice = self._get_expected(
            self.activity_df,
            fields,
            (self.activity_df["product"] == "R01122") & (self.activity_df["strategy_type"] == "CropProduction"),
        )
        expected_slice["total_income"] = expected.loc[expected_slice.index]["income"]
        expected_slice["percentage_income"] = (
            expected_slice["income"] / expected.loc[expected_slice.index]["income"] * 100
        )
        target_row = expected_slice[expected_slice["percentage_income"] > 0].sample(n=1).iloc[0]
        min_value = target_row["percentage_income"] - 1
        max_value = target_row["percentage_income"] + 1
        matched_rows = expected_slice[
            (expected_slice["percentage_income"] >= min_value) & (expected_slice["percentage_income"] <= max_value)
        ].reset_index()
        response = self.client.get(
            self.url,
            {
                "fields": ",".join(fields),
                "slice_by_product": "R01122",
                "slice_by_strategy_type": "CropProduction",
                "min_income_sum_slice_percentage_of_row": min_value,
                "max_income_sum_slice_percentage_of_row": max_value,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), len(matched_rows))
        for row in response.json():
            self.assertIn(row["livelihood_zone_baseline"], list(matched_rows["livelihood_zone_baseline"]))
            self.assertIn(row["scenario"], list(matched_rows["scenario"]))
            self.assertIn(row["income_sum_slice"], list(matched_rows["income"]))
            self.assertIn(row["income_sum_row"], list(matched_rows["total_income"]))

    def test_incorrect_use_of_slice_filters_is_ignored(self):
        response = self.client.get(
            self.url,
            {
                "fields": "livelihood_zone_baseline,scenario",
                "min_income_sum_slice_percentage_of_row": 50,
            },
        )
        self.assertEqual(response.status_code, 200)

    def test_slices_require_matching_product_and_strategy(self):
        response = self.client.get(
            self.url,
            {
                "fields": "livelihood_zone_baseline,scenario",
                "slice_by_product": "R01122",
                "slice_by_strategy_type": "OtherCashIncome",
            },
        )
        self.assertEqual(response.status_code, 200)
        for row in response.json():
            self.assertEqual(row["kcals_consumed_sum_slice"], 0)
            self.assertEqual(row["kcals_consumed_sum_slice_percentage_of_row"], 0)
            self.assertEqual(row["income_sum_slice"], 0)
            self.assertEqual(row["income_sum_slice_percentage_of_row"], 0)
            self.assertEqual(row["expenditure_sum_slice"], 0)
            self.assertEqual(row["expenditure_sum_slice_percentage_of_row"], 0)

    def test_baseline_explorer_example(self):
        response = self.client.get(
            self.url,
            {
                "fields": "livelihood_zone_baseline,livelihood_zone_baseline_name,livelihood_zone,wealth_group_category,country",
                "min_kcals_consumed_sum_slice_percentage_of_row": 1,
                "slice_by_product": "R01122",
            },
        )
        self.assertEqual(response.status_code, 200)


class SeasonalActivityViewSetTestCase(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.num_records = 5
        cls.data = [SeasonalActivityFactory() for _ in range(cls.num_records)]
        cls.data[0].is_key = True
        cls.data[0].save()
        cls.user = User.objects.create_superuser("test", "test@test.com", "password")

    def setUp(self):
        self.url = reverse("seasonalactivity-list")
        self.url_get = lambda n: reverse("seasonalactivity-detail", args=(self.data[n].pk,))

    def test_get_record(self):
        response = self.client.get(self.url_get(0))
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.json(), dict)
        expected_fields = (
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
        )
        self.assertCountEqual(
            response.json().keys(),
            expected_fields,
            f"SeasonalActivity: Fields expected: {expected_fields}. Fields found: {response.json().keys()}.",
        )

    def test_patch_requires_authentication(self):
        logging.disable(logging.CRITICAL)
        response = self.client.patch(self.url_get(0), {"created": self.data[1].created})
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 403)

    def test_delete_requires_authentication(self):
        logging.disable(logging.CRITICAL)
        response = self.client.delete(self.url_get(0))
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 403)

    def test_list_returns_all_records(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), self.num_records)

    def test_list_returns_filtered_data(self):
        response = self.client.get(
            self.url,
            {
                "livelihood_zone_baseline": self.data[0].livelihood_zone_baseline.pk,
                "seasonal_activity_type": self.data[0].seasonal_activity_type.pk,
                "product": self.data[0].product.pk,
                "is_key": self.data[0].is_key,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 1)

    def test_filter_by_is_key(self):
        response = self.client.get(self.url, {"is_key": True})
        self.assertEqual(response.status_code, 200)
        self.assertEqual([result["id"] for result in response.json()], [self.data[0].id])

        response = self.client.get(self.url, {"is_key": False})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), self.num_records - 1)

    def test_create_defaults_is_key_from_seasonal_activity_type(self):
        self.client.force_login(self.user)
        seasonal_activity_type = SeasonalActivityTypeFactory(code="KEYSACREATE", is_key=True)

        response = self.client.post(
            self.url,
            {
                "livelihood_zone_baseline": self.data[0].livelihood_zone_baseline_id,
                "seasonal_activity_type": seasonal_activity_type.pk,
                "product": self.data[0].product_id,
                "additional_identifier": "defaulted key activity",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 201)
        self.assertTrue(response.json()["is_key"])

    def test_create_can_override_seasonal_activity_type_is_key_default(self):
        self.client.force_login(self.user)
        seasonal_activity_type = SeasonalActivityTypeFactory(code="KEYSAOVERRIDE", is_key=True)

        response = self.client.post(
            self.url,
            {
                "livelihood_zone_baseline": self.data[0].livelihood_zone_baseline_id,
                "seasonal_activity_type": seasonal_activity_type.pk,
                "product": self.data[0].product_id,
                "additional_identifier": "overridden key activity",
                "is_key": False,
            },
            format="json",
        )

        self.assertEqual(response.status_code, 201)
        self.assertFalse(response.json()["is_key"])

    def test_json(self):
        response = self.client.get(self.url, {"format": "json"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), self.num_records)

    def test_csv(self):
        response = self.client.get(self.url, {"format": "csv"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"][:8], "text/csv")
        try:
            content = "".join([s.decode("utf-8") for s in response.streaming_content])
        except AttributeError:
            content = response.content.decode("utf-8")
        df = pd.read_csv(StringIO(content)).fillna("")
        self.assertEqual(len(df), self.num_records)

    def test_html(self):
        response = self.client.get(self.url, {"format": "html"})
        self.assertEqual(response.status_code, 200)
        try:
            content = "".join([s.decode("utf-8") for s in response.streaming_content])
        except AttributeError:
            content = response.content
        df = pd.read_html(content)[0].fillna("")
        self.assertEqual(len(df), self.num_records + 1)


class SeasonalActivityOccurrenceViewSetTestCase(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.num_records = 5
        cls.data = [SeasonalActivityOccurrenceFactory() for _ in range(cls.num_records)]
        cls.data[0].seasonal_activity.is_key = True
        cls.data[0].seasonal_activity.save()
        cls.user = User.objects.create_superuser("test", "test@test.com", "password")

    def setUp(self):
        self.url = reverse("seasonalactivityoccurrence-list")
        self.url_get = lambda n: reverse("seasonalactivityoccurrence-detail", args=(self.data[n].pk,))

    def test_get_record(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url_get(0))
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.json(), dict)
        expected_fields = (
            "id",
            "source_organization",
            "source_organization_name",
            "livelihood_zone_baseline",
            "livelihood_zone_baseline_label",
            "livelihood_zone",
            "livelihood_zone_name",
            "livelihood_zone_country",
            "livelihood_zone_country_name",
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
            "is_key",
            "community",
            "community_name",
            "community_full_name",
            "start",
            "end",
            "seasonal_activity_label",
            "start_date",
            "end_date",
        )
        self.assertCountEqual(
            response.json().keys(),
            expected_fields,
            "SeasonalActivityOccurrence: "
            f"Fields expected: {expected_fields}. "
            f"Fields found: {response.json().keys()}.",
        )

    def test_patch_requires_authentication(self):
        logging.disable(logging.CRITICAL)
        response = self.client.patch(self.url_get(0), {"created": self.data[1].created})
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 403)

    def test_delete_requires_authentication(self):
        logging.disable(logging.CRITICAL)
        response = self.client.delete(self.url_get(0))
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 403)

    def test_patch(self):
        self.client.force_login(self.user)
        new_value = self.client.get(self.url_get(1)).json()["start"]
        logging.disable(logging.CRITICAL)
        response = self.client.patch(self.url_get(0), {"start": new_value})
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 200)
        response = self.client.get(self.url_get(0))
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.json(), dict)
        self.assertIn("start", response.json())
        self.assertEqual(response.json()["start"], new_value)

    def test_list_returns_all_records(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), self.num_records)

    def test_list_returns_filtered_data(self):
        self.client.force_login(self.user)
        response = self.client.get(
            self.url,
            {
                "id": self.data[0].id,
                "start": self.data[0].start,
                "end": self.data[0].end,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 1)

    def test_filter_by_is_key(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"is_key": True})
        self.assertEqual(response.status_code, 200)
        self.assertEqual([result["id"] for result in response.json()], [self.data[0].id])

        response = self.client.get(self.url, {"is_key": False})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), self.num_records - 1)

    def test_json(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"format": "json"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), self.num_records)

    def test_csv(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"format": "csv"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"][:8], "text/csv")
        try:
            content = "".join([s.decode("utf-8") for s in response.streaming_content])
        except AttributeError:
            content = response.content.decode("utf-8")
        df = pd.read_csv(StringIO(content)).fillna("")
        self.assertEqual(len(df), self.num_records)

    def test_html(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"format": "html"})
        self.assertEqual(response.status_code, 200)
        try:
            content = "".join([s.decode("utf-8") for s in response.streaming_content])
        except AttributeError:
            content = response.content
        df = pd.read_html(content)[0].fillna("")
        self.assertEqual(len(df), self.num_records + 1)


class BaselineSeasonalActivityOccurrenceViewSetTestCase(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.num_records = 2
        cls.baseline_occurrences = [SeasonalActivityOccurrenceFactory(community=None) for _ in range(cls.num_records)]
        cls.baseline_occurrences[0].seasonal_activity.is_key = True
        cls.baseline_occurrences[0].seasonal_activity.save()
        cls.community_occurrence = SeasonalActivityOccurrenceFactory()
        cls.user = User.objects.create_superuser("test", "test@test.com", "password")

    def setUp(self):
        self.url = reverse("baselineseasonalactivityoccurrence-list")
        self.url_get = lambda n: reverse(
            "baselineseasonalactivityoccurrence-detail",
            args=(self.baseline_occurrences[n].pk,),
        )

    def test_get_record(self):
        response = self.client.get(self.url_get(0))
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.json(), dict)
        expected_fields = (
            "id",
            "source_organization",
            "source_organization_name",
            "livelihood_zone_baseline",
            "livelihood_zone_baseline_label",
            "livelihood_zone",
            "livelihood_zone_name",
            "livelihood_zone_country",
            "livelihood_zone_country_name",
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
            "is_key",
            "start",
            "end",
            "seasonal_activity_label",
            "start_date",
            "end_date",
        )
        self.assertCountEqual(response.json().keys(), expected_fields)

    def test_list_returns_only_baseline_occurrences(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        results = response.json()
        returned_ids = {result["id"] for result in results}

        self.assertEqual(returned_ids, {occurrence.id for occurrence in self.baseline_occurrences})
        self.assertNotIn(self.community_occurrence.id, returned_ids)

    def test_list_returns_filtered_data(self):
        occurrence = self.baseline_occurrences[0]
        response = self.client.get(
            self.url,
            {
                "seasonal_activity": occurrence.seasonal_activity_id,
                "livelihood_zone_baseline": occurrence.livelihood_zone_baseline_id,
                "start": occurrence.start,
                "end": occurrence.end,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual([result["id"] for result in response.json()], [occurrence.id])

    def test_filter_by_is_key(self):
        response = self.client.get(self.url, {"is_key": True})
        self.assertEqual(response.status_code, 200)
        self.assertEqual([result["id"] for result in response.json()], [self.baseline_occurrences[0].id])

        response = self.client.get(self.url, {"is_key": False})
        self.assertEqual(response.status_code, 200)
        self.assertEqual([result["id"] for result in response.json()], [self.baseline_occurrences[1].id])


class CommunityCropProductionViewSetTestCase(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.num_records = 5
        cls.data = [CommunityCropProductionFactory() for _ in range(cls.num_records)]
        cls.user = User.objects.create_superuser("test", "test@test.com", "password")

    def setUp(self):
        self.url = reverse("communitycropproduction-list")
        self.url_get = lambda n: reverse("communitycropproduction-detail", args=(self.data[n].pk,))

    def test_get_record(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url_get(0))
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.json(), dict)
        expected_fields = (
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
        )
        self.assertCountEqual(
            response.json().keys(),
            expected_fields,
            "CommunityCropProduction: "
            f"Fields expected: {expected_fields}. "
            f"Fields found: {response.json().keys()}.",
        )

    def test_patch_requires_authentication(self):
        logging.disable(logging.CRITICAL)
        response = self.client.patch(self.url_get(0), {"created": self.data[1].created})
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 403)

    def test_delete_requires_authentication(self):
        logging.disable(logging.CRITICAL)
        response = self.client.delete(self.url_get(0))
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 403)

    def test_patch(self):
        self.client.force_login(self.user)
        new_value = self.client.get(self.url_get(1)).json()["crop_purpose"]
        logging.disable(logging.CRITICAL)
        response = self.client.patch(self.url_get(0), {"crop_purpose": new_value})
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 200)
        response = self.client.get(self.url_get(0))
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.json(), dict)
        self.assertIn("crop_purpose", response.json())
        self.assertEqual(response.json()["crop_purpose"], new_value)

    def test_list_returns_all_records(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), self.num_records)

    def test_list_returns_filtered_data(self):
        self.client.force_login(self.user)
        response = self.client.get(
            self.url,
            {
                "id": self.data[0].id,
                "yield_with_inputs": self.data[0].yield_with_inputs,
                "yield_without_inputs": self.data[0].yield_without_inputs,
                "seed_requirement": self.data[0].seed_requirement,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 1)

    def test_search(self):
        self.client.force_login(self.user)
        response = self.client.get(
            self.url,
            {
                "search": self.data[0].crop_purpose,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertGreater(len(response.json()), 0)
        self.assertLess(len(response.json()), self.num_records)
        response = self.client.get(
            self.url,
            {
                "search": self.data[0].crop_purpose + "xyz",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 0)

    def test_json(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"format": "json"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), self.num_records)

    def test_csv(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"format": "csv"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"][:8], "text/csv")
        try:
            content = "".join([s.decode("utf-8") for s in response.streaming_content])
        except AttributeError:
            content = response.content.decode("utf-8")
        df = pd.read_csv(StringIO(content)).fillna("")
        self.assertEqual(len(df), self.num_records)

    def test_html(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"format": "html"})
        self.assertEqual(response.status_code, 200)
        try:
            content = "".join([s.decode("utf-8") for s in response.streaming_content])
        except AttributeError:
            content = response.content
        df = pd.read_html(content)[0].fillna("")
        self.assertEqual(len(df), self.num_records + 1)


class CommunityLivestockViewSetTestCase(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.num_records = 5
        cls.data = [CommunityLivestockFactory() for _ in range(cls.num_records)]
        cls.user = User.objects.create_superuser("test", "test@test.com", "password")

    def setUp(self):
        self.url = reverse("communitylivestock-list")
        self.url_get = lambda n: reverse("communitylivestock-detail", args=(self.data[n].pk,))

    def test_get_record(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url_get(0))
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.json(), dict)
        expected_fields = (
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
        )
        self.assertCountEqual(
            response.json().keys(),
            expected_fields,
            f"CommunityLivestock: Fields expected: {expected_fields}. Fields found: {response.json().keys()}.",
        )

    def test_patch_requires_authentication(self):
        logging.disable(logging.CRITICAL)
        response = self.client.patch(self.url_get(0), {"created": self.data[1].created})
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 403)

    def test_delete_requires_authentication(self):
        logging.disable(logging.CRITICAL)
        response = self.client.delete(self.url_get(0))
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 403)

    def test_patch(self):
        self.client.force_login(self.user)
        new_value = self.client.get(self.url_get(1)).json()["birth_interval"]
        logging.disable(logging.CRITICAL)
        response = self.client.patch(self.url_get(0), {"birth_interval": new_value})
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 200)
        response = self.client.get(self.url_get(0))
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.json(), dict)
        self.assertIn("birth_interval", response.json())
        self.assertEqual(response.json()["birth_interval"], new_value)

    def test_list_returns_all_records(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), self.num_records)

    def test_list_returns_filtered_data(self):
        self.client.force_login(self.user)
        response = self.client.get(
            self.url,
            {
                "id": self.data[0].id,
                "birth_interval": self.data[0].birth_interval,
                "wet_season_lactation_period": self.data[0].wet_season_lactation_period,
                "wet_season_milk_production": self.data[0].wet_season_milk_production,
                "dry_season_lactation_period": self.data[0].dry_season_lactation_period,
                "dry_season_milk_production": self.data[0].dry_season_milk_production,
                "age_at_sale": self.data[0].age_at_sale,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 1)

    def test_json(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"format": "json"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), self.num_records)

    def test_csv(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"format": "csv"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"][:8], "text/csv")
        try:
            content = "".join([s.decode("utf-8") for s in response.streaming_content])
        except AttributeError:
            content = response.content.decode("utf-8")
        df = pd.read_csv(StringIO(content)).fillna("")
        self.assertEqual(len(df), self.num_records)

    def test_html(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"format": "html"})
        self.assertEqual(response.status_code, 200)
        try:
            content = "".join([s.decode("utf-8") for s in response.streaming_content])
        except AttributeError:
            content = response.content
        df = pd.read_html(content)[0].fillna("")
        self.assertEqual(len(df), self.num_records + 1)


class MarketPriceViewSetTestCase(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.num_records = 5
        cls.data = [MarketPriceFactory() for _ in range(cls.num_records)]
        cls.user = User.objects.create_superuser("test", "test@test.com", "password")

    def setUp(self):
        self.url = reverse("marketprice-list")
        self.url_get = lambda n: reverse("marketprice-detail", args=(self.data[n].pk,))

    def test_get_record(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url_get(0))
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.json(), dict)
        expected_fields = (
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
        )
        self.assertCountEqual(
            response.json().keys(),
            expected_fields,
            f"MarketPrice: Fields expected: {expected_fields}. Fields found: {response.json().keys()}.",
        )

    def test_patch_requires_authentication(self):
        logging.disable(logging.CRITICAL)
        response = self.client.patch(self.url_get(0), {"created": self.data[1].created})
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 403)

    def test_delete_requires_authentication(self):
        logging.disable(logging.CRITICAL)
        response = self.client.delete(self.url_get(0))
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 403)

    def test_patch(self):
        self.client.force_login(self.user)
        new_value = self.client.get(self.url_get(1)).json()["description"]
        logging.disable(logging.CRITICAL)
        response = self.client.patch(self.url_get(0), {"description": new_value})
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 200)
        response = self.client.get(self.url_get(0))
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.json(), dict)
        self.assertIn("description", response.json())
        self.assertEqual(response.json()["description"], new_value)

    def test_list_returns_all_records(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), self.num_records)

    def test_list_returns_filtered_data(self):
        self.client.force_login(self.user)
        response = self.client.get(
            self.url,
            {
                "id": self.data[0].id,
                "description": self.data[0].description,
                "low_price_start": self.data[0].low_price_start,
                "low_price_end": self.data[0].low_price_end,
                "low_price": self.data[0].low_price,
                "high_price_start": self.data[0].high_price_start,
                "high_price_end": self.data[0].high_price_end,
                "high_price": self.data[0].high_price,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 1)

    def test_search(self):
        self.client.force_login(self.user)
        response = self.client.get(
            self.url,
            {
                "search": self.data[0].description,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertGreater(len(response.json()), 0)
        self.assertLess(len(response.json()), self.num_records)
        response = self.client.get(
            self.url,
            {
                "search": self.data[0].description + "xyz",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 0)

    def test_json(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"format": "json"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), self.num_records)

    def test_csv(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"format": "csv"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"][:8], "text/csv")
        try:
            content = "".join([s.decode("utf-8") for s in response.streaming_content])
        except AttributeError:
            content = response.content.decode("utf-8")
        df = pd.read_csv(StringIO(content)).fillna("")
        self.assertEqual(len(df), self.num_records)

    def test_html(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"format": "html"})
        self.assertEqual(response.status_code, 200)
        try:
            content = "".join([s.decode("utf-8") for s in response.streaming_content])
        except AttributeError:
            content = response.content
        df = pd.read_html(content)[0].fillna("")
        self.assertEqual(len(df), self.num_records + 1)


class SeasonalProductionPerformanceViewSetTestCase(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.num_records = 5
        cls.data = [SeasonalProductionPerformanceFactory() for _ in range(cls.num_records)]
        cls.user = User.objects.create_superuser("test", "test@test.com", "password")

    def setUp(self):
        self.url = reverse("seasonalproductionperformance-list")
        self.url_get = lambda n: reverse("seasonalproductionperformance-detail", args=(self.data[n].pk,))

    def test_get_record(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url_get(0))
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.json(), dict)
        expected_fields = (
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
        )
        self.assertCountEqual(
            response.json().keys(),
            expected_fields,
            "SeasonalProductionPerformance: "
            f"Fields expected: {expected_fields}. "
            f"Fields found: {response.json().keys()}.",
        )

    def test_patch_requires_authentication(self):
        logging.disable(logging.CRITICAL)
        response = self.client.patch(self.url_get(0), {"created": self.data[1].created})
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 403)

    def test_delete_requires_authentication(self):
        logging.disable(logging.CRITICAL)
        response = self.client.delete(self.url_get(0))
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 403)

    def test_patch(self):
        self.client.force_login(self.user)
        new_value = self.client.get(self.url_get(1)).json()["performance_year_start_date"]
        logging.disable(logging.CRITICAL)
        response = self.client.patch(self.url_get(0), {"performance_year_start_date": new_value})
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 200)
        response = self.client.get(self.url_get(0))
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.json(), dict)
        self.assertIn("performance_year_start_date", response.json())
        self.assertEqual(response.json()["performance_year_start_date"], new_value)

    def test_list_returns_all_records(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), self.num_records)

    def test_list_returns_filtered_data(self):
        self.client.force_login(self.user)
        response = self.client.get(
            self.url,
            {"id": self.data[0].id, "seasonal_performance": self.data[0].seasonal_performance},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 1)

    def test_filter_by_seasonal_performance(self):
        self.client.force_login(self.user)
        response = self.client.get(
            self.url,
            {
                "seasonal_performance": self.data[0].seasonal_performance,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 1)
        self.assertEqual(response.json()[0]["seasonal_performance"], int(self.data[0].seasonal_performance))

    def test_json(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"format": "json"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), self.num_records)

    def test_csv(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"format": "csv"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"][:8], "text/csv")
        try:
            content = "".join([s.decode("utf-8") for s in response.streaming_content])
        except AttributeError:
            content = response.content.decode("utf-8")
        df = pd.read_csv(StringIO(content)).fillna("")
        self.assertEqual(len(df), self.num_records)

    def test_html(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"format": "html"})
        self.assertEqual(response.status_code, 200)
        try:
            content = "".join([s.decode("utf-8") for s in response.streaming_content])
        except AttributeError:
            content = response.content
        df = pd.read_html(content)[0].fillna("")
        self.assertEqual(len(df), self.num_records + 1)


class HazardViewSetTestCase(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.num_records = 5
        cls.data = [HazardFactory() for _ in range(cls.num_records)]
        cls.user = User.objects.create_superuser("test", "test@test.com", "password")

    def setUp(self):
        self.url = reverse("hazard-list")
        self.url_get = lambda n: reverse("hazard-detail", args=(self.data[n].pk,))

    def test_get_record(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url_get(0))
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.json(), dict)
        expected_fields = (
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
        )
        self.assertCountEqual(
            response.json().keys(),
            expected_fields,
            f"Hazard: Fields expected: {expected_fields}. Fields found: {response.json().keys()}.",
        )

    def test_patch_requires_authentication(self):
        logging.disable(logging.CRITICAL)
        response = self.client.patch(self.url_get(0), {"created": self.data[1].created})
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 403)

    def test_delete_requires_authentication(self):
        logging.disable(logging.CRITICAL)
        response = self.client.delete(self.url_get(0))
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 403)

    def test_patch(self):
        self.client.force_login(self.user)
        new_value = self.client.get(self.url_get(1)).json()["chronic_or_periodic"]
        logging.disable(logging.CRITICAL)
        response = self.client.patch(self.url_get(0), {"chronic_or_periodic": new_value})
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 200)
        response = self.client.get(self.url_get(0))
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.json(), dict)
        self.assertIn("chronic_or_periodic", response.json())
        self.assertEqual(response.json()["chronic_or_periodic"], new_value)

    def test_list_returns_all_records(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), self.num_records)

    def test_list_returns_filtered_data(self):
        self.client.force_login(self.user)
        response = self.client.get(
            self.url,
            {
                "id": self.data[0].id,
                "description": self.data[0].description,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 1)

    def test_search(self):
        self.client.force_login(self.user)
        response = self.client.get(
            self.url,
            {
                "search": self.data[0].chronic_or_periodic,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertGreater(len(response.json()), 0)
        self.assertLess(len(response.json()), self.num_records)
        response = self.client.get(
            self.url,
            {
                "search": self.data[0].chronic_or_periodic + "xyz",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 0)

    def test_json(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"format": "json"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), self.num_records)

    def test_csv(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"format": "csv"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"][:8], "text/csv")
        try:
            content = "".join([s.decode("utf-8") for s in response.streaming_content])
        except AttributeError:
            content = response.content.decode("utf-8")
        df = pd.read_csv(StringIO(content)).fillna("")
        self.assertEqual(len(df), self.num_records)

    def test_html(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"format": "html"})
        self.assertEqual(response.status_code, 200)
        try:
            content = "".join([s.decode("utf-8") for s in response.streaming_content])
        except AttributeError:
            content = response.content
        df = pd.read_html(content)[0].fillna("")
        self.assertEqual(len(df), self.num_records + 1)


class EventViewSetTestCase(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.num_records = 5
        cls.data = [EventFactory() for _ in range(cls.num_records)]
        cls.user = User.objects.create_superuser("test", "test@test.com", "password")

    def setUp(self):
        self.url = reverse("event-list")
        self.url_get = lambda n: reverse("event-detail", args=(self.data[n].pk,))

    def test_get_record(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url_get(0))
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.json(), dict)
        expected_fields = (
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
        )
        self.assertCountEqual(
            response.json().keys(),
            expected_fields,
            f"Event: Fields expected: {expected_fields}. Fields found: {response.json().keys()}.",
        )

    def test_patch_requires_authentication(self):
        logging.disable(logging.CRITICAL)
        response = self.client.patch(self.url_get(0), {"created": self.data[1].created})
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 403)

    def test_delete_requires_authentication(self):
        logging.disable(logging.CRITICAL)
        response = self.client.delete(self.url_get(0))
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 403)

    def test_patch(self):
        self.client.force_login(self.user)
        new_value = self.client.get(self.url_get(1)).json()["event_year_start_date"]
        logging.disable(logging.CRITICAL)
        response = self.client.patch(self.url_get(0), {"event_year_start_date": new_value})
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 200)
        response = self.client.get(self.url_get(0))
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.json(), dict)
        self.assertIn("event_year_start_date", response.json())
        self.assertEqual(response.json()["event_year_start_date"], new_value)

    def test_list_returns_all_records(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), self.num_records)

    def test_list_returns_filtered_data(self):
        self.client.force_login(self.user)
        response = self.client.get(
            self.url,
            {
                "id": self.data[0].id,
                "description": self.data[0].description,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 1)

    def test_search(self):
        self.client.force_login(self.user)
        response = self.client.get(
            self.url,
            {
                "search": self.data[0].description,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertGreater(len(response.json()), 0)
        self.assertLess(len(response.json()), self.num_records)
        response = self.client.get(
            self.url,
            {
                "search": self.data[0].description + "xyz",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 0)

    def test_json(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"format": "json"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), self.num_records)

    def test_csv(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"format": "csv"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"][:8], "text/csv")
        try:
            content = "".join([s.decode("utf-8") for s in response.streaming_content])
        except AttributeError:
            content = response.content.decode("utf-8")
        df = pd.read_csv(StringIO(content)).fillna("")
        self.assertEqual(len(df), self.num_records)

    def test_html(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"format": "html"})
        self.assertEqual(response.status_code, 200)
        try:
            content = "".join([s.decode("utf-8") for s in response.streaming_content])
        except AttributeError:
            content = response.content
        df = pd.read_html(content)[0].fillna("")
        self.assertEqual(len(df), self.num_records + 1)


class ExpandabilityFactorViewSetTestCase(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.num_records = 5
        cls.data = [ExpandabilityFactorFactory() for _ in range(cls.num_records)]
        cls.user = User.objects.create_superuser("test", "test@test.com", "password")

    def setUp(self):
        self.url = reverse("expandabilityfactor-list")
        self.url_get = lambda n: reverse("expandabilityfactor-detail", args=(self.data[n].pk,))

    def test_get_record(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url_get(0))
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.json(), dict)
        expected_fields = (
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
            "wealth_group",
            "wealth_group_label",
            "wealth_group_category",
            "wealth_group_category_name",
            "wealth_group_category_short_name",
            "wealth_group_category_description",
            "wealth_group_percentage_of_households",
            "wealth_group_average_household_size",
            "percentage_produced",
            "percentage_sold",
            "percentage_other_uses",
            "percentage_expenditure",
            "percentage_consumed",
            "percentage_income",
            "remark",
        )
        self.assertCountEqual(
            response.json().keys(),
            expected_fields,
            f"ExpandabilityFactor: Fields expected: {expected_fields}. Fields found: {response.json().keys()}.",
        )

    def test_patch_requires_authentication(self):
        logging.disable(logging.CRITICAL)
        response = self.client.patch(self.url_get(0), {"remark": self.data[1].remark})
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 403)

    def test_delete_requires_authentication(self):
        logging.disable(logging.CRITICAL)
        response = self.client.delete(self.url_get(0))
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 403)

    def test_patch(self):
        self.client.force_login(self.user)
        new_value = self.client.get(self.url_get(1)).json()["percentage_produced"]
        logging.disable(logging.CRITICAL)
        response = self.client.patch(self.url_get(0), {"percentage_produced": new_value})
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 200)
        response = self.client.get(self.url_get(0))
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.json(), dict)
        self.assertIn("percentage_produced", response.json())
        self.assertEqual(response.json()["percentage_produced"], new_value)

    def test_list_returns_all_records(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), self.num_records)

    def test_list_returns_filtered_data(self):
        self.client.force_login(self.user)
        response = self.client.get(
            self.url,
            {
                "id": self.data[0].id,
                "percentage_produced": self.data[0].percentage_produced,
                "percentage_sold": self.data[0].percentage_sold,
                "percentage_other_uses": self.data[0].percentage_other_uses,
                "percentage_consumed": self.data[0].percentage_consumed,
                "percentage_income": self.data[0].percentage_income,
                "percentage_expenditure": self.data[0].percentage_expenditure,
                "remark": self.data[0].remark,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 1)

    def test_search(self):
        self.client.force_login(self.user)
        response = self.client.get(
            self.url,
            {
                "search": self.data[0].remark,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertGreater(len(response.json()), 0)
        self.assertLess(len(response.json()), self.num_records)
        response = self.client.get(
            self.url,
            {
                "search": self.data[0].remark + "xyz",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 0)

    def test_json(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"format": "json"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), self.num_records)

    def test_csv(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"format": "csv"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"][:8], "text/csv")
        try:
            content = "".join([s.decode("utf-8") for s in response.streaming_content])
        except AttributeError:
            content = response.content.decode("utf-8")
        df = pd.read_csv(StringIO(content)).fillna("")
        self.assertEqual(len(df), self.num_records)

    def test_html(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"format": "html"})
        self.assertEqual(response.status_code, 200)
        try:
            content = "".join([s.decode("utf-8") for s in response.streaming_content])
        except AttributeError:
            content = response.content
        df = pd.read_html(content)[0].fillna("")
        self.assertEqual(len(df), self.num_records + 1)


class CopingStrategyViewSetTestCase(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.num_records = 5
        cls.data = [CopingStrategyFactory() for _ in range(cls.num_records)]
        cls.user = User.objects.create_superuser("test", "test@test.com", "password")

    def setUp(self):
        self.url = reverse("copingstrategy-list")
        self.url_get = lambda n: reverse("copingstrategy-detail", args=(self.data[n].pk,))

    def test_get_record(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url_get(0))
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.json(), dict)
        expected_fields = (
            "id",
            "community",
            "community_name",
            "leaders",
            "wealth_group",
            "wealth_group_label",
            "wealth_group_category",
            "wealth_group_category_name",
            "wealth_group_category_short_name",
            "wealth_group_category_description",
            "wealth_group_percentage_of_households",
            "wealth_group_average_household_size",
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
            "strategy",
            "strategy_label",
            "by_value",
        )
        self.assertCountEqual(
            response.json().keys(),
            expected_fields,
            f"CopingStrategy: Fields expected: {expected_fields}. Fields found: {response.json().keys()}.",
        )

    def test_patch_requires_authentication(self):
        logging.disable(logging.CRITICAL)
        response = self.client.patch(self.url_get(0), {"leaders": self.data[1].leaders})
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 403)

    def test_delete_requires_authentication(self):
        logging.disable(logging.CRITICAL)
        response = self.client.delete(self.url_get(0))
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 403)

    def test_patch(self):
        self.client.force_login(self.user)
        new_value = self.client.get(self.url_get(1)).json()["leaders"]
        logging.disable(logging.CRITICAL)
        response = self.client.patch(self.url_get(0), {"leaders": new_value})
        logging.disable(logging.NOTSET)
        self.assertEqual(response.status_code, 200)
        response = self.client.get(self.url_get(0))
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.json(), dict)
        self.assertIn("leaders", response.json())
        self.assertEqual(response.json()["leaders"], new_value)

    def test_list_returns_all_records(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), self.num_records)

    def test_list_returns_filtered_data(self):
        self.client.force_login(self.user)
        response = self.client.get(
            self.url,
            {
                "id": self.data[0].id,
                "leaders": self.data[0].leaders,
                "by_value": self.data[0].by_value,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 1)

    def test_search(self):
        self.client.force_login(self.user)
        response = self.client.get(
            self.url,
            {
                "search": self.data[0].leaders,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertGreater(len(response.json()), 0)
        self.assertLess(len(response.json()), self.num_records)
        response = self.client.get(
            self.url,
            {
                "search": self.data[0].leaders + "xyz",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 0)

    def test_json(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"format": "json"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), self.num_records)

    def test_csv(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"format": "csv"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"][:8], "text/csv")
        try:
            content = "".join([s.decode("utf-8") for s in response.streaming_content])
        except AttributeError:
            content = response.content.decode("utf-8")
        df = pd.read_csv(StringIO(content)).fillna("")
        self.assertEqual(len(df), self.num_records)

    def test_html(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url, {"format": "html"})
        self.assertEqual(response.status_code, 200)
        try:
            content = "".join([s.decode("utf-8") for s in response.streaming_content])
        except AttributeError:
            content = response.content
        df = pd.read_html(content)[0].fillna("")
        self.assertEqual(len(df), self.num_records + 1)


# The CI settings use a DummyCache, so tests of the server cache need a real one
LOCMEM_CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "baseline-tests"}}


class VisibleBaselineViewSetTestCase(APITestCase):
    """
    Test that the API hides unpublished Livelihood Zone Baselines and their related data from users without access.
    """

    @classmethod
    def setUpTestData(cls):
        """
        Create a published and an unpublished baseline with related data, and users with different access.
        """
        cls.published_baseline = LivelihoodZoneBaselineFactory()
        cls.unpublished_baseline = LivelihoodZoneBaselineFactory(publication_date=None)
        for baseline in [cls.published_baseline, cls.unpublished_baseline]:
            # Also creates a Community, Wealth Group and Livelihood Strategy for each baseline
            WealthGroupCharacteristicValueFactory(wealth_group__livelihood_zone_baseline=baseline)
            KeyParameterFactory(livelihood_strategy__livelihood_zone_baseline=baseline)
            CommunityCropProductionFactory(community__livelihood_zone_baseline=baseline)
        cls.unpublished_baseline.source_organization.preview_groups.add(GroupFactory())
        cls.preview_user = UserFactory(is_superuser=False, is_staff=False)
        cls.preview_user.groups.add(*cls.unpublished_baseline.source_organization.preview_groups.all())
        cls.other_user = UserFactory(is_superuser=False, is_staff=False)
        cls.superuser = UserFactory(is_superuser=True)
        cls.all_ids = {cls.published_baseline.pk, cls.unpublished_baseline.pk}
        cls.visible_ids = {
            AnonymousUser(): {cls.published_baseline.pk},
            cls.other_user: {cls.published_baseline.pk},
            cls.preview_user: cls.all_ids,
            cls.superuser: cls.all_ids,
        }
        cls.url = reverse("livelihoodzonebaseline-list")

    def get_baseline_ids(self, viewset_class, user) -> set[int]:
        """
        Return the ids of the baselines that the rows in the viewset queryset belong to.
        """
        request = Request(APIRequestFactory().get("/"))
        request.user = user
        viewset = viewset_class(request=request, args=(), kwargs={}, format_kwarg=None, action="list")
        lookup = viewset.baseline_lookup
        path = lookup if lookup == "pk" else f"{lookup}__pk"
        return set(viewset.get_queryset().values_list(path, flat=True))

    def get_response_ids(self, user, url=None, **params) -> set[int]:
        """
        Return the ids of the baselines in the baseline list response for the user.
        """
        self.client.logout()
        if user.is_authenticated:
            self.client.force_login(user)
        response = self.client.get(url or self.url, params)
        self.assertEqual(response.status_code, 200)
        return {baseline["id"] for baseline in response.json()}

    def test_api_only_returns_published_baselines_and_their_previews(self):
        """
        Every endpoint only returns data from published baselines and those the user can preview.
        """
        baseline_viewsets = [
            viewset
            for _, viewset, _ in router.registry
            if viewset.queryset is not None
            and viewset.queryset.model._meta.app_label == "baseline"
            and viewset.queryset.model not in (SourceOrganization, LivelihoodZone)
        ]
        for viewset in baseline_viewsets:
            self.assertTrue(issubclass(viewset, VisibleBaselineMixin), viewset.__name__)
            superuser_ids = self.get_baseline_ids(viewset, self.superuser)
            if viewset.queryset.model in (LivelihoodZoneBaseline, WealthGroup, KeyParameter):
                self.assertEqual(superuser_ids, self.all_ids, viewset.__name__)
            for user, visible_ids in self.visible_ids.items():
                with self.subTest(viewset=viewset.__name__, user=str(user)):
                    self.assertEqual(self.get_baseline_ids(viewset, user), superuser_ids & visible_ids)

        # The faceted search used by the Explorer only returns the baselines the user may see
        search_url = reverse("livelihood-zone-baseline-faceted-search")
        search_term = self.unpublished_baseline.livelihood_zone.code
        for user, visible_ids in self.visible_ids.items():
            with self.subTest(search_user=str(user)):
                self.client.logout()
                if user.is_authenticated:
                    self.client.force_login(user)
                results = self.client.get(search_url, {"search": search_term}).json()
                found_ids = {
                    baseline["id"]
                    for category in results.values()
                    for result in category
                    for baseline in result["livelihood_zone_baselines"]
                }
                self.assertEqual(found_ids, {self.unpublished_baseline.pk} & visible_ids)

    @override_settings(CACHES=LOCMEM_CACHES)
    def test_baseline_list_cache_is_only_shared_by_users_who_see_published_baselines(self):
        """
        The cached baseline list is never served to users who can preview baselines, or filled from their results, and
        it is replaced as soon as the list of published baselines changes.
        """
        cache.clear()
        published_ids = {self.published_baseline.pk}
        self.assertEqual(self.get_response_ids(AnonymousUser()), published_ids)
        self.assertEqual(self.get_response_ids(self.preview_user), self.all_ids)
        self.assertEqual(self.get_response_ids(AnonymousUser()), published_ids)
        self.assertEqual(self.get_response_ids(self.other_user), published_ids)

        # The anonymous response comes from the server cache, so it doesn't show an update that bypasses `modified`
        LivelihoodZoneBaseline.objects.filter(pk=self.published_baseline.pk).update(population_source="Not cached")
        self.client.logout()
        response = self.client.get(self.url)
        self.assertNotContains(response, "Not cached")

        # Publishing a baseline doesn't modify it, but it changes the ETag, so the cached response isn't served
        today = datetime.datetime.now(datetime.timezone.utc).date()
        LivelihoodZoneBaseline.objects.filter(pk=self.unpublished_baseline.pk).update(publication_date=today)
        response = self.client.get(self.url, HTTP_IF_NONE_MATCH=response.headers["ETag"])
        self.assertContains(response, "Not cached")
        self.assertEqual({baseline["id"] for baseline in response.json()}, self.all_ids)
        # The new response replaced the old one in the cache, rather than being added to it
        self.assertEqual(sum("livelihoodzonebaseline-list" in key for key in cache._cache), 1)

    @override_settings(CACHES=LOCMEM_CACHES)
    def test_responses_that_depend_on_the_user_are_not_cached(self):
        """
        Responses for users who can preview baselines, and browsable API pages, which show the user's name, are never
        cached on the server.
        """
        cache.clear()
        for user, response_format in [(self.preview_user, "json"), (self.other_user, "api")]:
            with self.subTest(user=str(user), format=response_format):
                self.client.force_login(user)
                self.client.get(self.url, {"format": response_format})
                # An update that bypasses `modified`, which a response from the server cache wouldn't show
                population_source = f"Updated for the {response_format} format"
                LivelihoodZoneBaseline.objects.filter(pk=self.published_baseline.pk).update(
                    population_source=population_source
                )
                self.assertContains(self.client.get(self.url, {"format": response_format}), population_source)
        # Another user doesn't get the other user's browsable API page
        self.client.logout()
        self.assertNotContains(self.client.get(self.url, {"format": "api"}), self.other_user.username)

    def test_etag_identifies_the_response(self):
        """
        Requests that get different responses get different ETags, a change that only other users can see doesn't
        change the ETag, and a 304 response has the same Cache-Control header as a 200 response, as RFC 9110 requires.
        """
        self.client.logout()
        response = self.client.get(self.url)
        etag = response.headers["ETag"]
        not_modified = self.client.get(self.url, HTTP_IF_NONE_MATCH=etag)
        self.assertEqual(not_modified.status_code, 304)
        self.assertEqual(not_modified.headers["Cache-Control"], response.headers["Cache-Control"])
        self.assertEqual(set(response.headers["Cache-Control"].split(", ")), {"no-cache", "private"})
        # The CSV renderer adds no-cache without removing private
        response = self.client.get(self.url, {"format": "csv"})
        self.assertEqual(set(response.headers["Cache-Control"].split(", ")), {"no-cache", "private"})

        # A different language, format, query or release, or a user who can preview baselines, gets a different ETag
        variants = [
            ({}, {"HTTP_ACCEPT_LANGUAGE": "fr"}),
            ({}, {"HTTP_ACCEPT": "application/geo+json"}),
            ({"search": self.published_baseline.livelihood_zone.code}, {}),
        ]
        for params, headers in variants:
            with self.subTest(params=params, headers=headers):
                response = self.client.get(self.url, params, HTTP_IF_NONE_MATCH=etag, **headers)
                self.assertEqual(response.status_code, 200)
        with self.settings(APP_VERSION="next-release"):
            self.assertEqual(self.client.get(self.url, HTTP_IF_NONE_MATCH=etag).status_code, 200)
        self.client.force_login(self.preview_user)
        self.assertEqual(self.client.get(self.url, HTTP_IF_NONE_MATCH=etag).status_code, 200)
        self.client.logout()

        # The browsable API page shows the user's name, so its ETag also depends on the user
        api_etag = self.client.get(self.url, {"format": "api"}).headers["ETag"]
        self.client.force_login(self.other_user)
        self.assertEqual(self.client.get(self.url, {"format": "api"}, HTTP_IF_NONE_MATCH=api_etag).status_code, 200)
        self.client.logout()

        # Saving an unpublished baseline doesn't change the list that anonymous users see
        self.unpublished_baseline.save()
        self.assertEqual(self.client.get(self.url, HTTP_IF_NONE_MATCH=etag).status_code, 304)

        # Renaming the Livelihood Zone of a published baseline does, although it doesn't modify the baseline
        livelihood_zone = self.published_baseline.livelihood_zone
        livelihood_zone.name_en = "Renamed Livelihood Zone"
        livelihood_zone.save()
        self.assertContains(self.client.get(self.url, HTTP_IF_NONE_MATCH=etag), "Renamed Livelihood Zone")

    def test_files_are_only_served_to_users_who_may_see_their_baseline(self):
        """
        BSS files follow their baseline's visibility, and files that no baseline references count as unpublished.
        """
        orphan_name = default_storage.save("livelihoodzonebaseline/bss/replaced.xlsx", ContentFile(b"replaced"))
        files = [
            (self.published_baseline.bss.url, {self.published_baseline.pk}, False),
            (self.unpublished_baseline.bss.url, {self.unpublished_baseline.pk}, True),
            (default_storage.url(orphan_name), set(), True),
        ]
        for user, visible_ids in self.visible_ids.items():
            for url, baseline_ids, private in files:
                with self.subTest(user=str(user), url=url):
                    self.client.logout()
                    if user.is_authenticated:
                        self.client.force_login(user)
                    if baseline_ids & visible_ids or user == self.superuser:
                        response = self.client.get(url)
                        self.assertEqual(response.status_code, 200)
                        # Read the file, so that the test client closes it
                        response.getvalue()
                        self.assertEqual("private" in response.headers.get("Cache-Control", ""), private)
                    else:
                        # Capture the expected "Not Found" warning, so that the test output stays clean
                        with self.assertLogs("django.request", level="WARNING"):
                            response = self.client.get(url)
                        self.assertEqual(response.status_code, 404)
