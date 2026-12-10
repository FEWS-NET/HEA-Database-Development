import importlib
import json

from rest_framework.reverse import reverse
from rest_framework.test import APITestCase

from common.tests.factories import CountryFactory, UserFactory
from metadata.models import (
    HazardCategory,
    LivelihoodSystem,
    SeasonalActivityType,
    WealthCharacteristic,
    WealthGroupCategory,
)

from .factories import (
    HazardCategoryFactory,
    LivelihoodSystemFactory,
    SeasonalActivityTypeFactory,
    SeasonFactory,
    WealthCharacteristicFactory,
    WealthGroupCategoryFactory,
)


class ReferenceDataViewSetTestCase(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.livelihoodsystem1 = LivelihoodSystemFactory()
        cls.livelihoodsystem2 = LivelihoodSystemFactory()
        cls.livelihoodsystem3 = LivelihoodSystemFactory()

        cls.hazardcategory1 = HazardCategoryFactory()
        cls.hazardcategory2 = HazardCategoryFactory()

        cls.WealthGroupCategory1 = WealthGroupCategoryFactory()
        cls.WealthGroupCategory2 = WealthGroupCategoryFactory()
        cls.WealthGroupCategory3 = WealthGroupCategoryFactory()

        cls.seasonalactivitytype1 = SeasonalActivityTypeFactory()
        cls.seasonalactivitytype2 = SeasonalActivityTypeFactory()

        cls.wealthcharacteristic1 = WealthCharacteristicFactory()
        cls.wealthcharacteristic2 = WealthCharacteristicFactory()
        cls.wealthcharacteristic3 = WealthCharacteristicFactory()

    def setUp(self) -> None:
        self.livelihoodsystem_url = reverse("livelihoodsystem-list")
        self.hazardcategory_url = reverse("hazardcategory-list")
        self.wealthgroupcategory_url = reverse("wealthgroupcategory-list")
        self.seasonalactivitytype_url = reverse("seasonalactivitytype-list")
        self.wealthcharacteristic_url = reverse("wealthcharacteristic-list")

    def test_list_returns_all_records(self):
        # LivelihoodSystem
        response = self.client.get(self.livelihoodsystem_url)
        self.assertEqual(response.status_code, 200)
        result = json.loads(response.content.decode("utf-8"))
        self.assertEqual(len(result), 3)

        # HazardCategory
        response = self.client.get(self.hazardcategory_url)
        self.assertEqual(response.status_code, 200)
        result = json.loads(response.content.decode("utf-8"))
        self.assertEqual(len(result), 2)

        # WealthGroupCategory
        response = self.client.get(self.wealthgroupcategory_url)
        self.assertEqual(response.status_code, 200)
        result = json.loads(response.content.decode("utf-8"))
        self.assertEqual(len(result), 3)

        # SeasonalActivityType
        response = self.client.get(self.seasonalactivitytype_url)
        self.assertEqual(response.status_code, 200)
        result = json.loads(response.content.decode("utf-8"))
        self.assertEqual(len(result), 2)

        # WealthCharacteristic
        response = self.client.get(self.wealthcharacteristic_url)
        self.assertEqual(response.status_code, 200)
        result = json.loads(response.content.decode("utf-8"))
        self.assertEqual(len(result), 3)

    def _test_search_by_code(self, model_cls):
        # Test search by code for each model
        url = reverse(f"{model_cls._meta.model_name}-list")
        # Sort queryset, so that test results are deterministic and don't depend on random ordering of query results.
        # WealthGroupCategoryFactory has single character codes, eg, P, which intermittently match other instances.
        # Likewise "Poor" matches "Very Poor". Max code is "VP" so shouldn't match other instances or fields, and
        # because the test is now deterministic, this will reliably fail if a factory change breaks this assumption.
        sought_instance = model_cls.objects.order_by("-code").first()
        response = self.client.get(url, {"search": sought_instance.code})
        self.assertEqual(response.status_code, 200)
        result = response.json()
        self.assertEqual(len(result), 1, f"Code {sought_instance.code}")
        self.assertEqual(sought_instance.code, result[0]["code"])

    def _test_search_by_name(self, model_cls):
        # Test search by name for each model
        url = reverse(f"{model_cls._meta.model_name}-list")
        sought_instance = model_cls.objects.order_by("-code").first()
        response = self.client.get(url, {"search": sought_instance.name_pt})
        self.assertEqual(response.status_code, 200)
        result = response.json()
        self.assertEqual(len(result), 1)
        self.assertEqual(sought_instance.code, result[0]["code"])

    def _test_filter_by_name(self, model_cls):
        # Test filter by name for each model
        url = reverse(f"{model_cls._meta.model_name}-list")
        sought_instance = model_cls.objects.order_by("-code").first()
        response = self.client.get(url, {"name_pt": sought_instance.name_pt})
        self.assertEqual(response.status_code, 200)
        result = response.json()
        self.assertEqual(len(result), 1)
        self.assertEqual(sought_instance.code, result[0]["code"])

    def test_search_and_filter(self):
        models_to_test = [
            LivelihoodSystem,
            HazardCategory,
            WealthGroupCategory,
            SeasonalActivityType,
            WealthCharacteristic,
        ]

        for model_cls in models_to_test:
            with self.subTest(model=model_cls):
                self._test_search_by_code(model_cls)
                self._test_search_by_name(model_cls)
                self._test_filter_by_name(model_cls)

    def test_seasonalactivitytype_filter_by_activity_category(self):
        response = self.client.get(
            self.seasonalactivitytype_url, {"activity_category": self.seasonalactivitytype1.activity_category}
        )
        self.assertEqual(response.status_code, 200)
        result = json.loads(response.content.decode("utf-8"))
        self.assertEqual(len(result), 1)
        self.assertEqual(self.seasonalactivitytype1.code, result[0]["code"])

    def test_seasonalactivitytype_filter_by_has_product(self):
        response = self.client.get(
            self.seasonalactivitytype_url, {"has_product": self.seasonalactivitytype1.has_product}
        )
        self.assertEqual(response.status_code, 200)
        result = json.loads(response.content.decode("utf-8"))
        self.assertTrue(all(item["has_product"] == self.seasonalactivitytype1.has_product for item in result))

    def test_seasonalactivitytype_filter_by_is_key(self):
        self.seasonalactivitytype1.is_key = True
        self.seasonalactivitytype1.save()
        response = self.client.get(self.seasonalactivitytype_url, {"is_key": True})
        self.assertEqual(response.status_code, 200)
        result = json.loads(response.content.decode("utf-8"))
        self.assertEqual([item["code"] for item in result], [self.seasonalactivitytype1.code])

    def test_short_name_defaults_to_name_and_is_serialized(self):
        # short_name is a required translated field that defaults to name until it is curated.
        instance = LivelihoodSystemFactory(name_en="A Very Long Livelihood System Name")
        self.assertEqual(instance.short_name_en, instance.name_en)

        response = self.client.get(f"{self.livelihoodsystem_url}{instance.code}/")
        self.assertEqual(response.status_code, 200)
        result = response.json()
        self.assertEqual(result["short_name"], instance.name_en)

        instance = HazardCategoryFactory()
        instance.short_name_en = "ZzzUniqueShortName"
        instance.save()

        response = self.client.get(self.hazardcategory_url, {"search": "ZzzUniqueShortName"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual([item["code"] for item in response.json()], [instance.code])

        response = self.client.get(self.hazardcategory_url, {"short_name_en": "zzzuniqueshortname"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual([item["code"] for item in response.json()], [instance.code])

    def test_wealthcharacteristic_filter_by_variable_type(self):
        response = self.client.get(
            self.wealthcharacteristic_url, {"variable_type": self.wealthcharacteristic1.variable_type}
        )
        self.assertEqual(response.status_code, 200)
        result = json.loads(response.content.decode("utf-8"))
        self.assertEqual(len(result), 1)
        self.assertEqual(self.wealthcharacteristic1.code, result[0]["code"])


class SeasonViewSetTestCase(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.season1 = SeasonFactory()
        cls.season2 = SeasonFactory()
        cls.season3 = SeasonFactory(start=200, end=260)

    def setUp(self) -> None:
        self.url = reverse("season-list")

    def test_season_list_returns_all_records(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        result = json.loads(response.content.decode("utf-8"))
        self.assertEqual(len(result), 3)

    def test_season_filter_by_country(self):
        response = self.client.get(self.url, {"country": self.season1.country.iso3166a2})
        self.assertEqual(response.status_code, 200)
        result = json.loads(response.content.decode("utf-8"))
        self.assertEqual(len(result), 1)
        self.assertEqual(self.season1.name, result[0]["name"])

    def test_season_search_by_name(self):
        response = self.client.get(self.url, {"search": self.season1.name})
        self.assertEqual(response.status_code, 200)
        result = json.loads(response.content.decode("utf-8"))
        self.assertEqual(len(result), 1)
        self.assertEqual(self.season1.name, result[0]["name"])

    def test_season_filter_by_season_type(self):
        response = self.client.get(self.url, {"season_type": self.season3.season_type})
        self.assertEqual(response.status_code, 200)
        result = json.loads(response.content.decode("utf-8"))
        self.assertEqual(len(result), 1)
        self.assertEqual(self.season3.name, result[0]["name"])

    def test_start_month_and_end_month_fields(self):
        response = self.client.get(f"{self.url}{self.season3.pk}/")
        self.assertEqual(response.status_code, 200)
        result = json.loads(response.content.decode("utf-8"))
        self.assertTrue(len(result), 1)
        self.assertEqual(self.season3.name, result["name"])
        # start date of 200 corresponds to July (7) and 260 is Sept (9)
        self.assertIn("start_month", result)
        self.assertIn("end_month", result)
        self.assertEqual(result["start_month"], 7)
        self.assertEqual(result["end_month"], 9)


class WealthGroupCategoryViewSetTestCase(APITestCase):
    def setUp(self):
        self.url = reverse("wealthgroupcategory-list")
        # Create categories
        self.cat_with_groups = WealthGroupCategoryFactory()
        self.cat_without_groups = WealthGroupCategoryFactory()

        # import baseline factory to avoid circular dependencies
        module = importlib.import_module("baseline.tests.factories")
        WealthGroupFactory = getattr(module, "WealthGroupFactory")

        WealthGroupFactory(wealth_group_category=self.cat_with_groups)

    def test_filter_by_has_wealthgroups(self):
        # test by has_wealthgroups set to true
        filter_data = {"has_wealthgroups": "true"}
        response = self.client.get(self.url, filter_data)
        self.assertEqual(response.status_code, 200)
        result = json.loads(response.content.decode("utf-8"))
        self.assertEqual(len(result), 1)
        self.assertEqual(self.cat_with_groups.name, result[0]["name"])

        # test by has_wealthgroups set to false
        filter_data = {"has_wealthgroups": "false"}
        response = self.client.get(self.url, filter_data)
        self.assertEqual(response.status_code, 200)
        result = json.loads(response.content.decode("utf-8"))
        self.assertEqual(len(result), 1)
        self.assertEqual(self.cat_without_groups.name, result[0]["name"])

        # test list all without has_wealthgroups
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        result = json.loads(response.content.decode("utf-8"))
        self.assertEqual(len(result), 2)


class LivelihoodSystemViewSetTestCase(APITestCase):
    def setUp(self):
        self.url = reverse("livelihoodsystem-list")
        # Create livelihood systems
        self.livelihood_system_with_groups = LivelihoodSystemFactory()
        self.livelihood_system_without_groups = LivelihoodSystemFactory()

        # import baseline factory to avoid circular dependencies
        module = importlib.import_module("baseline.tests.factories")
        WealthGroupFactory = getattr(module, "WealthGroupFactory")

        self.country_a = CountryFactory(
            iso3166a2="AA",
            iso3166a3="AAA",
            iso3166n3=911,
            iso_en_ro_name="A Country",
            iso_en_name="AA Country",
            name="AA Country",
        )
        self.country_b = CountryFactory(
            iso3166a2="BB",
            iso3166a3="BBB",
            iso3166n3=912,
            iso_en_ro_name="B Country",
            iso_en_name="BB Country",
            name="BB Country",
        )
        WealthGroupFactory(livelihood_zone_baseline__primary_livelihood_system=self.livelihood_system_with_groups)
        WealthGroupFactory(
            livelihood_zone_baseline__primary_livelihood_system=self.livelihood_system_with_groups,
            livelihood_zone_baseline__livelihood_zone__country=self.country_a,
        )

    def test_filter_by_has_wealthgroups(self):
        # test by has_wealthgroups set to true
        filter_data = {"has_wealthgroups": "true"}
        response = self.client.get(self.url, filter_data)
        self.assertEqual(response.status_code, 200)
        result = json.loads(response.content.decode("utf-8"))
        self.assertEqual(len(result), 1)
        self.assertEqual(self.livelihood_system_with_groups.name, result[0]["name"])

        # test by has_wealthgroups set to false
        filter_data = {"has_wealthgroups": "false"}
        response = self.client.get(self.url, filter_data)
        self.assertEqual(response.status_code, 200)
        result = json.loads(response.content.decode("utf-8"))
        self.assertEqual(len(result), 1)
        self.assertEqual(self.livelihood_system_without_groups.name, result[0]["name"])

        # test by all returns without filtering
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        result = json.loads(response.content.decode("utf-8"))
        self.assertEqual(len(result), 2)

    def test_filter_by_country(self):

        # test filter by country
        filter_data = {"country": self.country_a.iso3166a2}
        response = self.client.get(self.url, filter_data)
        self.assertEqual(response.status_code, 200)
        result = json.loads(response.content.decode("utf-8"))
        self.assertEqual(len(result), 1)
        self.assertEqual(self.livelihood_system_with_groups.name, result[0]["name"])

        filter_data = {"country": self.country_b.iso3166a2}
        response = self.client.get(self.url, filter_data)
        self.assertEqual(response.status_code, 200)
        result = json.loads(response.content.decode("utf-8"))
        self.assertEqual(len(result), 0)

        filter_data = {"country": self.country_a.iso3166a2.lower()}
        response = self.client.get(self.url, filter_data)
        self.assertEqual(response.status_code, 200)
        result = json.loads(response.content.decode("utf-8"))
        self.assertEqual(len(result), 1)
        self.assertEqual(self.livelihood_system_with_groups.name, result[0]["name"])

    def test_filters_ignore_unpublished_baselines(self):
        """
        Test that the filters only match a livelihood system through baselines the user may see.

        Otherwise a livelihood system that only appears in unpublished baselines appears in the public lists.
        """
        module = importlib.import_module("baseline.tests.factories")
        module.WealthGroupFactory(
            livelihood_zone_baseline__primary_livelihood_system=self.livelihood_system_without_groups,
            livelihood_zone_baseline__livelihood_zone__country=self.country_b,
            livelihood_zone_baseline__publication_date=None,
        )
        # Anonymous users can't see the baseline, superusers can
        for user, expected in ((None, False), (UserFactory(), True)):
            self.client.force_authenticate(user=user)
            for filter_data in ({"has_wealthgroups": "true"}, {"country": self.country_b.iso3166a2}):
                with self.subTest(user=user, filter_data=filter_data):
                    codes = [r["code"] for r in self.client.get(self.url, filter_data).json()]
                    self.assertEqual(self.livelihood_system_without_groups.code in codes, expected)
