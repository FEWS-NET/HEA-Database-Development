from unittest.mock import Mock, patch

import pandas as pd
from django.test import TestCase

from baseline.models import WealthGroupCharacteristicValue
from baseline.tests.factories import LivelihoodZoneBaselineFactory
from metadata.lookups import WealthCharacteristicLookup
from metadata.models import WealthCharacteristic, WealthCharacteristicLabel
from metadata.tests.factories import (
    WealthCharacteristicFactory,
    WealthGroupCategoryFactory,
)
from pipelines.assets.wealth_characteristic import (
    WB_NOISE_LABEL_PATTERNS,
    get_wealth_characteristic_attributes,
    get_wealth_characteristic_label_map,
    is_ignored_wealth_characteristic_label,
    wealth_characteristic_instances,
)


class WBNoiseLabelPatternsTestCase(TestCase):
    """
    Tests for the explanatory notes in Column A of the WB worksheet that are treated as blank cells.
    """

    def is_noise(self, labels: list[str]) -> list[bool]:
        """
        Apply WB_NOISE_LABEL_PATTERNS to the labels in the same way as get_bss_dataframe.
        """
        noise_pattern = "|".join(f"(?:{pattern})" for pattern in WB_NOISE_LABEL_PATTERNS)
        return pd.Series(labels).str.strip().str.fullmatch(noise_pattern, case=False, na=False).tolist()

    def test_noise_labels_are_ignored(self):
        """
        Explanatory notes referring to the TSS or to other forms are recognized as noise.
        """
        labels = [
            "TSS ligne 27",
            'TSS ligne 3=""',
            'TSS ligne 4=""',
            "tss ligne",
            "Voir TSS ligne 12 et 13",
            "TSS line 5",
            "TSS row 27",
            "F3 pas F4 (pas TSS)",
            "F3 seulement (pas sur TSS)",
            " F3 seulement (pas sur TSS) ",
            "CL only (not in TSS)",
            "Wealth characteristics",
        ]
        self.assertEqual(self.is_noise(labels), [True] * len(labels))

    def test_real_labels_are_not_ignored(self):
        """
        Genuine wealth characteristic labels are not treated as noise.
        """
        labels = [
            "Taille du ménage",
            "Superficie cultivée (ha)",
            "Vaches: nombre possédé au début de l'année",
            "HH size",
            "F3 seulement",
        ]
        self.assertEqual(self.is_noise(labels), [False] * len(labels))


class WealthCharacteristicInstancesTestCase(TestCase):

    def test_get_wealth_characteristic_attributes_matches_characteristic_alias(self):
        """
        Labels can match aliases on simple WealthCharacteristic records directly.
        """
        WealthCharacteristicFactory(
            code="household size",
            aliases=["HH size"],
            has_product=False,
            has_unit_of_measure=False,
        )
        WealthCharacteristicFactory(
            code="adult females",
            name_en="Adult females",
            variable_type="float",
            aliases=["number of adult females", "no. adult females"],
            has_product=True,
            has_unit_of_measure=False,
        )
        lookup = WealthCharacteristicLookup()

        attributes = get_wealth_characteristic_attributes("hh size", {}, lookup)
        self.assertEqual(attributes["wealth_characteristic_id"], "household size")
        self.assertIsNone(attributes["product_id"])
        self.assertIsNone(attributes["unit_of_measure_id"])
        self.assertEqual(attributes["wealth_characteristic__has_product"], False)

        attributes = get_wealth_characteristic_attributes("no. adult females", {}, lookup)
        self.assertEqual(attributes["wealth_characteristic_id"], "adult females")
        self.assertIsNone(attributes["product_id"])
        self.assertIsNone(attributes["unit_of_measure_id"])
        self.assertEqual(attributes["wealth_characteristic__has_product"], True)

    def test_get_wealth_characteristic_attributes_prefers_configured_label(self):
        """
        WealthCharacteristicLabel metadata overrides a possible direct match.
        """
        lookup = Mock()
        label_attributes = {
            "status": WealthCharacteristicLabel.LabelStatus.IGNORE,
            "wealth_characteristic_id": None,
        }

        attributes = get_wealth_characteristic_attributes("ignore me", {"ignore me": label_attributes}, lookup)

        self.assertEqual(attributes, label_attributes)
        self.assertIsNot(attributes, label_attributes)
        lookup.get.assert_not_called()

    def test_get_wealth_characteristic_label_map_marks_ignore_labels_as_ignored(self):
        WealthCharacteristicLabel.objects.create(
            wealth_characteristic_label="Ignore me",
            status=WealthCharacteristicLabel.LabelStatus.IGNORE,
        )

        attributes = get_wealth_characteristic_label_map()["ignore me"]

        self.assertTrue(is_ignored_wealth_characteristic_label(attributes))
        self.assertEqual(attributes["status"], WealthCharacteristicLabel.LabelStatus.IGNORE)
        self.assertIsNone(attributes["wealth_characteristic_id"])

    @patch("pipelines.assets.wealth_characteristic.get_wealth_group_dataframe")
    def test_wealth_characteristic_instances_matches_alias_and_skips_ignored_rows_with_data(
        self, mock_get_wealth_group_dataframe
    ):
        livelihood_zone_baseline = LivelihoodZoneBaselineFactory()
        WealthGroupCategoryFactory(code="VP", name_en="Very Poor", aliases=["vp"])
        household_size = WealthCharacteristicFactory(
            code="household size",
            name_en="Household size",
            variable_type="float",
            aliases=["HH size", "Ignore me"],
            has_product=False,
            has_unit_of_measure=False,
        )
        WealthCharacteristicLabel.objects.create(
            wealth_characteristic_label="Ignore me",
            status=WealthCharacteristicLabel.LabelStatus.IGNORE,
        )

        partition_key = (
            f"TEST~{livelihood_zone_baseline.livelihood_zone_id}~"
            f"{livelihood_zone_baseline.reference_year_end_date.isoformat()}"
        )
        context = Mock()
        context.asset_partition_key_for_output.return_value = partition_key

        community_key = (
            livelihood_zone_baseline.livelihood_zone_id,
            livelihood_zone_baseline.reference_year_end_date.isoformat(),
            "Community 1",
        )
        baseline_key = [
            livelihood_zone_baseline.livelihood_zone_id,
            livelihood_zone_baseline.reference_year_end_date.isoformat(),
        ]
        mock_get_wealth_group_dataframe.side_effect = [
            pd.DataFrame(
                [
                    {
                        "bss_column": "C",
                        "wealth_group_category_original": "VP",
                        "wealth_group_category": "VP",
                        "livelihood_zone_baseline": baseline_key,
                        "community": community_key,
                        "district": "District 1",
                        "name": "Community 1",
                        "full_name": "Community 1",
                        "natural_key": baseline_key + ["VP", "Community 1"],
                    }
                ]
            ),
            pd.DataFrame(
                [
                    {
                        "bss_column": "B",
                        "full_name": "Community 1",
                        "wealth_group_category": "VP",
                    }
                ]
            ),
        ]

        wealth_characteristic_dataframe = pd.DataFrame(
            {
                "A": ["", "", "", "Ignore me", "HH size"],
                "B": ["", "", "", "VP", "VP"],
                "C": ["", "", "", 123, 8],
                "D": ["", "", "", "", ""],
                "E": ["", "", "", "", ""],
            }
        )
        livelihood_summary_dataframe = pd.DataFrame(
            {
                "A": ["h1", "h2", "h3", "h4", "h5", "h6"],
                "B": ["", "", "", 0, 0, 0],
            },
            index=[3, 4, 5, 6, 7, 8],
        )
        livelihood_summary_dataframe.loc[6, "A"] = "Total food"
        livelihood_summary_dataframe.loc[7, "A"] = "Total income"
        livelihood_summary_dataframe.loc[8, "A"] = "Total expenditure"

        output = wealth_characteristic_instances.node_def.compute_fn.decorated_fn(
            context=context,
            config=Mock(),
            wealth_characteristic_dataframe=wealth_characteristic_dataframe,
            livelihood_summary_dataframe=livelihood_summary_dataframe,
        )

        self.assertEqual(output.metadata["num_unrecognized_labels"].value, 0)
        self.assertEqual(output.metadata["num_wealth_group_characteristic_values"].value, 1)
        self.assertEqual(output.metadata["pct_rows_recognized"].value, 100)
        self.assertEqual(len(output.value["WealthGroupCharacteristicValue"]), 1)
        self.assertEqual(
            output.value["WealthGroupCharacteristicValue"][0]["wealth_characteristic_id"], household_size.pk
        )
        self.assertEqual(output.value["WealthGroupCharacteristicValue"][0]["bss_row"], 4)

    @patch("pipelines.assets.wealth_characteristic.get_wealth_group_dataframe")
    def test_wealth_characteristic_instances_creates_baseline_group_for_category_missing_from_first_community(
        self, mock_get_wealth_group_dataframe
    ):
        livelihood_zone_baseline = LivelihoodZoneBaselineFactory()
        WealthGroupCategoryFactory(code="VP", name_en="Very Poor", aliases=["vp"])
        WealthGroupCategoryFactory(code="P", name_en="Poor", aliases=["p"])
        characteristic = WealthCharacteristicFactory(code="household size", has_product=False)

        WealthCharacteristicLabel.objects.create(
            wealth_characteristic_label="HH size",
            status=WealthCharacteristicLabel.LabelStatus.COMPLETE,
            wealth_characteristic=characteristic,
        )

        partition_key = (
            f"TEST~{livelihood_zone_baseline.livelihood_zone_id}~"
            f"{livelihood_zone_baseline.reference_year_end_date.isoformat()}"
        )
        context = Mock()
        context.asset_partition_key_for_output.return_value = partition_key

        baseline_key = [
            livelihood_zone_baseline.livelihood_zone_id,
            livelihood_zone_baseline.reference_year_end_date.isoformat(),
        ]

        def community_key(name):
            return (
                livelihood_zone_baseline.livelihood_zone_id,
                livelihood_zone_baseline.reference_year_end_date.isoformat(),
                name,
            )

        # Community 1 (the first column, "C") only has a "VP" Wealth Group interview column, while Community 2
        # has both "VP" (column "D") and "P" (column "E") Wealth Group interview columns.
        mock_get_wealth_group_dataframe.side_effect = [
            pd.DataFrame(
                [
                    {
                        "bss_column": "C",
                        "wealth_group_category_original": "VP",
                        "wealth_group_category": "VP",
                        "livelihood_zone_baseline": baseline_key,
                        "community": community_key("Community 1"),
                        "district": "District 1",
                        "name": "Community 1",
                        "full_name": "Community 1",
                        "natural_key": baseline_key + ["VP", "Community 1"],
                    },
                    {
                        "bss_column": "D",
                        "wealth_group_category_original": "VP",
                        "wealth_group_category": "VP",
                        "livelihood_zone_baseline": baseline_key,
                        "community": community_key("Community 2"),
                        "district": "District 2",
                        "name": "Community 2",
                        "full_name": "Community 2",
                        "natural_key": baseline_key + ["VP", "Community 2"],
                    },
                    {
                        "bss_column": "E",
                        "wealth_group_category_original": "P",
                        "wealth_group_category": "P",
                        "livelihood_zone_baseline": baseline_key,
                        "community": community_key("Community 2"),
                        "district": "District 2",
                        "name": "Community 2",
                        "full_name": "Community 2",
                        "natural_key": baseline_key + ["P", "Community 2"],
                    },
                ]
            ),
            pd.DataFrame(
                [
                    {"bss_column": "B", "full_name": "Community 1", "wealth_group_category": "VP"},
                    {"bss_column": "C", "full_name": "Community 2", "wealth_group_category": "VP"},
                    {"bss_column": "D", "full_name": "Community 2", "wealth_group_category": "P"},
                ]
            ),
        ]

        wealth_characteristic_dataframe = pd.DataFrame(
            {
                "A": ["", "", "", "HH size", "HH size"],
                "B": ["", "", "", "VP", "P"],
                "C": ["", "", "", 8, ""],
                "D": ["", "", "", 8, 7],
                "E": ["", "", "", "", ""],
            }
        )
        livelihood_summary_dataframe = pd.DataFrame(
            {
                "A": ["h1", "h2", "h3", "h4", "h5", "h6"],
                "B": ["", "", "", 0, 0, 0],
            },
            index=[3, 4, 5, 6, 7, 8],
        )
        livelihood_summary_dataframe.loc[6, "A"] = "Total food"
        livelihood_summary_dataframe.loc[7, "A"] = "Total income"
        livelihood_summary_dataframe.loc[8, "A"] = "Total expenditure"

        output = wealth_characteristic_instances.node_def.compute_fn.decorated_fn(
            context=context,
            config=Mock(),
            wealth_characteristic_dataframe=wealth_characteristic_dataframe,
            livelihood_summary_dataframe=livelihood_summary_dataframe,
        )

        baseline_categories = {
            wealth_group["wealth_group_category"]
            for wealth_group in output.value["WealthGroup"]
            if wealth_group["community"] is None
        }
        self.assertEqual(baseline_categories, {"VP", "P"})

    @patch("pipelines.assets.wealth_characteristic.get_wealth_group_dataframe")
    def test_wealth_characteristic_instances_saves_zero_for_empty_baseline_wealth_groups(
        self, mock_get_wealth_group_dataframe
    ):
        """
        A Baseline Wealth Group without a numeric Summary value gets a 0, if another Baseline Wealth Group has one.
        A Baseline Wealth Group without any Summary values was never completed in the BSS, so it doesn't get 0 values.
        That includes a Wealth Group with only a household size, which is often filled in from the wealth breakdown.
        """
        livelihood_zone_baseline = LivelihoodZoneBaselineFactory()
        WealthGroupCategoryFactory(code="VP", name_en="Very Poor", aliases=["vp"])
        WealthGroupCategoryFactory(code="P", name_en="Poor", aliases=["p"])
        WealthGroupCategoryFactory(code="M", name_en="Middle", aliases=["m"])
        for code in ["cattle", "goats", "household size", "sheep"]:
            WealthCharacteristicFactory(
                code=code,
                variable_type=WealthCharacteristic.VariableType.NUM,
                aliases=[f"number of {code}"],
                has_product=False,
                has_unit_of_measure=False,
            )

        partition_key = (
            f"TEST~{livelihood_zone_baseline.livelihood_zone_id}~"
            f"{livelihood_zone_baseline.reference_year_end_date.isoformat()}"
        )
        context = Mock()
        context.asset_partition_key_for_output.return_value = partition_key

        baseline_key = [
            livelihood_zone_baseline.livelihood_zone_id,
            livelihood_zone_baseline.reference_year_end_date.isoformat(),
        ]
        # Columns C, D and E are the VP, P and M Wealth Group interviews, F is the Summary, and G and H are the Summary
        # min and max
        mock_get_wealth_group_dataframe.side_effect = [
            pd.DataFrame(
                [
                    {
                        "bss_column": column,
                        "wealth_group_category_original": category,
                        "wealth_group_category": category,
                        "livelihood_zone_baseline": baseline_key,
                        "community": (*baseline_key, "Community 1"),
                        "district": "District 1",
                        "name": "Community 1",
                        "full_name": "Community 1",
                        "natural_key": baseline_key + [category, "Community 1"],
                    }
                    for column, category in [("C", "VP"), ("D", "P"), ("E", "M")]
                ]
                + [{"bss_column": "F", "wealth_group_category": None, "community": None, "full_name": ""}]
            ),
            pd.DataFrame(
                [
                    {"bss_column": "B", "full_name": "Community 1", "wealth_group_category": "VP"},
                    {"bss_column": "C", "full_name": "Community 1", "wealth_group_category": "P"},
                    {"bss_column": "D", "full_name": "Community 1", "wealth_group_category": "M"},
                ]
            ),
        ]

        labels = ["number of cattle", "number of goats", "number of household size", "number of sheep"]
        wealth_characteristic_dataframe = pd.DataFrame(
            {
                "A": ["", "", ""] + [label for label in labels for _ in range(3)],
                "B": ["", "", ""] + ["VP", "P", "M"] * 4,
                "C": ["", "", "", 3, "", "", 0, "", "", 5, "", "", "", "", ""],
                "D": ["", "", "", "", "", "", "", 0, "", "", 6, "", "", "", ""],
                "E": ["", "", "", "", "", "", "", "", "", "", "", "", "", "", ""],  # M was never completed
                # Only VP has a Summary value for cattle, only P has one for sheep, and M only has a household size
                "F": ["", "", "", 3, "", "", 0, " ", "", 5, 6, 7, "", 2, ""],
                "G": ["", "", "", 2, "", "", "", "", "", "", "", "", "", "", ""],
                "H": ["", "", "", 4, "", "", "", "", "", "", "", "", "", "", ""],
            }
        )
        livelihood_summary_dataframe = pd.DataFrame(
            {
                "A": ["h1", "h2", "h3", "Total food", "Total income", "Total expenditure"],
                "B": ["", "", "", 0, 0, 0],
            },
            index=[3, 4, 5, 6, 7, 8],
        )

        output = wealth_characteristic_instances.node_def.compute_fn.decorated_fn(
            context=context,
            config=Mock(),
            wealth_characteristic_dataframe=wealth_characteristic_dataframe,
            livelihood_summary_dataframe=livelihood_summary_dataframe,
        )

        summary_values = {
            (value["wealth_characteristic_id"], value["wealth_group"][2]): (
                value["value"],
                value["min_value"],
                value["max_value"],
            )
            for value in output.value["WealthGroupCharacteristicValue"]
            if value["reference_type"] == WealthGroupCharacteristicValue.CharacteristicReference.SUMMARY
        }
        # P doesn't have cattle, so it gets 0 for the value, min_value and max_value, rather than null. Similarly, VP
        # doesn't have sheep, so it gets 0 for the value, but no min_value and max_value, because P doesn't have them.
        # Nobody has goats, so there are no values (i.e. N/A), and a missing household size is unknown rather than 0.
        # M doesn't have any Summary values apart from household size, so it doesn't get any 0 values.
        self.assertEqual(
            summary_values,
            {
                ("cattle", "VP"): (3, 2, 4),
                ("cattle", "P"): (0, 0, 0),
                ("sheep", "P"): (2, "", ""),
                ("sheep", "VP"): (0, "", ""),
                ("household size", "VP"): (5, "", ""),
                ("household size", "P"): (6, "", ""),
                ("household size", "M"): (7, "", ""),
            },
        )
        # The 0 value is for the Baseline Wealth Group
        zero_value = next(
            value
            for value in output.value["WealthGroupCharacteristicValue"]
            if value["wealth_characteristic_id"] == "cattle" and value["wealth_group"][2] == "P"
        )
        self.assertEqual(zero_value["wealth_group"], baseline_key + ["P", ""])
        self.assertEqual(
            zero_value["natural_key"],
            baseline_key + ["P", "cattle", WealthGroupCharacteristicValue.CharacteristicReference.SUMMARY, "", ""],
        )

    @patch("pipelines.assets.wealth_characteristic.get_wealth_group_dataframe")
    def test_wealth_characteristic_instances_ignores_category_columns_without_community(
        self, mock_get_wealth_group_dataframe
    ):
        """
        Columns with a Wealth Group Category but no Community name must not create duplicate Wealth Groups.
        """
        livelihood_zone_baseline = LivelihoodZoneBaselineFactory()
        WealthGroupCategoryFactory(code="VP", name_en="Very Poor", aliases=["vp"])
        WealthGroupCategoryFactory(code="P", name_en="Poor", aliases=["p"])
        characteristic = WealthCharacteristicFactory(code="household size", has_product=False)
        WealthCharacteristicLabel.objects.create(
            wealth_characteristic_label="HH size",
            status=WealthCharacteristicLabel.LabelStatus.COMPLETE,
            wealth_characteristic=characteristic,
        )

        partition_key = (
            f"TEST~{livelihood_zone_baseline.livelihood_zone_id}~"
            f"{livelihood_zone_baseline.reference_year_end_date.isoformat()}"
        )
        context = Mock()
        context.asset_partition_key_for_output.return_value = partition_key
        baseline_key = [
            livelihood_zone_baseline.livelihood_zone_id,
            livelihood_zone_baseline.reference_year_end_date.isoformat(),
        ]

        def wealth_group(bss_column, wealth_group_category, full_name):
            """
            Build a row of the dataframe returned by get_wealth_group_dataframe.
            A blank full_name represents a column without a Community, which has no Community instance.
            """
            return {
                "bss_column": bss_column,
                "wealth_group_category_original": wealth_group_category,
                "wealth_group_category": wealth_group_category,
                "livelihood_zone_baseline": baseline_key,
                "community": (baseline_key + [full_name]) if full_name else None,
                "district": "",
                "name": full_name,
                "full_name": full_name,
                "natural_key": baseline_key + [wealth_group_category or "", full_name],
            }

        mock_get_wealth_group_dataframe.side_effect = [
            # WB: Columns C and D are unused VP template columns without a Community, column E is a P interview.
            pd.DataFrame(
                [
                    wealth_group("C", "VP", ""),
                    wealth_group("D", "VP", ""),
                    wealth_group("E", "P", "Community 1"),
                    wealth_group("F", None, ""),
                    wealth_group("G", None, ""),
                    wealth_group("H", None, ""),
                ]
            ),
            # Data: Columns B and C are unused VP template columns, D is a P interview, E and F are the Baseline
            # summary columns, and G and H are a second block of calculated summary columns.
            pd.DataFrame(
                [
                    wealth_group("B", "VP", ""),
                    wealth_group("C", "VP", ""),
                    wealth_group("D", "P", "Community 1"),
                    wealth_group("E", "VP", ""),
                    wealth_group("F", "P", ""),
                    wealth_group("G", "VP", ""),
                    wealth_group("H", "P", ""),
                ]
            ),
        ]

        wealth_characteristic_dataframe = pd.DataFrame(
            {
                "A": ["", "", "", "HH size", "HH size"],
                "B": ["", "", "", "VP", "P"],
                "C": ["VP", "", "", "", ""],
                "D": ["VP", "", "", "", ""],
                "E": ["P", "District 1", "Community 1", "", 7],
                "F": ["", "summary", "", 8, 6],
                "G": ["", "", "", "", ""],
                "H": ["", "", "", "", ""],
            },
            index=[3, 4, 5, 6, 7],
        )
        # Row 3 contains the Wealth Group Category for the interview columns, but not for the summary columns,
        # which have the Wealth Group Category in Row 4.
        livelihood_summary_dataframe = pd.DataFrame(
            {
                "A": ["WEALTH GROUP", "District", "Village", "Total food", "Total income", "Total expenditure"],
                "B": ["VP", "", "", 0, 0, 0],
                "C": ["VP", "", "", 0, 0, 0],
                "D": ["P", "District 1", "Community 1", 0.9, 900, 800],
                "E": ["BASELINE", "VP", "", 0.5, 500, 400],
                "F": ["", "P", "", 1.1, 1100, 1000],
                "G": ["calculs automatiques", "VP", "", 0.6, 600, 450],
                "H": ["", "P", "", 1.2, 1200, 1100],
            },
            index=[3, 4, 5, 6, 7, 8],
        )

        output = wealth_characteristic_instances.node_def.compute_fn.decorated_fn(
            context=context,
            config=Mock(),
            wealth_characteristic_dataframe=wealth_characteristic_dataframe,
            livelihood_summary_dataframe=livelihood_summary_dataframe,
        )

        wealth_groups = {
            tuple(wealth_group["natural_key"]): wealth_group for wealth_group in output.value["WealthGroup"]
        }
        self.assertEqual(len(output.value["WealthGroup"]), len(wealth_groups), "Duplicate Wealth Groups")
        self.assertEqual(
            set(wealth_groups),
            {
                tuple(baseline_key + ["P", "Community 1"]),
                tuple(baseline_key + ["VP", ""]),
                tuple(baseline_key + ["P", ""]),
            },
        )
        # The Baseline Wealth Groups take their totals from the first summary column, and the Community Wealth
        # Group from its own interview column.
        self.assertEqual(wealth_groups[tuple(baseline_key + ["VP", ""])]["income"], 500)
        self.assertEqual(wealth_groups[tuple(baseline_key + ["P", ""])]["income"], 1100)
        self.assertEqual(wealth_groups[tuple(baseline_key + ["P", ""])]["expenditure"], 1000)
        self.assertEqual(wealth_groups[tuple(baseline_key + ["P", "Community 1"])]["income"], 900)
