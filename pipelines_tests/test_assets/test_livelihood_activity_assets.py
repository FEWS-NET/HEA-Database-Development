import json
from pathlib import Path
from unittest.mock import Mock, patch

import pandas as pd
from django.test import TestCase

from baseline.tests.factories import LivelihoodZoneBaselineFactory
from common.models import ClassifiedProduct, UnitOfMeasure
from common.tests.factories import ClassifiedProductFactory, CountryFactory
from metadata.models import ActivityLabel
from metadata.tests.factories import SeasonFactory, WealthGroupCategoryFactory
from pipelines.assets.fixtures import get_fixture_from_instances
from pipelines.assets.livelihood_activity import (
    ZERO_FILL_FIELDS,
    _get_completeness_dataframe,
    _get_preview,
    fill_zero_values_for_baseline_wealth_groups,
    get_all_label_attributes,
    get_annotated_instances_from_dataframe,
    get_instances_from_dataframe,
    get_label_attributes,
    get_livelihood_activity_label_map,
    get_livelihood_activity_regexes,
)

LIVELIHOOD_ACTIVITY = ActivityLabel.LivelihoodActivityType.LIVELIHOOD_ACTIVITY
LIVELIHOOD_SUMMARY = ActivityLabel.LivelihoodActivityType.LIVELIHOOD_SUMMARY


class GetActivityLabelAttributesTestCase(TestCase):

    @classmethod
    def setUpTestData(cls):
        # Make sure that Litre has the necessary aliases for the regular expression tests.
        UnitOfMeasure.objects.update_or_create(
            abbreviation="L",
            defaults={
                "name": "litre",
                "category": "Volume",
                "aliases": ["l", "litre", "liter", "1 litre", "1 liter", "litres", "liters"],
            },
        )

    def setUp(self):
        """
        Clear cached label and regex lookups so test order does not affect unit matching.
        """
        get_label_attributes.cache_clear()
        get_livelihood_activity_label_map.cache_clear()
        get_livelihood_activity_regexes.cache_clear()

    def test_livelihood_activity_regexes(self):
        # Fetch the list of labels to test and the expected attributes
        with open(Path(__file__).parent / "test_livelihood_activity_regexes.json") as f:
            expected = json.load(f)

        for label, expected_attributes in expected.items():
            with self.subTest(label=label):
                attributes = {
                    k: v for k, v in get_label_attributes(label, LIVELIHOOD_ACTIVITY).items() if not pd.isna(v)
                }
                self.assertGreaterEqual(
                    len(attributes.keys()),
                    1,
                    f"No pattern matched '{label}'",
                )
                found_attributes = {k: v for k, v in attributes.items() if k in expected_attributes}
                self.assertEqual(
                    found_attributes,
                    expected_attributes,
                    f"Attributes from {attributes['notes']} did not match the expected attributes for '{label}'",
                )
                unwanted_attributes = {
                    k: v
                    for k, v in attributes.items()
                    if k not in expected_attributes and k not in ["activity_label", "status", "notes"]
                }

                self.assertFalse(
                    any([bool(v) for k, v in unwanted_attributes.items()]),
                    msg=f"Extra attributes {({k: v for k, v in unwanted_attributes.items() if v})} from {attributes['notes']} found for '{label}'",
                )

    def test_activity_label_override(self):
        label = "riz - kg produits"
        expected_regex_attributes = {
            "activity_label": label,
            "is_start": True,
            "product_id": "riz",
            "unit_of_measure_id": "kg",
            "attribute": "quantity_produced",
        }
        # Test that the regular expression matches the label and returns the expected attributes
        regex_attributes = {k: v for k, v in get_label_attributes(label, LIVELIHOOD_ACTIVITY).items()}
        self.assertDictEqual(
            expected_regex_attributes,
            {k: v for k, v in regex_attributes.items() if k in expected_regex_attributes},
        )
        # Now create an ActivityLabel instance with status=OVERRIDE for the same label but different attributes
        expected_override_attributes = {
            "activity_label": label,
            "is_start": False,
            "product_id": "R01132",
            "season": "season 1",
        }
        ActivityLabel.objects.create(
            status=ActivityLabel.LabelStatus.OVERRIDE,
            activity_type=LIVELIHOOD_ACTIVITY,
            **expected_override_attributes,
        )
        # Clear the cache of label attributes
        get_label_attributes.cache_clear()
        get_livelihood_activity_label_map.cache_clear()
        # Test that the override attributes are returned instead of the regex attributes
        override_attributes = {k: v for k, v in get_label_attributes(label, LIVELIHOOD_ACTIVITY).items()}
        self.assertDictEqual(
            expected_override_attributes,
            {k: v for k, v in override_attributes.items() if k in expected_override_attributes},
        )
        # Test that additional attributes set in the regex instance are ignored when using the override
        self.assertEqual(None, override_attributes["unit_of_measure_id"])
        # Update the ActivityLabel instance to make it use the regex again
        ActivityLabel.objects.filter(activity_label=label, activity_type=LIVELIHOOD_ACTIVITY).update(
            status=ActivityLabel.LabelStatus.REGULAR_EXPRESSION
        )
        # Clear the cache of label attributes
        get_label_attributes.cache_clear()
        get_livelihood_activity_label_map.cache_clear()
        # Test that the regex attributes are returned again
        regex_attributes = {k: v for k, v in get_label_attributes(label, LIVELIHOOD_ACTIVITY).items()}
        self.assertDictEqual(
            expected_regex_attributes,
            {k: v for k, v in regex_attributes.items() if k in expected_regex_attributes},
        )
        # Test that additional attributes set in the ActivityLabel instance are ignored when using the regex
        self.assertEqual(None, regex_attributes["season"])

    def test_activity_label_ignore_takes_priority_over_regex(self):
        label = "riz - kg produits"
        ActivityLabel.objects.create(
            activity_label=label,
            activity_type=LIVELIHOOD_ACTIVITY,
            status=ActivityLabel.LabelStatus.IGNORE,
        )

        get_label_attributes.cache_clear()
        get_livelihood_activity_label_map.cache_clear()

        ignored_attributes = {k: v for k, v in get_label_attributes(label, LIVELIHOOD_ACTIVITY).items()}

        self.assertEqual(ignored_attributes["activity_label"], label)
        self.assertEqual(ignored_attributes["status"], ActivityLabel.LabelStatus.IGNORE)
        self.assertEqual(ignored_attributes["strategy_type"], "")
        self.assertIsNone(ignored_attributes["unit_of_measure_id"])

    @patch("pipelines.assets.livelihood_activity.get_wealth_group_dataframe")
    def test_get_instances_from_dataframe_skips_ignored_rows_with_data(self, mock_get_wealth_group_dataframe):
        livelihood_zone_baseline = LivelihoodZoneBaselineFactory()
        country = livelihood_zone_baseline.livelihood_zone.country
        for purpose in ["MilkProduction", "ButterProduction"]:
            SeasonFactory(
                country=country,
                purpose=purpose,
                aliases=["season 2"],
            )

        label = "riz - kg produits"
        ActivityLabel.objects.create(
            activity_label=label,
            activity_type=LIVELIHOOD_ACTIVITY,
            status=ActivityLabel.LabelStatus.IGNORE,
        )

        mock_get_wealth_group_dataframe.return_value = pd.DataFrame(
            [{"bss_column": "B", "wealth_group_category": "VP", "community": "Community 1"}]
        )

        dataframe = pd.DataFrame(
            {
                "A": ["", "", "", "", label],
                "B": ["", "", "", "", 123],
            }
        )

        output = get_instances_from_dataframe(
            context=Mock(),
            config=Mock(strict=False),
            df=dataframe,
            livelihood_zone_baseline=livelihood_zone_baseline,
            activity_type=LIVELIHOOD_ACTIVITY,
            num_header_rows=4,
            partition_key="TEST001",
        )

        self.assertEqual(output.value["LivelihoodStrategy"], [])
        self.assertEqual(output.value["LivelihoodActivity"], [])
        self.assertEqual(output.metadata["num_livelihood_strategies"].value, 0)
        self.assertEqual(output.metadata["num_livelihood_activities"].value, 0)
        self.assertEqual(output.metadata["num_unrecognized_labels"].value, 0)
        self.assertEqual(output.metadata["pct_rows_recognized"].value, 100.0)

    @patch("pipelines.assets.livelihood_activity.get_wealth_group_dataframe")
    def test_labor_migration_times_per_year_derived_from_income(self, mock_get_wealth_group_dataframe):
        livelihood_zone_baseline = LivelihoodZoneBaselineFactory()
        country = livelihood_zone_baseline.livelihood_zone.country
        for purpose in ["MilkProduction", "ButterProduction"]:
            SeasonFactory(country=country, purpose=purpose, aliases=["season 2"])
        ClassifiedProductFactory(cpc="S8512HA", kcals_per_unit=2100, aliases=["labour migration"])
        # The payment_per_time label is only recognized via an Override, as it is in the BSS Labels workbook.
        ActivityLabel.objects.create(
            activity_label="savings/remittance each time (per person)",
            activity_type=LIVELIHOOD_ACTIVITY,
            status=ActivityLabel.LabelStatus.OVERRIDE,
            is_start=False,
            attribute="payment_per_time",
        )
        get_label_attributes.cache_clear()
        get_livelihood_activity_label_map.cache_clear()

        baseline_key = list(livelihood_zone_baseline.natural_key())
        mock_get_wealth_group_dataframe.return_value = pd.DataFrame(
            [
                {
                    "bss_column": bss_column,
                    "wealth_group_category": wealth_group_category,
                    "community": community or None,  # Summary columns have no Community
                    "natural_key": baseline_key + [wealth_group_category, community],
                }
                for bss_column, wealth_group_category, community in [
                    ("B", "VP", "Community 1"),
                    ("C", "P-F", "Community 2"),
                    ("D", "P", "Community 3"),
                    ("E", "VP", ""),
                ]
            ]
        )

        # Mirrors NG04 'Data' rows 632-638: the fourth header row is the household size (row 40 in the BSS).
        dataframe = pd.DataFrame(
            {
                "A": [
                    "",
                    "",
                    "",
                    "HH size",
                    "Other cash income:",
                    "Labour migration: no. people per HH",
                    "no. months",
                    "kcals (%)",
                    "savings/remittance each time (per person)",
                    "income",
                ],
                # 'Data'!H632: paid once in 2 months away
                "B": ["", "", "", 7, "", 1, 2, 0.02380952381, 7000, 7000],
                # 'Data'!Q632: paid twice in 1 month away
                "C": ["", "", "", 6, "", 1, 1, 0.01388888889, 15000, 30000],
                # No income recorded, so fall back to once per month away
                "D": ["", "", "", 6, "", 1, 2, 0.02380952381, 5000, ""],
                # 'Data'!BE632: summary column, paid once per month away
                "E": ["", "", "", 7, "", 1, 3, 0.03571428571, 36000, 108000],
            }
        )

        output = get_instances_from_dataframe(
            context=Mock(),
            config=Mock(strict=False),
            df=dataframe,
            livelihood_zone_baseline=livelihood_zone_baseline,
            activity_type=LIVELIHOOD_ACTIVITY,
            num_header_rows=4,
            partition_key="TEST001",
        )

        strategies = output.value["LivelihoodStrategy"]
        self.assertEqual(len(strategies), 1)
        self.assertEqual(strategies[0]["strategy_type"], "OtherCashIncome")
        self.assertEqual(strategies[0]["product_id"], "S8512HA")
        # Each row records its BSS label, how it was recognized (the short regex template, or the ActivityLabel
        # status), and the attributes recognized from it.
        row_sources = strategies[0]["row_sources"]
        self.assertEqual(sorted(row_sources), [5, 6, 7, 8, 9])
        self.assertEqual(row_sources[5]["label"], "Labour migration: no. people per HH")
        self.assertTrue(row_sources[5]["source"].startswith("Regular Expression - "))
        self.assertIn("{product_season_pattern}", row_sources[5]["source"])
        self.assertEqual(row_sources[5]["attributes"]["product_id"], "S8512HA")
        self.assertTrue(row_sources[5]["attributes"]["is_start"])
        self.assertEqual(
            row_sources[8],
            {
                "label": "savings/remittance each time (per person)",
                "source": "Override",
                "attributes": {"attribute": "payment_per_time"},
            },
        )
        # The instances are saved by the json_io_manager
        json.dumps(row_sources)
        # times_per_year is calculated when the strategy is finished, which is the last row for the final strategy
        self.assertEqual(strategies[0]["attribute_rows"]["times_per_year"], 9)

        activities = {activity["bss_column"]: activity for activity in output.value["LivelihoodActivity"]}
        self.assertEqual(sorted(activities), ["B", "C", "D", "E"])
        expected_times_per_year = {"B": 1, "C": 2, "D": 2, "E": 3}
        for column, expected in expected_times_per_year.items():
            self.assertAlmostEqual(activities[column]["times_per_year"], expected, msg=f"Column {column}")
        # The derived times_per_year must satisfy the OtherCashIncome income validation
        for column in ["B", "C", "E"]:
            activity = activities[column]
            self.assertAlmostEqual(
                activity["income"],
                activity["payment_per_time"] * activity["people_per_household"] * activity["times_per_year"],
                msg=f"Column {column}",
            )

    @patch("pipelines.assets.livelihood_activity.get_wealth_group_dataframe")
    def test_payment_in_kind_payment_product_from_start_label(self, mock_get_wealth_group_dataframe):
        """
        Test that a payment_product on the label that starts a PaymentInKind strategy is used for the activities.

        Mirrors ML02-TAR 'Data' rows 541-555, where 'Repas pris en exode: nbr. pers par Mènage' is followed only by
        'nbr. mois' and 'kcals (%)', so the start label is the only source of the payment_product. A subsequent
        payment_per_time row must still take precedence over the start label's payment_product.
        """
        livelihood_zone_baseline = LivelihoodZoneBaselineFactory()
        country = livelihood_zone_baseline.livelihood_zone.country
        for purpose in ["MilkProduction", "ButterProduction"]:
            SeasonFactory(country=country, purpose=purpose, aliases=["season 2"])
        labor_migration = ClassifiedProductFactory(cpc="S8512HA", kcals_per_unit=2100)
        casual_labor = ClassifiedProductFactory(cpc="S85HA")
        prepared_meals = ClassifiedProductFactory(cpc="P23997")
        # The test database may already contain R011, so make sure it has the alias used in the payment row.
        cereals = ClassifiedProductFactory(cpc="R011")
        cereals.aliases = ["céréale"]
        cereals.save()
        maize = ClassifiedProductFactory(cpc="R01122")
        for activity_label, product, payment_product, attribute in [
            ("travail: type", casual_labor, maize, "activity_notes"),
            ("repas pris en exode: nbr. pers par mènage", labor_migration, prepared_meals, "people_per_household"),
        ]:
            ActivityLabel.objects.create(
                activity_label=activity_label,
                activity_type=LIVELIHOOD_ACTIVITY,
                status=ActivityLabel.LabelStatus.OVERRIDE,
                is_start=True,
                product=product,
                payment_product=payment_product,
                attribute=attribute,
            )
        get_label_attributes.cache_clear()
        get_livelihood_activity_label_map.cache_clear()

        baseline_key = list(livelihood_zone_baseline.natural_key())
        mock_get_wealth_group_dataframe.return_value = pd.DataFrame(
            [
                {
                    "bss_column": bss_column,
                    "wealth_group_category": wealth_group_category,
                    "community": community or None,  # Summary columns have no Community
                    "natural_key": baseline_key + [wealth_group_category, community],
                }
                for bss_column, wealth_group_category, community in [
                    ("B", "VP", "Community 1"),
                    ("C", "VP", ""),
                ]
            ]
        )

        # The fourth header row is the household size (row 40 in the BSS).
        dataframe = pd.DataFrame(
            {
                "A": [
                    "",
                    "",
                    "",
                    "Taille du mènage",
                    "PAIEMENT EN NATURE:",
                    "Travail: type",
                    "no. personnes par ménage",
                    "nbr fois par mois",
                    "nbr. mois",
                    "paiement en kg par fois (céréale)",
                    "kcals (%)",
                    "Repas pris en exode: nbr. pers par Mènage",
                    "nbr. mois",
                    "kcals (%)",
                ],
                "B": ["", "", "", 6, "", "FFW", 2, 1, 1, 30, 0.047358, 0.5, 4, 0.027778],
                "C": ["", "", "", 6, "", "FFW", 2, 1, 1, 30, 0.035519, 1, 3, 0.041667],
            }
        )

        output = get_instances_from_dataframe(
            context=Mock(),
            config=Mock(strict=False),
            df=dataframe,
            livelihood_zone_baseline=livelihood_zone_baseline,
            activity_type=LIVELIHOOD_ACTIVITY,
            num_header_rows=4,
            partition_key="TEST001",
        )

        strategies = {strategy["product_id"]: strategy for strategy in output.value["LivelihoodStrategy"]}
        self.assertEqual(sorted(strategies), ["S8512HA", "S85HA"])
        for strategy in strategies.values():
            self.assertEqual(strategy["strategy_type"], "PaymentInKind")

        payment_products = {
            (activity["livelihood_strategy"][3], activity["bss_column"]): activity["payment_product_id"]
            for activity in output.value["LivelihoodActivity"]
        }
        self.assertEqual(
            payment_products,
            {
                # The subsequent payment_per_time row overrides the payment_product from the start label
                ("S85HA", "B"): "R011",
                ("S85HA", "C"): "R011",
                # There is no payment_per_time row, so the payment_product comes from the start label
                ("S8512HA", "B"): "P23997",
                ("S8512HA", "C"): "P23997",
            },
        )

    @patch("pipelines.assets.livelihood_activity.get_wealth_group_dataframe")
    def test_numeric_values_stored_as_text_are_coerced(self, mock_get_wealth_group_dataframe):
        """
        Test that numeric values stored as text in the BSS are converted to numbers before deriving values.

        Mirrors MG01 'Data'!BB449, where the months cell holds the text "2". Without coercion,
        times_per_month 2 * months_per_year "2" gave times_per_year "22", and unit_multiple 50 * "22" gave a
        quantity_purchased of one hundred 2s. Text that is not numeric is left unchanged for validation to report.
        """
        livelihood_zone_baseline = LivelihoodZoneBaselineFactory()
        country = livelihood_zone_baseline.livelihood_zone.country
        for purpose in ["MilkProduction", "ButterProduction"]:
            SeasonFactory(country=country, purpose=purpose, aliases=["season 2"])
        product = ClassifiedProductFactory(cpc="P23162")
        product.aliases = ["riz"]
        product.save()
        get_label_attributes.cache_clear()
        get_livelihood_activity_label_map.cache_clear()

        baseline_key = list(livelihood_zone_baseline.natural_key())
        mock_get_wealth_group_dataframe.return_value = pd.DataFrame(
            [
                {
                    "bss_column": bss_column,
                    "wealth_group_category": wealth_group_category,
                    "community": community,
                    "natural_key": baseline_key + [wealth_group_category, community],
                }
                for bss_column, wealth_group_category, community in [
                    ("B", "BO", "Community 1"),
                    ("C", "BO", "Community 2"),
                ]
            ]
        )
        dataframe = pd.DataFrame(
            {
                "A": [
                    "",
                    "",
                    "",
                    "HH size",
                    "achat nourriture:",
                    "Riz: nom mesure locale",
                    "poids de la mesure",
                    "nbr fois / mois",
                    "nbr mois",
                    "coût par mesure",
                    "dépense",
                ],
                "B": ["", "", "", 7, "", "sac", 50, 2, "2", 3600, 720000],
                "C": ["", "", "", 7, "", "sac", " 50 ", "1.5", 4, "n/a", 1080000],
            }
        )

        output = get_instances_from_dataframe(
            context=Mock(),
            config=Mock(strict=False),
            df=dataframe,
            livelihood_zone_baseline=livelihood_zone_baseline,
            activity_type=LIVELIHOOD_ACTIVITY,
            num_header_rows=4,
            partition_key="TEST001",
        )

        activities = {activity["bss_column"]: activity for activity in output.value["LivelihoodActivity"]}
        self.assertEqual(sorted(activities), ["B", "C"])
        self.assertEqual(activities["B"]["strategy_type"], "FoodPurchase")
        self.assertEqual(activities["B"]["months_per_year"], 2)
        self.assertEqual(activities["B"]["times_per_year"], 4)
        self.assertEqual(activities["B"]["quantity_purchased"], 200)
        self.assertEqual(activities["C"]["unit_multiple"], 50)
        self.assertEqual(activities["C"]["times_per_month"], 1.5)
        self.assertEqual(activities["C"]["times_per_year"], 6)
        self.assertEqual(activities["C"]["quantity_purchased"], 300)
        self.assertEqual(activities["C"]["price"], "n/a")

    @patch("pipelines.assets.livelihood_activity.get_wealth_group_dataframe")
    def test_bare_product_label_values_are_expenditure_or_activity_notes(self, mock_get_wealth_group_dataframe):
        """
        Test values on a row whose label only names a product for OtherPurchase and other strategy types.

        Mirrors TD08 'Data' rows 460-468, where 'Mil' holds the name of the local measure and the expenditure is
        on the later 'dépense' row, and CD17 'Data' rows 476-481, where 'Sucre' holds the kg per purchase. Only
        OtherPurchase holds the expenditure on the product row. Text for other strategy types is kept as notes,
        and numbers are reported as unrecognized rather than stored. In both cases the later 'dépense' row must
        still provide the expenditure. Column C is a summary column, like NE05-DOS 'Data2' row 195, where a
        placeholder 0 must not turn the 'Mil' notes into numbers, and a blank must not hide the 'Sucre' numbers.
        """
        livelihood_zone_baseline = LivelihoodZoneBaselineFactory()
        country = livelihood_zone_baseline.livelihood_zone.country
        for purpose in ["MilkProduction", "ButterProduction"]:
            SeasonFactory(country=country, purpose=purpose, aliases=["season 2"])
        for cpc, alias in [("R01182", "mil"), ("P23511", "sucre"), ("P35321", "savon")]:
            # The test database may already contain the product, so make sure it has the alias used in the label.
            product = ClassifiedProductFactory(cpc=cpc)
            product.aliases = [alias]
            product.save()
        get_label_attributes.cache_clear()
        get_livelihood_activity_label_map.cache_clear()

        baseline_key = list(livelihood_zone_baseline.natural_key())
        mock_get_wealth_group_dataframe.return_value = pd.DataFrame(
            [
                {
                    "bss_column": "B",
                    "wealth_group_category": "VP",
                    "community": "Community 1",
                    "natural_key": baseline_key + ["VP", "Community 1"],
                },
                {
                    "bss_column": "C",
                    "wealth_group_category": "VP",
                    "community": None,
                    "natural_key": baseline_key + ["VP", ""],
                },
            ]
        )
        dataframe = pd.DataFrame(
            {
                "A": [
                    "",
                    "",
                    "",
                    "Taille du mènage",
                    "ACHAT NOURRITURE:",
                    "Mil",
                    "poids du mesure",
                    "prix (par kg)",
                    "dépense",
                    "Sucre",
                    "nbr de fois / an",
                    "dépense",
                    "AUTRES ACHATS:",
                    "Savon",
                ],
                "B": ["", "", "", 6, "", "Coro", 2.8, 200, 24080, 0.5, 104, 208000, "", 13000],
                "C": ["", "", "", "", "", 0, 0, 0, 0, "", 0, 0, "", 0],
            }
        )
        context = Mock()

        output = get_instances_from_dataframe(
            context=context,
            config=Mock(strict=False),
            df=dataframe,
            livelihood_zone_baseline=livelihood_zone_baseline,
            activity_type=LIVELIHOOD_ACTIVITY,
            num_header_rows=4,
            partition_key="TEST001",
        )

        strategies = {strategy["product_id"]: strategy for strategy in output.value["LivelihoodStrategy"]}
        self.assertEqual(
            {product_id: strategy["strategy_type"] for product_id, strategy in strategies.items()},
            {"R01182": "FoodPurchase", "P23511": "FoodPurchase", "P35321": "OtherPurchase"},
        )
        activities = {
            activity["livelihood_strategy"][3]: activity
            for activity in output.value["LivelihoodActivity"]
            if activity["bss_column"] == "B"
        }
        self.assertEqual(activities["R01182"]["extra"]["activity_notes"], "Coro")
        self.assertNotIn("label 'Mil'", context.log.error.call_args.args[0])
        self.assertEqual(activities["R01182"]["expenditure"], 24080)
        self.assertNotIn("activity_notes", activities["P23511"].get("extra", {}))
        self.assertEqual(activities["P23511"]["expenditure"], 208000)
        self.assertIn(
            "Found values 0.5 without an identified attribute on row 9 for label 'Sucre'",
            context.log.error.call_args.args[0],
        )
        self.assertEqual(activities["P35321"]["expenditure"], 13000)

    @patch("pipelines.assets.livelihood_activity.get_wealth_group_dataframe")
    def test_butter_kcals_moved_to_milk(self, mock_get_wealth_group_dataframe):
        """
        Test that the ButterProduction kcals move to the matching MilkProduction strategy, with their row sources.

        Mirrors ML05 'Data' rows 86-111, where kcals_consumed is calculated rather than read from a row, so its
        attribute row is the start of the next strategy and has no row source.
        """
        livelihood_zone_baseline = LivelihoodZoneBaselineFactory()
        country = livelihood_zone_baseline.livelihood_zone.country
        for purpose in ["MilkProduction", "ButterProduction"]:
            SeasonFactory(country=country, purpose=purpose, aliases=["season 1", "1st season"])
            SeasonFactory(country=country, purpose=purpose, aliases=["season 2", "2nd season"])
        # The migrations load P02211 (cow's milk) and P22241 (butter) without the aliases from the real database
        ClassifiedProduct.objects.filter(cpc="P02211").update(aliases=["cows' milk"])
        # The start of ButterProduction is only recognized via an Override, as it is in the BSS Labels workbook.
        ActivityLabel.objects.create(
            activity_label="% cows' milk sold",
            activity_type=LIVELIHOOD_ACTIVITY,
            status=ActivityLabel.LabelStatus.OVERRIDE,
            strategy_type="ButterProduction",
            is_start=True,
            product_id="P22241",
            season="season 1",
            attribute="percentage_milk_sold",
        )
        get_label_attributes.cache_clear()
        get_livelihood_activity_label_map.cache_clear()

        mock_get_wealth_group_dataframe.return_value = pd.DataFrame(
            [
                {
                    "bss_column": "B",
                    "wealth_group_category": "VP",
                    "community": "Community 1",
                    "natural_key": list(livelihood_zone_baseline.natural_key()) + ["VP", "Community 1"],
                }
            ]
        )
        dataframe = pd.DataFrame(
            {
                "A": [
                    "",
                    "",
                    "",
                    "HH size",
                    "Cows' milk",
                    "no. milking animals",
                    "season 1: lactation period (days)",
                    "total production (litres)",
                    "type of milk sold/other use (skim=0, whole=1)",
                    "% cows' milk sold",
                    "milk+ghee/butter kcals (%) - 1st season",
                    "milk+ghee/butter kcals (%) - 2nd season",
                ],
                "B": ["", "", "", 6, "", 2, 120, 240, 1, 0.5, 0.01, ""],
            }
        )

        output = get_instances_from_dataframe(
            context=Mock(),
            config=Mock(strict=False),
            df=dataframe,
            livelihood_zone_baseline=livelihood_zone_baseline,
            activity_type=LIVELIHOOD_ACTIVITY,
            num_header_rows=4,
            partition_key="TEST001",
        )

        milk_strategy = next(
            strategy
            for strategy in output.value["LivelihoodStrategy"]
            if strategy["strategy_type"] == "MilkProduction"
        )
        self.assertEqual(milk_strategy["attribute_rows"]["percentage_kcals"], 10)
        self.assertEqual(milk_strategy["attribute_rows"]["kcals_consumed"], 11)
        self.assertTrue(milk_strategy["row_sources"][10]["source"].startswith("Regular Expression - "))
        self.assertNotIn(11, milk_strategy["row_sources"])
        # Normalizing the type of milk keeps the row of its label
        self.assertEqual(milk_strategy["attribute_rows"]["type_of_milk_sold_or_other_uses"], 8)
        # type_of_milk_consumed is added when the MilkProduction strategy is finished, at the start of ButterProduction
        self.assertEqual(milk_strategy["attribute_rows"]["type_of_milk_consumed"], 9)
        milk_activity = next(
            activity
            for activity in output.value["LivelihoodActivity"]
            if activity["strategy_type"] == "MilkProduction"
        )
        self.assertEqual(milk_activity["percentage_kcals"], 0.01)
        self.assertAlmostEqual(milk_activity["kcals_consumed"], 0.01 * 2100 * 365 * 6)

    @patch("pipelines.assets.livelihood_activity.get_wealth_group_dataframe")
    def test_baseline_wealth_groups_without_values_are_saved_with_zero(self, mock_get_wealth_group_dataframe):
        """
        Baseline Wealth Groups that don't undertake a Livelihood Strategy in the BSS are saved with 0, not null.

        A Livelihood Strategy without any Baseline data, and a Baseline Wealth Group that was never completed in the
        BSS, don't have Baseline Livelihood Activities, i.e. they are N/A.
        """
        livelihood_zone_baseline = LivelihoodZoneBaselineFactory()
        # get_instances_from_dataframe() requires the dairy seasons
        country = livelihood_zone_baseline.livelihood_zone.country
        for purpose in ["MilkProduction", "ButterProduction"]:
            SeasonFactory(country=country, purpose=purpose, aliases=["season 2"])
        for code in ["VP", "P", "M", "BO"]:
            WealthGroupCategoryFactory(code=code)
        for label, additional_identifier in [
            ("firewood expenditure", "firewood"),
            ("charcoal expenditure", "charcoal"),
        ]:
            ActivityLabel.objects.create(
                activity_label=label,
                activity_type=LIVELIHOOD_ACTIVITY,
                status=ActivityLabel.LabelStatus.OVERRIDE,
                is_start=True,
                strategy_type="OtherPurchase",
                additional_identifier=additional_identifier,
                attribute="expenditure",
            )
        ActivityLabel.objects.create(
            activity_label="other purchases",
            activity_type=LIVELIHOOD_SUMMARY,
            status=ActivityLabel.LabelStatus.OVERRIDE,
            is_start=True,
            strategy_type="OtherPurchase",
            attribute="expenditure",
        )
        get_label_attributes.cache_clear()
        get_livelihood_activity_label_map.cache_clear()

        baseline_key = list(livelihood_zone_baseline.natural_key())
        mock_get_wealth_group_dataframe.return_value = pd.DataFrame(
            [
                {
                    "bss_column": bss_column,
                    "wealth_group_category": wealth_group_category,
                    "community": community or None,  # Summary columns have no Community
                    "natural_key": baseline_key + [wealth_group_category, community],
                }
                for bss_column, wealth_group_category, community in [
                    ("B", "VP", "Community 1"),
                    ("C", "P", "Community 1"),
                    ("D", "VP", ""),
                    ("E", "P", ""),
                    ("F", "M", ""),
                    ("G", "P", ""),  # Duplicate Summary column for P
                    ("H", "BO", ""),  # Never completed in the BSS
                ]
            ]
        )
        # The fourth header row is the household size (row 40 in the BSS).
        dataframe = pd.DataFrame(
            {
                "A": ["", "", "", "HH size", "firewood expenditure", "charcoal expenditure"],
                "B": ["", "", "", 5, 100, 50],
                "C": ["", "", "", 5, "", ""],
                "D": ["", "", "", 5, 200, ""],
                "E": ["", "", "", 5, 0, ""],  # Recorded zero
                "F": ["", "", "", 5, "", ""],  # Blank cell
                "G": ["", "", "", 5, "", ""],
                "H": ["", "", "", 5, "", ""],
            }
        )
        # The Livelihood Summary has reconciled data for VP, P and M, but not for BO
        summary_dataframe = pd.DataFrame(
            {
                "A": ["", "", "", "other purchases"],
                "B": ["", "", "", 100],
                "C": ["", "", "", ""],
                "D": ["", "", "", 200],
                "E": ["", "", "", 50],
                "F": ["", "", "", 10],
                "G": ["", "", "", ""],
                "H": ["", "", "", ""],
            }
        )
        context = Mock()
        context.asset_partition_key_for_output.return_value = "~".join(["Country"] + baseline_key)

        output = get_annotated_instances_from_dataframe(
            context, Mock(strict=False), dataframe, summary_dataframe, LIVELIHOOD_ACTIVITY, 4
        )
        livelihood_activities = output.value["LivelihoodActivity"]

        # The fixture contains an actual 0 rather than null for the Baseline Wealth Groups without a value, and there
        # is only one Livelihood Activity per Wealth Group, even though the BSS has two Summary columns for P.
        firewood = [
            livelihood_activity
            for livelihood_activity in livelihood_activities
            if livelihood_activity["livelihood_strategy"][-1] == "firewood"
        ]
        fixture = get_fixture_from_instances({"LivelihoodActivity": firewood}).value
        expenditure = {
            tuple(record["fields"]["wealth_group"][2:]): record["fields"]["expenditure"] for record in fixture
        }
        self.assertEqual(
            expenditure,
            {
                ("VP", "Community 1"): 100,  # Community Wealth Groups are unchanged
                ("VP", ""): 200,
                ("P", ""): 0,  # Recorded zero
                ("M", ""): 0,  # Blank cell
            },
        )

        # The charcoal strategy only has Community data, so it has no Baseline Livelihood Activities
        charcoal = [
            livelihood_activity["wealth_group"][3]
            for livelihood_activity in livelihood_activities
            if livelihood_activity["livelihood_strategy"][-1] == "charcoal"
        ]
        self.assertEqual(charcoal, ["Community 1"])
        self.assertEqual(output.metadata["num_livelihood_activities"], len(livelihood_activities))

    def test_fill_zero_values_for_baseline_wealth_groups(self):
        """
        Blank fields are set to 0 if another Baseline Wealth Group in the same Livelihood Strategy has a value.

        Fields that no Baseline Wealth Group has a value for stay blank (N/A), Community Wealth Groups don't cause or
        receive 0 values, and each Livelihood Strategy is filled independently.
        """

        def get_activity(wealth_group_category: str, full_name: str = "", strategy: str = "", **values) -> dict:
            """
            Return a Livelihood Activity for the Wealth Group and Livelihood Strategy, with the given values.
            """
            return {
                "livelihood_strategy": ["ML03", "2020-09-30", "CropProduction", "R0112", "", strategy],
                "wealth_group": ["ML03", "2020-09-30", wealth_group_category, full_name],
                **values,
            }

        livelihood_activities = [
            get_activity("VP", income="", percentage_kcals=0.1, kcals_consumed=383250, expenditure=None),
            get_activity("P", income=None, percentage_kcals="", kcals_consumed=None, expenditure=""),
            get_activity("M", income=0, percentage_kcals=0, expenditure=None),
            get_activity("VP", "Village A", income=100),  # Community value doesn't cause 0 income
            get_activity("P", "Village A", percentage_kcals=""),  # Community Wealth Group isn't filled
            get_activity("P", strategy="other", percentage_kcals=""),  # Different Livelihood Strategy isn't filled
        ]

        fill_zero_values_for_baseline_wealth_groups(livelihood_activities)

        self.assertEqual(
            [
                {field: livelihood_activity.get(field) for field in ZERO_FILL_FIELDS}
                for livelihood_activity in livelihood_activities
            ],
            [
                {"income": "", "percentage_kcals": 0.1, "kcals_consumed": 383250, "expenditure": None},
                {"income": None, "percentage_kcals": 0, "kcals_consumed": 0, "expenditure": ""},
                {"income": 0, "percentage_kcals": 0, "kcals_consumed": 0, "expenditure": None},
                {"income": 100, "percentage_kcals": None, "kcals_consumed": None, "expenditure": None},
                {"income": None, "percentage_kcals": "", "kcals_consumed": None, "expenditure": None},
                {"income": None, "percentage_kcals": "", "kcals_consumed": None, "expenditure": None},
            ],
        )

    def test_zone_specific_season_alias(self):
        country = CountryFactory()
        livelihood_zone_id = f"{country.iso3166a2}04"

        general_season = SeasonFactory(
            country=country,
            name_en=f"{country.iso_en_ro_name}, Harvest",
            aliases=["season 1"],
            purpose=None,
        )
        zone_specific_season = SeasonFactory(
            country=country,
            name_en=f"{country.iso_en_ro_name}, Southern Unimodal, Harvest",
            aliases=[f"season 1 ({livelihood_zone_id.lower()})"],
            purpose=None,
        )

        # Test that the zone-specific season alias is matched when looking up attributes for that Zone.
        attributes_df = get_all_label_attributes(
            labels=pd.Series(["season 1: lactation period (days)"]),
            activity_type=LIVELIHOOD_ACTIVITY,
            country_code=country.iso3166a2,
            livelihood_zone_id=livelihood_zone_id,
        )
        self.assertEqual(attributes_df.loc[0, "season"], zone_specific_season.name_en)

        # Test that the general season alias is matched when looking up attributes for a different Zone.
        livelihood_zone_id = f"{country.iso3166a2}05"
        attributes_df = get_all_label_attributes(
            labels=pd.Series(["season 1: lactation period (days)"]),
            activity_type=LIVELIHOOD_ACTIVITY,
            country_code=country.iso3166a2,
            livelihood_zone_id=livelihood_zone_id,
        )
        self.assertEqual(attributes_df.loc[0, "season"], general_season.name_en)

    def test_get_all_label_attributes_includes_lookup_product_debug_fields(self):
        product = ClassifiedProductFactory(
            cpc="S86119HC",
            common_name_en="Land preparation labor",
            description_en="Land preparation labor",
            aliases=["land prep/ploughing"],
        )

        attributes_df = get_all_label_attributes(
            labels=pd.Series([product.common_name_en]),
            activity_type=LIVELIHOOD_ACTIVITY,
            country_code=None,
            livelihood_zone_id=None,
        )

        self.assertEqual(attributes_df.loc[0, "product_id"], product.pk)
        self.assertEqual(attributes_df.loc[0, "product_common_name_en"], product.common_name_en)

    def test_get_all_label_attributes_matches_product_prefix_and_keeps_full_label(self):
        product = ClassifiedProductFactory(
            cpc="R0132",
            common_name_en="Citrus fruits",
            description_en="Citrus fruits",
        )

        full_label = "Citrus fruits - orange/mandarine"
        attributes_df = get_all_label_attributes(
            labels=pd.Series([full_label]),
            activity_type=LIVELIHOOD_ACTIVITY,
            country_code=None,
            livelihood_zone_id=None,
        )

        self.assertEqual(attributes_df.loc[0, "product_id"], product.pk)
        self.assertEqual(attributes_df.loc[0, "activity_label"], full_label)
        self.assertEqual(attributes_df.loc[0, "additional_identifier"], full_label)
        self.assertEqual(attributes_df.loc[0, "product_common_name_en"], product.common_name_en)

    def test_get_all_label_attributes_uses_household_labor_provider_as_additional_identifier(self):
        """
        Labels containing a product and the household members doing the work use those members as the identifier.

        A BSS often contains several rowsets for the same product that differ only by household members, e.g.
        "Filles/garçons - construction" and "Femmes - construction" in BI02 Data2, so the household members must be
        part of the additional_identifier to keep the Livelihood Strategies unique.
        """
        construction = ClassifiedProductFactory(cpc="S54HA", aliases=["construction"])
        domestic_labor = ClassifiedProductFactory(cpc="S98HA", aliases=["travail domestique"])
        labels = pd.Series(
            [
                "Filles/garçons - construction",
                "Femmes - construction",
                "Construction - garçons/filles",
                "Femmes - travail domestique",
            ]
        )

        attributes_df = get_all_label_attributes(
            labels=labels,
            activity_type=ActivityLabel.LivelihoodActivityType.OTHER_CASH_INCOME,
            country_code=None,
            livelihood_zone_id=None,
        )

        self.assertEqual(
            list(attributes_df["product_id"]),
            [construction.pk, construction.pk, construction.pk, domestic_labor.pk],
        )
        self.assertEqual(
            list(attributes_df["additional_identifier"]),
            ["filles/garçons", "femmes", "garçons/filles", "femmes"],
        )
        self.assertEqual(list(attributes_df["household_labor_provider"]), ["children", "women", "children", "women"])
        self.assertTrue(attributes_df["is_start"].all())

    def test_get_all_label_attributes_household_labor_provider_keeps_product_prefix_recovery(self):
        construction = ClassifiedProductFactory(cpc="S54HA", aliases=["construction"])

        attributes_df = get_all_label_attributes(
            labels=pd.Series(["Femmes - construction - masonry"]),
            activity_type=ActivityLabel.LivelihoodActivityType.OTHER_CASH_INCOME,
            country_code=None,
            livelihood_zone_id=None,
        )

        self.assertEqual(attributes_df.loc[0, "product_id"], construction.pk)
        self.assertEqual(attributes_df.loc[0, "additional_identifier"], "femmes - masonry")
        self.assertEqual(attributes_df.loc[0, "household_labor_provider"], "women")

    def test_get_all_label_attributes_splits_trailing_season_from_product(self):
        """
        A season trailing the product in a label is split off, so both the product and the season are recognized.
        """
        # Use a CPC code that isn't in the reference data loaded by the migrations, so that the factory creates it
        # with the aliases we need, rather than returning the existing instance.
        product = ClassifiedProductFactory(
            cpc="R09999AR",
            common_name_en="Test groundnuts",
            description_en="Test groundnuts",
            aliases=["arachide"],
        )
        country = CountryFactory()
        season_a = SeasonFactory(
            country=country, name_en=f"{country.iso_en_ro_name}, Harvest A", aliases=["saison a"], purpose=""
        )
        season_b = SeasonFactory(
            country=country, name_en=f"{country.iso_en_ro_name}, Harvest B", aliases=["saison b"], purpose=""
        )

        attributes_df = get_all_label_attributes(
            labels=pd.Series(
                ["Arachide saison A", "Arachide saison B: nbr unités", "Arachide - saison A: kg produits"]
            ),
            activity_type=LIVELIHOOD_ACTIVITY,
            country_code=country.iso3166a2,
            livelihood_zone_id=None,
        )

        self.assertEqual(list(attributes_df["product_id"]), [product.pk, product.pk, product.pk])
        self.assertEqual(list(attributes_df["season"]), [season_a.name_en, season_b.name_en, season_a.name_en])
        self.assertEqual(
            list(attributes_df["attribute"]),
            ["expenditure_or_activity_notes", "number_of_local_measures", "quantity_produced"],
        )
        self.assertEqual(list(attributes_df["additional_identifier"]), ["", "", ""])

    def test_get_completeness_dataframe_with_no_rows(self):
        column = "income"
        summary_df = pd.DataFrame(
            columns=["strategy_type", "wealth_group_category", f"{column}_recognized", f"{column}_summary"]
        )

        result = _get_completeness_dataframe(summary_df, column)

        self.assertTrue(result.empty)
        self.assertEqual(result.index.names, ["strategy_type", "wealth_group_category"])
        self.assertEqual(list(result.columns), ["recognized", "summary", "unrecognized", "income_completeness"])


class GetPreviewTestCase(TestCase):
    """
    Tests for _get_preview, which limits the preview to the Baseline and first Community Livelihood Activities.
    """

    def test_preview_excludes_later_communities(self):
        """
        Instances for the Baseline and the first Community are kept, later Communities are dropped from every model.
        """
        activities = [
            {"wealth_group": ["ML03", "2020-09-30", "VP", full_name]} for full_name in ["", "Village A", "Village B"]
        ]
        instances = {
            "LivelihoodStrategy": [{"strategy_type": "MilkProduction"}],
            "LivelihoodActivity": activities,
            "MilkProduction": activities,
        }
        preview = json.loads(_get_preview(instances).value.removeprefix("```json\n").removesuffix("\n```"))
        self.assertEqual(preview["LivelihoodStrategy"], instances["LivelihoodStrategy"])
        for model_name in ["LivelihoodActivity", "MilkProduction"]:
            self.assertEqual([a["wealth_group"][3] for a in preview[model_name]], ["", "Village A"])
