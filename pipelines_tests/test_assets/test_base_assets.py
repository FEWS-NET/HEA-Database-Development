import io
import types

import openpyxl
from django.test import SimpleTestCase

from pipelines.assets.base import (
    PIPELINE_WORKSHEETS,
    get_bss_dataframe,
    get_workbook_metadata,
)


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
