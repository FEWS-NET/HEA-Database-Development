"""
Dagster assets related to key parameters read from the key parameters analysis section of the Summ worksheet in a BSS.

The Key Parameters section is typically between rows 931 and 1025 of the Summ worksheet.

An example of relevant rows from the worksheet:
    |     | A                                                              | B   | C                       | D                       | E                       | F                     | G   | H                                                                        | I                      | J                     | K                      | L   | M                     | N                      |
    |----:|:---------------------------------------------------------------|:----|:------------------------|:------------------------|:------------------------|:----------------------|:----|:-------------------------------------------------------------------------|:-----------------------|:----------------------|:-----------------------|:----|:----------------------|:-----------------------|
    |   1 | HEA BASELINES NE NIGERIA                                       |     | Borno-Yobe-Bauchi Millet, Cowpeas, Groundnuts and Sesame Livelihood Zone    |                       |     | Borno-Yobe-Bauchi Millet, Cowpeas, Groundnuts and Sesame Livelihood Zone |                        |                       |                        |     |                       |                        |
    |   2 |                                                                |     | SUMMARY                 |                         |                         |                       |     | RESPONSE                                                                 |                        |                       |                        |     |                       |                        |
    |   3 | WEALTH GROUP                                                   |     | BASELINE                |                         |                         |                       |     | MAXIMIUM (or MINIMUM)                                                    |                        |                       |                        |     | EXPANDABILITY         |                        |
    |   4 |                                                                |     | Very Poor               | Poor                    | Middle                  | B/Off                 |     | Very Poor                                                                | Poor                   | Middle                | B/Off                  |     | Very Poor             | Poor                   |
    |   5 | Village/settlement                                             |     |                         |                         |                         |                       |     |                                                                          |                        |                       |                        |     |                       |                        |
    |   6 | Interview number                                               |     |                         |                         |                         |                       |     |                                                                          |                        |                       |                        |     |                       |                        |
    |   7 | Interviewers                                                   |     |                         |                         |                         |                       |     |                                                                          |                        |                       |                        |     |                       |                        |
    |   8 | Reference year                                                 |     |                         |                         |                         |                       |     |                                                                          |                        |                       |                        |     |                       |                        |
    |   9 | Currency                                                       |     | Naira                   | Naira                   | Naira                   | Naira                 |     | Cross-check of totals vs. Data sheet                                     |                        |                       |                        |     |                       |                        |
    | 931 | Key parameters analysis                                        |     |                         |                         |                         |                       |     |                                                                          |                        |                       |                        |     |                       |                        |
    | 932 | cut-off for significance (% kcals)                             |     | 0.05                    |                         |                         |                       |     |                                                                          |                        |                       |                        |     |                       |                        |
    | 933 |                                                                |     | VP                      | P                       | M                       | BO                    |     | VP                                                                       | P                      | M                     | BO                     |     |                       |                        |
    | 934 | cost of 100% kcals                                             |     | 407102.8443973635       | 523417.9427966102       | 639733.0411958569       | 930520.7871939737     |     |                                                                          |                        |                       |                        |     |                       |                        |
    | 935 |                                                                |     |                         |                         |                         |                       |     |                                                                          |                        |                       |                        |     | key parameter?        |                        |
    | 936 | CROPS:                                                         |     |                         |                         |                         |                       |     |                                                                          |                        |                       |                        |     | quant.                | price                  |
    | 937 | Green crops season 1 Season 1: no of months                    |     | 0                       | 0                       | 0                       | 0                     |     |                                                                          |                        |                       |                        |     |                       |                        |
    | 938 | Green crops season 2 Season 2: no of months                    |     | 0                       | 0                       | 0                       | 0                     |     |                                                                          |                        |                       |                        |     |                       |                        |
    | 939 | Maize: kg produced                                             |     | 0                       | 0                       | 0                       | 0                     |     | 0                                                                        | 0                      | 0                     | 0                      |     |                       |                        |
    | 940 | Rice - rainfed (paddy): kg produced                            |     | 0                       | 0                       | 0                       | 0.19558939736191064   |     | 0                                                                        | 0                      | 0                     | 0.19558939736191064    |     | yes                   | yes                    |
    | 941 | Rice - irrigated (paddy): kg produced                          |     | 0                       | 0                       | 0                       | 0                     |     | 0                                                                        | 0                      | 0                     | 0                      |     |                       |                        |
    | 942 | Wheat - irrigated: kg produced                                 |     | 0                       | 0                       | 0                       | 0                     |     | 0                                                                        | 0                      | 0                     | 0                      |     |                       |                        |
    | 943 | Sorghum: kg produced                                           |     | 0.172024974373311       | 0.20584184967746613     | 0.8336594911937378      | 1.0203644814090018    |     | 0.03868801266499331                                                      | 0.016717042509565013   | 0.3446750219244859    | 0.4696294870722799     |     | yes                   | yes                    |
    | 944 | Millet: kg produced                                            |     | 0.20296337713167462     | 0.228897586431833       | 0.7318982387475538      | 0.9146037181996086    |     | 0.02923094290243939                                                      | 0.02760700163008165    | 0.38406645300157      | 0.5168073691832024     |     | yes                   | yes                    |
    | 945 | Cowpeas: kg produced                                           |     | 0.06833380589031189     | 0.09697290037786516     | 0.2896138467999658      | 0.29555319326754326   |     | 0.050662873727967433                                                     | 0.07164446789813576    | 0.22509389186905202   | 0.22971007519839778    |     | yes                   | yes                    |
    | 946 | Groundnuts (dried): kg produced                                |     | 0.009235995404468244    | 0.062445662111119904    | 0.48641636424982376     | 0.37687617111023053   |     | 0.009235995404468244                                                     | 0.056570471852368      | 0.44315359961719614   | 0.3433561124018156     |     | yes                   | yes                    |
    | 947 | Soybeans: kg produced                                          |     | 0                       | 0                       | 0                       | 0                     |     | 0                                                                        | 0                      | 0                     | 0                      |     |                       |                        |
    | 948 | Sesame: no. local meas.                                        |     | 0                       | 0.03152356587517974     | 0.25498917438291047     | 0.25523341688710866   |     | 0                                                                        | 0.0319438800868488     | 0.25498917438291047   | 0.25523341688710866    |     | yes                   | yes                    |
    | 949 | Bambara nuts: no. local meas.                                  |     | 0                       | 0                       | 0.10121409373972998     | 0.06958468944606436   |     | 0                                                                        | 0                      | 0.10121409373972998   | 0.06958468944606436    |     | yes                   | yes                    |
    | 950 | Sweet potatoes: no. local meas.                                |     | 0                       | 0                       | 0.04501478961630541     | 0                     |     | 0                                                                        | 0                      | 0.04298668073888146   | 0                      |     |                       |                        |
    | 951 | Watermelon: no. local meas.                                    |     | 0                       | 0                       | 0.046894560806052504    | 0.12896004221664437   |     | 0                                                                        | 0                      | 0.046894560806052504  | 0.12896004221664437    |     | yes                   | yes                    |
    | 952 | Cassava (fresh): no. local meas.                               |     | 0                       | 0                       | 0                       | 0                     |     | 0                                                                        | 0                      | 0                     | 0                      |     |                       |                        |
    | 953 | Yams (fresh): no. local meas.                                  |     | 0                       | 0                       | 0                       | 0                     |     | 0                                                                        | 0                      | 0                     | 0                      |     |                       |                        |
    | 954 | Other crop: Cocoyams                                           |     | 0                       | 0                       | 0                       | 0                     |     | 0                                                                        | 0                      | 0                     | 0                      |     |                       |                        |
    | 955 | Other crop: Citrus fruits                                      |     | 0                       | 0                       | 0                       | 0                     |     | 0                                                                        | 0                      | 0                     | 0                      |     |                       |                        |
"""

import functools
import json
import os
from collections import defaultdict

import django
import openpyxl
import pandas as pd
from dagster import AssetExecutionContext, MetadataValue, Output, asset
from openpyxl.formula.tokenizer import Token, Tokenizer, TokenizerError

from ..configs import BSSMetadataConfig
from ..partitions import bss_instances_partitions_def
from .base import get_bss_dataframe
from .fixtures import validate_instances
from .livelihood_activity import (
    SEE_OTHER_WORKSHEET_LABEL_PATTERN,
    get_all_label_attributes,
)

# set the default Django settings module
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "hea.settings.production")

# Configure Django with our custom settings before importing any Django classes
django.setup()

from baseline.models import LivelihoodZoneBaseline  # NOQA: E402
from metadata.models import ActivityLabel  # NOQA: E402
from pipelines.utils import (  # NOQA: E402
    get_cell_formula,
    get_errors_metadata,
    get_formula_references,
)


def _get_group_livelihood_strategies(group: dict, livelihood_strategies: list[dict]) -> list[dict]:
    """
    Return the Livelihood Strategies from a detail worksheet that belong to a `see Data2` or `see Data3` group.

    The strategies are matched using the subtotal row rather than the subtotal label,
    because many BSSs reuse the same subtotal label for several sections, e.g. `SUB-TOTAL` for every section in
    'Data2', or `TOTAL KCALS (%)` for both the wild foods and the fishing sections in 'Data3'. Matching on the
    label would link the group to the strategies from all of those sections.
    """
    subtotal_row_keys = ("income_subtotal_row", "percentage_kcals_subtotal_row")
    return [
        strategy
        for strategy in livelihood_strategies
        if any(group.get(key) is not None and strategy.get(key) == group.get(key) for key in subtotal_row_keys)
    ]


def _get_if_arguments(tokens: list[Token]) -> list[list[Token]] | None:
    """
    Return the tokens for each argument of a formula that consists of a single IF function, e.g. `=IF(a,b,c)`.

    Returns None if the formula is not a single IF function, e.g. `=SUM(C1)`, `=IF(a,b,c)*2` or `=SUM(IF(a,b,c))`.
    """
    if not tokens or tokens[0].type != Token.FUNC or tokens[0].value.upper() != "IF(":
        return None
    arguments = [[]]
    depth = 0
    for i, token in enumerate(tokens[1:], start=1):
        if token.subtype == Token.OPEN:
            depth += 1
        elif token.subtype == Token.CLOSE:
            if depth == 0:
                # This closes the IF, so the formula is a single IF only if this is the last token
                return arguments if i == len(tokens) - 1 else None
            depth -= 1
        elif depth == 0 and token.type == Token.SEP and token.subtype == Token.ARG:
            arguments.append([])
            continue
        arguments[-1].append(token)
    return None


def _get_if_result(formula: str) -> str:
    """
    Return the part of a formula that a Key Parameter label or value comes from, ignoring the condition of an IF.

    If the formula is a single IF, return its last result that refers to a cell, i.e. the result that applies when
    the condition is FALSE, and repeat for a nested IF. Otherwise, return the formula unchanged.

    The BSS template uses IF in two ways:

    1. To return a blank instead of an empty or zero value, e.g. `Summ!C181` is
       `=IF(Data!BE181="","",Data!BE181)`, and `Summ!C201` is `=IF(SUM(C199)=0,"",C199*C200)`. The result we need
       is the last argument, and the condition only refers to the same cells, or to cells that we don't want to
       follow. For example, in `Summ!C110`, which is
       `=IF(C105="","",(SUM(C90)*640-SUM(C91,C95)*(640-300*(C94=0))-SUM(C106,C107)*7865)/2100/365/C$40)`, the
       condition refers to `Summ!C105` (% milk sold), which refers to the season 2 milk rows.

    2. To swap the local goat sales and the local sheep sales, which must be resolved, otherwise both Key Parameter
       rows match both Livelihood Strategies. For example, `Summ!C199` (goat sales - local: no. sold) is
       `=IF(AND(SUM(MAX(Data!$BE199:$BI199))=0,NOT(SUM(MAX(Data!$BE205:$BI205))=0)),Data!BE205,Data!BE199)`, and
       `Summ!C205` (sheep sales - local: no. sold) is the same with the results reversed. The price rows,
       `Summ!C200` and `Summ!C206`, and in recent templates the labels, `Summ!A199` and `Summ!A205`, are swapped in
       the same way. The Key Parameter rows for goat and sheep local sales, typically `Summ!A1009` and `Summ!A1011`,
       refer to these rows via `Summ!A776` and `Summ!A778`.
       The swap is needed because the expandability calculation in `Summ!H199` pools goats and sheep, using
       `SUM(C199,C205)`, and values the pooled sales at the price in `Summ!C200`. `Summ!H205` is blank. If there
       are sheep but no goats, the swap moves the sheep into row 199 so that the pooled sales get the sheep price.
       The condition is FALSE unless there are sheep but no goats, and then each row refers to its own 'Data' row,
       which is the last result. So following the last result resolves `Summ!C199` to `Data!BE199` (goats) and
       `Summ!C205` to `Data!BE205` (sheep).

    shortcut: if a BSS has sheep but no goats, then the condition is TRUE, but we still resolve the Key Parameter for
    `Summ!A1009` to the goat row instead of the sheep row. No BSS met that condition in November 2026. To support
    it, evaluate the condition using the values from the 'Data' worksheet.
    """
    try:
        tokens = Tokenizer(formula).items
    except TokenizerError:
        return formula
    while arguments := _get_if_arguments(tokens):
        results = [
            argument
            for argument in arguments[1:]
            if any(token.type == Token.OPERAND and token.subtype == Token.RANGE for token in argument)
        ]
        if not results:
            # None of the results refer to a cell, e.g. `=IF(C1009>C$932,"yes","")`, so keep the whole formula
            break
        tokens = results[-1]
    return "=" + "".join(token.value for token in tokens)


def _get_key_parameter_data_rows(summ_worksheet, row: int) -> set[int]:
    """
    Return the rows in the 'Data' worksheet that a Key Parameter row in the 'Summ' worksheet is calculated from.

    The label in column A of a Key Parameter row refers, possibly via intermediate rows, either to a label in the
    'Data' worksheet, or to a label in the upper part of the 'Summ' worksheet that mirrors the 'Data' worksheet, e.g.
    `Summ!A1004` is `=A771`, `Summ!A771` is `=A181` and `Summ!A181` is `Pig sales - local: no. sold`. Those mirror
    labels are template text and are often in English even when the 'Data' worksheet is in French, so in that case
    we follow the formula in column C of the mirror row back to the 'Data' worksheet instead, e.g. `Summ!C181` is
    `=IF(Data!BE181="","",Data!BE181)`.

    Only the 'Data' rows from the shallowest level of references are returned, because the deeper references are
    indirect inputs. For example, the kcals for `Cows' milk - season 1` reach the season 1 milk rows at one level and
    the season 2 milk rows at a deeper level.

    Formulas that are a single IF are resolved to their last result before following the references, see
    `_get_if_result`. This is required for the goat and sheep local sales rows, which the template swaps using an IF.
    """
    # Follow the label in column A, e.g. `Summ!A1004` is `=A771`, so continue with `Summ!A771`, which is `=A181`.
    seen = set()
    while (formula := get_cell_formula(summ_worksheet, f"A{row}")) and row not in seen:
        seen.add(row)
        # Resolve the IF, so that a label that the template swaps refers to a single 'Data' row
        references = get_formula_references(_get_if_result(formula), default_sheet="Summ")
        if data_rows := {
            reference["start_row"]
            for reference in references
            if reference["sheet"] == "Data" and reference["start_col"] == "A"
        }:
            # The label comes from the 'Data' worksheet, e.g. `Summ!A386` is `=IF(Data!A578="","",Data!A578)`, so
            # return {578}. A swapped label returns its own row, e.g. `Summ!A205` is
            # `=IF(AND(SUM(MAX(Data!$BE199:$BI199))=0,...),Data!A199,Data!A205)`, so return {205}.
            return data_rows
        summ_rows = {
            reference["start_row"]
            for reference in references
            if reference["sheet"] == "Summ" and reference["start_col"] == "A"
        }
        if len(summ_rows) != 1:
            # The label isn't a simple reference to another label, e.g. it is `=CONCATENATE("Travail: ",Check!B79)`
            # or combines several labels, so we can't tell which row it comes from.
            return set()
        row = summ_rows.pop()

    # The loop ended because `Summ!A{row}` isn't a formula. Either it is a template label from the upper part of the
    # 'Summ' worksheet, e.g. `Summ!A181` is `Pig sales - local: no. sold`, or the formulas in the Key Parameter row
    # have been replaced with values, e.g. `Summ!A1004` is `Pig sales - local: no. sold` and `Summ!C1004` is `0`, in
    # which case the loop below doesn't find any formulas either, and returns an empty set.
    # Now follow the value formulas in column C, which contains the values for the Very Poor Wealth Group in the
    # Baseline scenario. Stay in column C, so we don't follow other calculations in the same row, e.g. the adjustments
    # in column M.
    summ_rows = {row}
    seen = set()
    while summ_rows:
        seen |= summ_rows
        data_rows = set()
        next_summ_rows = set()
        for summ_row in summ_rows:
            formula = get_cell_formula(summ_worksheet, f"C{summ_row}")
            # Resolve the IF, so that a value that the template swaps refers to a single 'Data' row, e.g.
            # `Summ!C199` (goat sales - local) resolves to `Data!BE199` and not to `Data!BE205` (sheep sales - local)
            references = get_formula_references(_get_if_result(formula), default_sheet="Summ") if formula else []
            for reference in references:
                if reference["sheet"] == "Data":
                    data_rows.update(range(reference["start_row"], reference["end_row"] + 1))
                elif reference["sheet"] == "Summ" and reference["start_col"] == "C" and not reference["is_range"]:
                    next_summ_rows.add(reference["start_row"])
        if data_rows:
            # This level of references reached the 'Data' worksheet, so return those rows without following the
            # deeper references.
            # For example, `Summ!C181` is `=IF(Data!BE181="","",Data!BE181)`, so return {181}. For
            # `Cows' milk - season 1`, `Summ!C692` is `=SUM($C$110)`, and `Summ!C110` is
            # `=IF(C105="","",(SUM(C90)*640-SUM(C91,C95)*(640-300*(C94=0))-SUM(C106,C107)*7865)/2100/365/C$40)`.
            # At the next level `Summ!C91` is `=IF(Data!BE91="","",Data!BE91)`, and similarly for C94, C95, C106
            # and C107, so return {91, 94, 95, 106, 107}. `Summ!C105` (% sold), which refers to the season 2 cells,
            # is only in the condition of the IF, so it isn't followed.
            return data_rows
        summ_rows = next_summ_rows - seen
    # The loop ended because no 'Data' rows were found, e.g. the formulas have been replaced with values, or
    # they only refer to other worksheets, such as `Summ!C40`, which is `=IF(WB!BL15="","",WB!BL15)`.
    return set()


def _get_formula_livelihood_strategies(summ_worksheet, row: int, livelihood_strategies: list[dict]) -> list[dict]:
    """
    Return the Livelihood Strategies from the 'Data' worksheet that a Key Parameter row is calculated from.

    The strategies are found by following the formulas from the 'Summ' worksheet in the original BSS back to the
    rows in the 'Data' worksheet, and then finding the strategies whose `row_sources` contain those rows.

    We use `row_sources` rather than `attribute_rows`, because `row_sources` only contains the rows that the strategy
    was read from, whereas `attribute_rows` also records the current row for attributes that are inferred, e.g. a
    calculated `kcals_consumed` points at the first row of the next strategy. Materializations of
    `livelihood_activity_instances` from before November 2026 don't contain `row_sources`, and so don't match.
    """
    if summ_worksheet is None:
        return []
    data_rows = _get_key_parameter_data_rows(summ_worksheet, row)
    matches = [
        strategy
        for strategy in livelihood_strategies
        # The JSON IO manager saves the keys of row_sources as strings
        if data_rows & {int(source_row) for source_row in strategy.get("row_sources", {})}
    ]
    # The milk kcals in the 'Summ' worksheet include the kcals from the butter made from that milk
    if any(strategy["strategy_type"] == "MilkProduction" for strategy in matches):
        matches = [strategy for strategy in matches if strategy["strategy_type"] != "ButterProduction"]
    return matches


def _get_livelihood_activity_groups(
    livelihood_zone_baseline: LivelihoodZoneBaseline,
    livelihood_activity_dataframe: pd.DataFrame,
    other_cash_income_dataframe: pd.DataFrame,
    wild_foods_dataframe: pd.DataFrame,
) -> tuple[dict[str, dict], list[str]]:
    """
    Create a map of labels from the 'Data' worksheet ending in `see Data2` or `see Data3` to the subtotal rows in those worksheets.

    The labels are recognized using SEE_OTHER_WORKSHEET_LABEL_PATTERN, which also supports French labels, e.g.
    `Main d'oeuvre (récolte) -- voir Data2`, and labels with a trailing note, e.g. `Auto-emploi -- voir Data2 (fish
    farming)`.

    Returns a dictionary of groups and a list of errors encountered during processing.

    This map is created by reading the formulae from column B in the 'Data' worksheet to identify the source rows in
    the 'Data2' or 'Data3' worksheet. It uses openpyxl to read the original file to access the formulae.

    Rows without a formula in column B are ignored, and only the first subtotal row for each attribute is used. For
    example, in the French template the labels in `Data!A582:A585` are one row higher than in the English template,
    so the price row `Data!A585` is labelled `revenu`, and the income row with the formula that refers to 'Data2' is
    `Data!A586`. And the group for `Cueillette -- voir Data 3` continues into the rows for `Autre nourriture: Autre`,
    because that label isn't recognized as the start of a new Livelihood Strategy. A group is only an error if it
    doesn't have any subtotal rows.

    Note that because openpyxl can't read .xls files, and xlrd can't read formulae, this function only works
    for .xlsx files.
    """
    with livelihood_zone_baseline.bss.open() as original_file:
        try:
            original_workbook = openpyxl.load_workbook(original_file, data_only=False)
        except Exception:
            # Original file can't be read, so it is probably an unsupported format like .xls.
            return {}, []

    all_label_attributes = get_all_label_attributes(
        livelihood_activity_dataframe["A"],
        ActivityLabel.LivelihoodActivityType.LIVELIHOOD_ACTIVITY,
        livelihood_zone_baseline.livelihood_zone.country_id,
        livelihood_zone_baseline.livelihood_zone_id,
    )

    subtotal_attributes = ("income", "percentage_kcals")

    def finalize_group(group, row_errors):
        """
        Save the group if it has at least one subtotal row and no errors, otherwise save the errors.
        """
        if not row_errors and not any(f"{attribute}_subtotal_row" in group for attribute in subtotal_attributes):
            row_errors.append(
                "No subtotal row in '%s' found for '%s' from 'Data'!A%s"
                % (group["detail_sheet"], group["summary_label"], group["summary_row"])
            )
        if not row_errors:
            groups[group["summary_label"]] = group
        else:
            errors.extend(row_errors)

    group = None
    group_errors = []
    groups = {}
    errors = []
    for row in livelihood_activity_dataframe.index:
        label = (
            livelihood_activity_dataframe.loc[row, "A"].strip() if livelihood_activity_dataframe.loc[row, "A"] else ""
        )
        label_attributes = all_label_attributes.loc[row]
        match = SEE_OTHER_WORKSHEET_LABEL_PATTERN.match(label)
        if group and (label_attributes["is_start"] or match):
            # Finalize the previous group before starting a new one
            finalize_group(group, group_errors)
            group = None
            group_errors = []
        if match:
            # This is the start of a summary group that references a detail sheet.
            summary_label = label
            # Labels that refer to the 'prochaine feuille' (next worksheet) don't specify the detail sheet, but the
            # worksheet following Data is always Data2. Normalize the case and spacing, e.g. 'data 3' to 'Data3'.
            detail_sheet = (match.group("detail_sheet") or "Data2").replace(" ", "").capitalize()
            detail_dataframe = other_cash_income_dataframe if detail_sheet == "Data2" else wild_foods_dataframe
            group = {
                "summary_label": summary_label,
                "summary_row": row,
                "detail_sheet": detail_sheet,
            }
        elif group:
            # We are within a summary group, so look for rows for the summary attributes.
            attribute = label_attributes["attribute"]
            # Only use the first subtotal row for each attribute, because the group may continue into the rows for
            # the next Livelihood Strategy, e.g. `Autre nourriture: Autre` after `Cueillette -- voir Data 3`.
            if attribute in subtotal_attributes and f"{attribute}_subtotal_row" not in group:
                # Find the referenced subtotal row from the formula in the summary row in the Data worksheet,
                # using the original workbook to access the actual formula. Ignore rows without a formula, e.g. the
                # French template has a price row labelled `revenu` in `Data!A585`, before the `revenus` row in
                # `Data!A586` that refers to 'Data2'.
                if formula := get_cell_formula(original_workbook["Data"], f"B{row}"):
                    references = get_formula_references(formula, default_sheet="Data")
                    for reference in references:
                        # Some BSSs name the worksheet 'Data 2', e.g. `=IF(SUM('Data 2'!B120)>0, 'Data 2'!B120,"")`
                        if reference["sheet"].replace(" ", "") == detail_sheet:
                            group[f"{attribute}_subtotal_row"] = reference["start_row"]
                            group[f"{attribute}_subtotal_label"] = detail_dataframe.loc[reference["start_row"], "A"]
                            break

                    if f"{attribute}_subtotal_row" not in group:
                        group_errors.append(
                            "Missing '%s' subtotal row in '%s' for '%s' from 'Data'!A%s"
                            % (attribute, detail_sheet, label, row)
                        )
                    if f"{attribute}_subtotal_label" not in group:
                        group_errors.append(
                            "Missing '%s' subtotal label in '%s' for '%s' from 'Data'!A%s"
                            % (attribute, detail_sheet, label, row)
                        )
        if group and row == livelihood_activity_dataframe.index[-1]:
            # Finalize the last group, if necessary.
            finalize_group(group, group_errors)

    return groups, errors


@asset(partitions_def=bss_instances_partitions_def, io_manager_key="json_io_manager")
def livelihood_activity_groups(
    context: AssetExecutionContext,
    config: BSSMetadataConfig,
    livelihood_activity_dataframe: pd.DataFrame,
    other_cash_income_dataframe: pd.DataFrame,
    wild_foods_dataframe: pd.DataFrame,
) -> Output[dict]:
    """
    Map of Data worksheet labels ending in `see Data2` or `see Data3` to the subtotal rows in those worksheets.
    """
    partition_key = context.asset_partition_key_for_output()
    livelihood_zone_baseline = LivelihoodZoneBaseline.objects.get_by_natural_key(*partition_key.split("~")[1:])
    groups, errors = _get_livelihood_activity_groups(
        livelihood_zone_baseline,
        livelihood_activity_dataframe,
        other_cash_income_dataframe,
        wild_foods_dataframe,
    )

    metadata = {
        "num_groups": len(groups),
        "preview": MetadataValue.md(f"```json\n{json.dumps(groups, indent=4, ensure_ascii=False)}\n```"),
    }
    if errors:
        if config.strict:
            raise RuntimeError(
                "Unable to map livelihood activity groups in BSS %s:\n%s" % (partition_key, "\n".join(errors))
            )
        context.log.warning(
            "Unable to map livelihood activity groups in BSS %s:\n%s" % (partition_key, "\n".join(errors))
        )
        metadata["errors"] = get_errors_metadata(errors)

    return Output(groups, metadata=metadata)


@asset(partitions_def=bss_instances_partitions_def)
def key_parameter_dataframe(config: BSSMetadataConfig, corrected_files) -> Output[pd.DataFrame]:
    """
    DataFrame of key parameters from the Summ worksheet in a BSS.
    """
    return get_bss_dataframe(
        config,
        corrected_files,
        "Summ",
        start_strings=["Key parameters analysis", "Analyse des paramètres clés"],
        end_strings=None,
        header_rows=[],
        end_col="N",
        num_summary_cols=0,
        fill_blank_rows=False,
    )


@asset(partitions_def=bss_instances_partitions_def, io_manager_key="json_io_manager")
def key_parameter_instances(
    context: AssetExecutionContext,
    config: BSSMetadataConfig,
    key_parameter_dataframe: pd.DataFrame,
    livelihood_activity_groups: dict,
    livelihood_activity_instances: dict,
    other_cash_income_instances: dict,
    wild_foods_instances: dict,
) -> Output[dict]:
    """
    KeyParameter instances extracted from the Summ worksheet in a BSS.
    """
    if key_parameter_dataframe.empty:
        return Output({}, metadata={"message": "No key parameter dataframe to parse"})

    partition_key = context.asset_partition_key_for_output()
    livelihood_zone_baseline = LivelihoodZoneBaseline.objects.get_by_natural_key(*partition_key.split("~")[1:])

    @functools.cache
    def get_original_summ_worksheet():
        """
        Return the 'Summ' worksheet from the original BSS, or None if it can't be read, e.g. because it is an .xls file.

        The original BSS still contains the formulas, even if the corrected BSS has replaced them with values. The
        workbook is only loaded when it is needed, because loading it is slow.
        """
        with livelihood_zone_baseline.bss.open() as original_file:
            try:
                return openpyxl.load_workbook(original_file, data_only=False)["Summ"]
            except Exception:
                return None

    livelihood_strategy_map = defaultdict(list)
    for strategy in livelihood_activity_instances.get("LivelihoodStrategy", []):
        livelihood_strategy_map[strategy["activity_label"]].append(strategy)
    detail_sheet_strategies = {
        "Data2": other_cash_income_instances.get("LivelihoodStrategy", []),
        "Data3": wild_foods_instances.get("LivelihoodStrategy", []),
    }
    for group_label, group in livelihood_activity_groups.items():
        livelihood_strategy_map[group_label] = _get_group_livelihood_strategies(
            group, detail_sheet_strategies.get(group["detail_sheet"], [])
        )

    # Find the columns that contain monitor_quantity and monitor_price
    quantity_column = None
    price_column = None
    first_key_parameter_row = None
    quantity_headings = ["quantity", "quant."]
    price_headings = ["price", "prix"]
    for row in key_parameter_dataframe.index:
        for col in key_parameter_dataframe.columns:
            candidate = str(key_parameter_dataframe.loc[row, col]).strip().lower()
            if candidate in quantity_headings:
                quantity_column = col
            if candidate in price_headings:
                price_column = col
        if quantity_column and price_column:
            first_key_parameter_row = row
            break
    if not quantity_column or not price_column:
        raise ValueError("Cannot identify Key Parameter quantity and price columns")

    key_parameters_by_natural_key = {}
    errors = []
    headings = ["key parameter?"] + quantity_headings + price_headings
    # The key parameters are recognized by a formula that only returns "yes" or "", so there are
    # currently no other true values, and we don't need to account for case-sensitvity or whitespace.
    true_values = ["yes"]
    for row in key_parameter_dataframe.loc[first_key_parameter_row:].index:
        label = key_parameter_dataframe.loc[row, "A"].strip() if key_parameter_dataframe.loc[row, "A"] else ""
        monitor_quantity = key_parameter_dataframe.loc[row, quantity_column]
        monitor_price = key_parameter_dataframe.loc[row, price_column]

        # Ignore known heading rows
        if (monitor_quantity in headings or monitor_quantity == "") and (
            monitor_price in headings or monitor_price == ""
        ):
            continue
        elif monitor_quantity or monitor_price:

            # Normalize the values
            if monitor_quantity in true_values:
                monitor_quantity = True
            elif monitor_quantity:
                errors.append(
                    "Unrecognized quantity Key Parameter value '%s' at 'Summ'!%s%s"
                    % (monitor_quantity, quantity_column, row)
                )
                monitor_quantity = False
            if monitor_price in true_values:
                monitor_price = True
            elif monitor_price:
                errors.append(
                    "Unrecognized price Key Parameter value %s at 'Summ'!%s%s" % (monitor_price, price_column, row)
                )
                monitor_price = False

            # Find the Livelihood Strategies
            if monitor_quantity or monitor_price:
                if not label:
                    errors.append("No LivelihoodStrategy label for Key Parameter at 'Summ'!%s%s" % ("A", row))
                    continue

                livelihood_strategies = livelihood_strategy_map.get(label, [])

                if len(livelihood_strategies) != 1 and label not in livelihood_activity_groups:
                    # The label may not match a single strategy in the 'Data' worksheet, e.g. because the 'Summ'
                    # labels are in English and the 'Data' labels are in French, so follow the formulas instead.
                    livelihood_strategies = (
                        _get_formula_livelihood_strategies(
                            get_original_summ_worksheet(),
                            row,
                            livelihood_activity_instances.get("LivelihoodStrategy", []),
                        )
                        or livelihood_strategies
                    )

                if not livelihood_strategies:
                    errors.append(
                        "No matching LivelihoodStrategy for Key Parameter '%s' at 'Summ'!%s%s" % (label, "A", row)
                    )
                    continue

                if len(livelihood_strategies) > 1 and label not in livelihood_activity_groups:
                    # Each key parameter (except the Livelihood Activity Groups) should only
                    # match a single LivelihoodStrategy, because in the BSS the cross-reference
                    # is actually to a specific row number.
                    errors.append(
                        "Multiple matching LivelihoodStrategies for Key Parameter '%s' at 'Summ'!%s%s: %s"
                        % (
                            label,
                            "A",
                            row,
                            ", ".join(
                                [
                                    f"{strategy['bss_sheet']}!{strategy['bss_row']}"
                                    for strategy in livelihood_strategies
                                ]
                            ),
                        )
                    )
                    continue

                for livelihood_strategy in livelihood_strategies:
                    natural_key = tuple(livelihood_strategy["natural_key"])
                    if natural_key not in key_parameters_by_natural_key:
                        key_parameters_by_natural_key[natural_key] = {
                            "livelihood_strategy": livelihood_strategy["natural_key"],
                            "monitor_quantity": False,
                            "monitor_price": False,
                            "natural_key": livelihood_strategy["natural_key"],
                            "bss_sheet": "Summ",
                            "bss_row": row,
                            "source_label": label,
                        }
                    key_parameters_by_natural_key[natural_key]["monitor_quantity"] = (
                        key_parameters_by_natural_key[natural_key]["monitor_quantity"] or monitor_quantity
                    )
                    key_parameters_by_natural_key[natural_key]["monitor_price"] = (
                        key_parameters_by_natural_key[natural_key]["monitor_price"] or monitor_price
                    )

    key_parameters = list(key_parameters_by_natural_key.values())

    metadata = {
        "num_key_parameters": len(key_parameters),
        "preview": MetadataValue.md(f"```json\n{json.dumps(key_parameters, indent=4, ensure_ascii=False)}\n```"),
    }
    if errors:
        if config.strict:
            raise RuntimeError("Unable to match key parameters in BSS %s:\n%s" % (partition_key, "\n".join(errors)))
        context.log.warning("Unable to match key parameters in BSS %s:\n%s" % (partition_key, "\n".join(errors)))
        metadata["errors"] = get_errors_metadata(errors)

    return Output({"KeyParameter": key_parameters}, metadata=metadata)


@asset(partitions_def=bss_instances_partitions_def, io_manager_key="json_io_manager")
def key_parameter_valid_instances(
    context: AssetExecutionContext,
    config: BSSMetadataConfig,
    key_parameter_instances: dict,
    livelihood_activity_valid_instances: dict,
    other_cash_income_valid_instances: dict,
    wild_foods_valid_instances: dict,
) -> Output[dict]:
    """
    Valid KeyParameter instances from a BSS.
    """
    if not key_parameter_instances.get("KeyParameter"):
        return Output({}, metadata={"message": "No key parameter instances to validate"})

    partition_key = context.asset_partition_key_for_output()
    instances_to_validate = {
        "LivelihoodStrategy": (
            livelihood_activity_valid_instances.get("LivelihoodStrategy", [])
            + other_cash_income_valid_instances.get("LivelihoodStrategy", [])
            + wild_foods_valid_instances.get("LivelihoodStrategy", [])
        ),
        **key_parameter_instances,
    }
    return validate_instances(context, config, instances_to_validate, partition_key)
