import io

import openpyxl
import pandas as pd
from django.test import SimpleTestCase, TestCase

from baseline.tests.factories import LivelihoodZoneBaselineFactory
from pipelines.assets.key_parameter import (
    _get_formula_livelihood_strategies,
    _get_if_result,
    _get_livelihood_activity_groups,
)


def strategy(strategy_type: str, rows: list[int]) -> dict:
    """
    Return a minimal LivelihoodStrategy instance that starts at the first row and was read from every row.

    The keys of `row_sources` are strings, as they are after the instance has been saved by the JSON IO manager.
    """
    return {
        "strategy_type": strategy_type,
        "bss_sheet": "Data",
        "bss_row": rows[0],
        "attribute_rows": {"strategy_type": rows[0]} | {f"attribute_{row}": row for row in rows[1:]},
        "row_sources": {str(row): {"source": "test"} for row in rows},
    }


class GetFormulaLivelihoodStrategiesTestCase(SimpleTestCase):
    """
    Tests for following the Key Parameter formulas in the 'Summ' worksheet back to the 'Data' worksheet.

    The formulas are copied from the BSS template, e.g. CD30_14Nov24.xlsx.
    """

    @classmethod
    def setUpClass(cls):
        """
        Create a 'Summ' worksheet with English template labels and formulas that refer to French 'Data' rows.
        """
        super().setUpClass()
        summ = openpyxl.Workbook().active
        summ.title = "Summ"
        # Pig sales - local: the label chain ends at a template label, so follow the value formula
        summ["A1004"] = "=A771"
        summ["A771"] = "=A181"
        summ["A181"] = "Pig sales - local: no. sold"
        summ["C181"] = '=IF(Data!BE181="","",Data!BE181)'
        # Cows' milk - season 1: the kcals calculation also uses the butter rows directly, and the season 2 rows
        # indirectly via the % sold in C105, and the adjustment in column M refers to other rows.
        summ["A977"] = "=A692"
        summ["A692"] = "Cows' milk - season 1"
        summ["C692"] = "=SUM($C$110,M692)"
        summ["M692"] = "=Data!BE215"
        summ["C110"] = (
            '=IF(C105="","",(SUM(C90)*640-SUM(C91,C95)*(640-300*(C94=0))-SUM(C106,C107)*7865)/2100/365/C$40)'
        )
        summ["C105"] = "=SUM(C91,C99)/SUM(C90,C98)"
        summ["C90"] = "=C87*C88*C89"
        summ["C87"] = '=IF(Data!BE87="","",Data!BE87)'
        for row in [91, 94, 95, 99, 106, 107]:
            summ[f"C{row}"] = f'=IF(Data!BE{row}="","",Data!BE{row})'
        # Crops: the label refers directly to the 'Data' worksheet
        summ["A960"] = "=A386"
        summ["A386"] = '=IF(Data!A578="","",Data!A578)'
        # Pasted values
        summ["A1007"] = "Cattle sales - local: no. sold"
        summ["C1007"] = 0.186959449689495
        # Pig sales - export: the previous strategy has a calculated kcals_consumed that points at this row
        summ["A1003"] = "=A770"
        summ["A770"] = "=$A$178"
        summ["A178"] = "Pig sales - export: no. sold"
        summ["C178"] = '=IF(Data!BE178="","",Data!BE178)'
        # Goat and sheep local sales, which the template swaps if there are sheep but no goats. In older templates
        # only the values are swapped.
        swap = "=IF(AND(SUM(MAX(Data!$BE199:$BI199))=0,NOT(SUM(MAX(Data!$BE205:$BI205))=0)),"
        price_swap = "=IF(AND(SUM(MAX(Data!$BE200:$BI200))=0,NOT(SUM(MAX(Data!$BE206:$BI206))=0)),"
        summ["A1009"] = "=A776"
        summ["A776"] = "=$A$199"
        summ["A199"] = "Goat sales - local: no. sold"
        summ["C199"] = swap + "Data!BE205,Data!BE199)"
        summ["C200"] = price_swap + "Data!BE206,Data!BE200)"
        summ["C201"] = '=IF(SUM(C199)=0,"",C199*C200)'
        summ["A1011"] = "=A778"
        summ["A778"] = "=$A$205"
        summ["A205"] = "Sheep sales - local: no. sold"
        summ["C205"] = swap + "Data!BE199,Data!BE205)"
        summ["C206"] = price_swap + "Data!BE200,Data!BE206)"
        summ["C207"] = '=IF(SUM(C205)=0,"",C205*C206)'
        cls.summ = summ
        # In recent templates the labels are swapped too
        recent = openpyxl.Workbook().active
        recent.title = "Summ"
        recent["A1009"] = "=A776"
        recent["A776"] = "=$A$199"
        recent["A199"] = swap + "Data!A205,Data!A199)"
        recent["A1011"] = "=A778"
        recent["A778"] = "=$A$205"
        recent["A205"] = swap + "Data!A199,Data!A205)"
        cls.recent_summ = recent

        cls.meat = strategy("MeatProduction", [175, 176, 177])
        cls.meat["attribute_rows"]["kcals_consumed"] = 178
        cls.pig_export = strategy("LivestockSale", [178, 179, 180])
        cls.pig_local = strategy("LivestockSale", [181, 182, 183])
        cls.pig_other = strategy("LivestockSale", [215, 216, 217])
        cls.milk_season_1 = strategy("MilkProduction", [86, 87, 88, 89, 91, 94, 95])
        cls.milk_season_2 = strategy("MilkProduction", [96, 97, 99, 102, 103])
        cls.butter = strategy("ButterProduction", [105, 106, 107])
        cls.crop = strategy("CropProduction", [578, 579])
        cls.goat_local = strategy("LivestockSale", [199, 200, 201])
        cls.sheep_local = strategy("LivestockSale", [205, 206, 207])
        cls.livelihood_strategies = [
            cls.milk_season_1,
            cls.milk_season_2,
            cls.butter,
            cls.meat,
            cls.pig_export,
            cls.pig_local,
            cls.pig_other,
            cls.goat_local,
            cls.sheep_local,
            cls.crop,
        ]

    def test_label_chain_then_value_formula(self):
        """
        A template label in the 'Summ' worksheet is matched using the value formula for that row.
        """
        self.assertEqual(
            _get_formula_livelihood_strategies(self.summ, 1004, self.livelihood_strategies), [self.pig_local]
        )

    def test_shallowest_references_and_butter_are_ignored(self):
        """
        Indirect references to season 2, column M, and the butter included in the milk kcals don't add strategies.
        """
        self.assertEqual(
            _get_formula_livelihood_strategies(self.summ, 977, self.livelihood_strategies), [self.milk_season_1]
        )

    def test_label_refers_to_data(self):
        """
        A label that refers directly to the 'Data' worksheet is matched using that row.
        """
        self.assertEqual(_get_formula_livelihood_strategies(self.summ, 960, self.livelihood_strategies), [self.crop])

    def test_calculated_attribute_rows_are_ignored(self):
        """
        A calculated kcals_consumed that points at the first row of the next strategy doesn't match that row.
        """
        self.assertEqual(
            _get_formula_livelihood_strategies(self.summ, 1003, self.livelihood_strategies), [self.pig_export]
        )

    def test_swapped_values(self):
        """
        The goat and sheep local sales rows match their own strategy when only the values are swapped.
        """
        self.assertEqual(
            _get_formula_livelihood_strategies(self.summ, 1009, self.livelihood_strategies), [self.goat_local]
        )
        self.assertEqual(
            _get_formula_livelihood_strategies(self.summ, 1011, self.livelihood_strategies), [self.sheep_local]
        )

    def test_swapped_labels(self):
        """
        The goat and sheep local sales rows match their own strategy when the labels are swapped.
        """
        self.assertEqual(
            _get_formula_livelihood_strategies(self.recent_summ, 1009, self.livelihood_strategies), [self.goat_local]
        )
        self.assertEqual(
            _get_formula_livelihood_strategies(self.recent_summ, 1011, self.livelihood_strategies),
            [self.sheep_local],
        )

    def test_no_formulas(self):
        """
        Pasted values, or a workbook that can't be read, don't match any strategies.
        """
        self.assertEqual(_get_formula_livelihood_strategies(self.summ, 1007, self.livelihood_strategies), [])
        self.assertEqual(_get_formula_livelihood_strategies(None, 1004, self.livelihood_strategies), [])


class GetIfResultTestCase(SimpleTestCase):
    """
    Tests for resolving an IF to the result that applies when the condition is FALSE.
    """

    def test_blank_guard(self):
        """
        A blank guard resolves to the value.
        """
        self.assertEqual(_get_if_result('=IF(Data!BE181="","",Data!BE181)'), "=Data!BE181")
        self.assertEqual(_get_if_result('=IF(Data!A1<>"",Data!A1,"")'), "=Data!A1")

    def test_swap(self):
        """
        The goat and sheep swap resolves to the row's own 'Data' row, ignoring the condition.
        """
        self.assertEqual(
            _get_if_result(
                "=IF(AND(SUM(MAX(Data!$BE199:$BI199))=0,NOT(SUM(MAX(Data!$BE205:$BI205))=0)),Data!BE205,Data!BE199)"
            ),
            "=Data!BE199",
        )

    def test_nested(self):
        """
        A nested IF in the last result is also resolved.
        """
        self.assertEqual(_get_if_result('=IF(C1="","",IF(C2=0,0,SUM(C3,C4)))'), "=SUM(C3,C4)")

    def test_unchanged(self):
        """
        Formulas that aren't a single IF, or whose results don't refer to cells, are unchanged.
        """
        for formula in ["=SUM($C$110,M692)", '=IF(C1="","",C1)*2', '=SUM(IF(C1="",0,C1))', '=IF(C1>C2,"yes","")']:
            with self.subTest(formula=formula):
                self.assertEqual(_get_if_result(formula), formula)


class GetLivelihoodActivityGroupsTestCase(TestCase):
    """
    Tests for mapping the `see Data2` and `see Data3` labels in the 'Data' worksheet to the subtotal rows.
    """

    @classmethod
    def setUpTestData(cls):
        """
        Create a BSS whose 'Data' worksheet contains groups copied from the French templates.
        """
        rows = {
            # French template: the price row is labelled `revenu`, and the next row refers to 'Data2'
            1: ("Main d'oeuvre agricole (pre-récolte): voir Data2", None),
            2: ("nb  fois / mois", None),
            3: ("no. mois", None),
            4: ("prix par unité", None),
            5: ("revenu", None),
            6: ("revenus", '=IF(Data2!B39=0,"",Data2!B39)'),
            # Wild foods group that continues into the rows for `Autre nourriture: Autre`
            7: ("Cueillette -- voir Data 3", None),
            8: ("revenu (espèces)", '=IF(Data3!B45=0,"",Data3!B45)'),
            9: ("kcals (%)", '=IF(Data3!B46=0,"",Data3!B46)'),
            10: ("Autre nourriture: Autre", "Autre : indiquer"),
            11: ("kcals/kg", 3540),
            12: ("kcals (%)", 0.01),
            # The 'Data2' worksheet is named 'Data 2'
            13: ("Travaux des champs - voir prochaine feuille", None),
            14: ("revenu", """=IF(SUM('Data 2'!B120)>0, 'Data 2'!B120,"")"""),
            # Values instead of a formula that refers to 'Data3'
            15: ("Peche -- voir Data 3", None),
            16: ("revenu (espèces)", 0),
            17: ("kcals (%)", 0),
        }
        workbook = openpyxl.Workbook()
        worksheet = workbook.active
        worksheet.title = "Data"
        for row, (label, value) in rows.items():
            worksheet[f"A{row}"] = label
            worksheet[f"B{row}"] = value
        content = io.BytesIO()
        workbook.save(content)
        cls.livelihood_zone_baseline = LivelihoodZoneBaselineFactory(bss__data=content.getvalue())
        cls.livelihood_activity_dataframe = pd.DataFrame(
            {"A": [label for label, _ in rows.values()]}, index=list(rows)
        )
        cls.other_cash_income_dataframe = pd.DataFrame({"A": ["SUB-TOTAL", "SUB-TOTAL"]}, index=[39, 120])
        cls.wild_foods_dataframe = pd.DataFrame({"A": ["TOTAL REVENU CUEILLETTE", "TOTAL KCALS (%)"]}, index=[45, 46])

    def test_groups(self):
        """
        Rows without a formula and rows after the subtotal rows are ignored, and 'Data 2' matches 'Data2'.
        """
        groups, errors = _get_livelihood_activity_groups(
            self.livelihood_zone_baseline,
            self.livelihood_activity_dataframe,
            self.other_cash_income_dataframe,
            self.wild_foods_dataframe,
        )
        self.assertEqual(groups["Main d'oeuvre agricole (pre-récolte): voir Data2"]["income_subtotal_row"], 39)
        self.assertEqual(groups["Cueillette -- voir Data 3"]["income_subtotal_row"], 45)
        self.assertEqual(groups["Cueillette -- voir Data 3"]["percentage_kcals_subtotal_row"], 46)
        self.assertEqual(groups["Travaux des champs - voir prochaine feuille"]["income_subtotal_row"], 120)
        self.assertNotIn("Peche -- voir Data 3", groups)
        self.assertEqual(errors, ["No subtotal row in 'Data3' found for 'Peche -- voir Data 3' from 'Data'!A15"])
