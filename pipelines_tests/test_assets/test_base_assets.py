import io
import types

import openpyxl
from dagster import build_asset_context
from django.core.files.base import ContentFile
from django.test import SimpleTestCase, TestCase

from baseline.models import LivelihoodZoneBaselineCorrection
from baseline.tests.factories import LivelihoodZoneBaselineFactory
from common.tests.factories import UserFactory
from pipelines.assets.base import (
    PIPELINE_WORKSHEETS,
    corrected_files,
    get_bss_dataframe,
    get_workbook_metadata,
)
from pipelines.configs import BSSMetadataConfig


class GetBssDataframeTestCase(SimpleTestCase):
    """
    Tests for reading a worksheet from a BSS into a DataFrame.
    """

    @classmethod
    def setUpClass(cls):
        """
        Create a BSS whose 'Data2' worksheet is named 'Data 2'.
        """
        super().setUpClass()
        workbook = openpyxl.Workbook()
        worksheet = workbook.active
        worksheet.title = "Data 2"
        worksheet.append(["Other cash income"])
        worksheet.append([])
        worksheet.append(["WEALTH GROUP", "V.Poor", "BASELINE"])
        worksheet.append(["District/Ward number", "District 1", "Very Poor"])
        worksheet.append(["Village", "Village 1"])
        worksheet.append(["AGRICULTURAL LABOUR INCOME - CULTIVATION (PRE-HARVEST)"])
        worksheet.append(["no. people per HH", 1, 1])
        content = io.BytesIO()
        workbook.save(content)
        cls.content = content.getvalue()
        cls.config = types.SimpleNamespace(preview_rows=10)
        cls.start_strings = ["AGRICULTURAL LABOUR INCOME - CULTIVATION (PRE-HARVEST)"]

    def test_worksheet_name_with_space(self):
        """
        The 'Data2' worksheet is found when it is named 'Data 2'.
        """
        output = get_bss_dataframe(self.config, io.BytesIO(self.content), "Data2", self.start_strings)
        self.assertEqual(output.value.loc[7, "A"], "no. people per HH")

    def test_missing_worksheet(self):
        """
        A worksheet that isn't in the file returns an empty DataFrame.
        """
        output = get_bss_dataframe(self.config, io.BytesIO(self.content), "Data3", self.start_strings)
        self.assertTrue(output.value.empty)
        self.assertEqual(output.metadata["message"].value, "Worksheet not present in file")

    def test_workbook_metadata_worksheet_name_with_space(self):
        """
        The 'Data2' worksheet isn't reported as missing when it is named 'Data 2'.
        """
        metadata = get_workbook_metadata(self.content, None)
        self.assertEqual(metadata["missing_worksheets"], [name for name in PIPELINE_WORKSHEETS if name != "Data2"])


class CorrectedFilesTestCase(TestCase):
    """
    Tests for applying the corrections to an xlsx BSS.
    """

    @classmethod
    def setUpTestData(cls):
        """
        Create a BSS with a 'Data' worksheet.
        """
        workbook = openpyxl.Workbook()
        worksheet = workbook.active
        worksheet.title = "Data"
        worksheet.append(["Maize", 10])
        worksheet.append([None, 20])
        worksheet.append([None, 30])
        content = io.BytesIO()
        workbook.save(content)
        cls.baseline = LivelihoodZoneBaselineFactory(bss=ContentFile(content.getvalue(), name="bss.xlsx"))
        cls.partition_key = (
            f"Country~{cls.baseline.livelihood_zone.code}~{cls.baseline.reference_year_end_date.isoformat()}"
        )
        cls.author = UserFactory()

    def add_correction(self, worksheet_name: str, cell_range: str, previous_value, value):
        """
        Add a correction to the BSS.
        """
        LivelihoodZoneBaselineCorrection.objects.create(
            livelihood_zone_baseline=self.baseline,
            worksheet_name=worksheet_name,
            cell_range=cell_range,
            previous_value=previous_value,
            value=value,
            author=self.author,
            comment="Test correction",
        )

    def materialize(self):
        """
        Materialize the corrected_files asset for the BSS.
        """
        return corrected_files(build_asset_context(partition_key=self.partition_key), BSSMetadataConfig())

    def test_valid_corrections(self):
        """
        Valid corrections are applied to the BSS.
        """
        self.add_correction("Data", "A1", "Maize", "Sorghum")
        self.add_correction("Data", "A2:A3", "", "Sorghum")
        output = self.materialize()
        self.assertEqual(output.metadata["num_corrections"].value, 2)
        worksheet = openpyxl.load_workbook(output.value)["Data"]
        self.assertEqual([worksheet[cell].value for cell in ["A1", "A2", "A3", "B1"]], ["Sorghum"] * 3 + [10])

    def test_cell_errors_listed_per_range_are_limited(self):
        """
        Only the first 20 failed cells in a range are listed, followed by a count of the others.
        """
        self.add_correction("Data", "D1:D25", "Maize", "Sorghum")
        with self.assertRaises(ValueError) as cm:
            self.materialize()
        lines = str(cm.exception).splitlines()
        self.assertEqual(lines[1], "Correction to 'Data'!D1:D25: 25 of 25 cells failed:")
        self.assertEqual(
            lines[2], "  'Data'!D1: unexpected prior value in source BSS, value found ``, expected `Maize`."
        )
        self.assertEqual(len(lines), 23)
        self.assertEqual(lines[-1], "  ... and 5 more")

    def test_all_errors_reported(self):
        """
        Every invalid correction is reported, not just the first one.
        """
        self.add_correction("Data", "A1", "Maize", "Sorghum")
        self.add_correction("Data", "B1", 99, 5)
        self.add_correction("Data", "B2:B3", 20, 0)
        self.add_correction("Data", "1A", "", 0)
        self.add_correction("Summ", "A1", "", 0)
        self.add_correction("Data", "A1:XFD1048576", "", 0)
        self.add_correction("Data", "C:C", "", 0)
        with self.assertRaises(ValueError) as cm:
            self.materialize()
        self.assertEqual(
            str(cm.exception),
            f"Found 6 errors applying 7 corrections to BSS `{self.partition_key}`:\n"
            "Correction to 'Data'!1A: invalid cell range: 1A is not a valid coordinate or range\n"
            "Correction to 'Data'!A1:XFD1048576: range covers 17,179,869,184 cells, more than the 100 allowed.\n"
            "Correction to 'Data'!B1: unexpected prior value in source BSS, value found `10`, expected `99`.\n"
            "Correction to 'Data'!B2:B3: 1 of 2 cells failed:\n"
            "  'Data'!B3: unexpected prior value in source BSS, value found `30`, expected `20`.\n"
            "Correction to 'Data'!C:C: whole rows or columns cannot be corrected, "
            "the range must cover at most 100 cells.\n"
            "Correction to 'Summ'!A1: worksheet `Summ` not found in the BSS.",
        )
