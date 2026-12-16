"""
Dagster assets related to the main Livelihood Activities, read from the 'Data' worksheet in a BSS.

An example of relevant rows from the worksheet:
    |     | A                                             | B                                | C                    | D             | E              | F                  | G             |
    |----:|:----------------------------------------------|:---------------------------------|:---------------------|:--------------|:---------------|:-------------------|:--------------|
    |   1 | MALAWI HEA BASELINES 2015                     | Southern Lakeshore               |                      |               |                |                    |               |
    |   2 |                                               |                                  |                      |               |                |                    |               |
    |   3 | WEALTH GROUP                                  | V.Poor                           | V.Poor               | V.Poor        | V.Poor         | V.Poor             | V.Poor        |
    |   4 | District/Ward number                          | Salima                           | Salima               | Salima        | Salima         | Dedza              | Mangochi      |
    |   5 | Village                                       | Mtika                            | Pemba                | Ndembo        | Makanjira      | Kasakala           | Kalanje       |
    |  58 | LIVESTOCK PRODUCTION:                         |                                  |                      |               |                |                    |               |
    |  86 | Cows' milk                                    |                                  |                      |               |                |                    |               |
    |  87 | no. milking animals                           | 0                                | 0                    | 0             | 0              | 0                  |               |
    |  88 | season 1: lactation period (days)             |                                  |                      |               |                |                    |               |
    |  89 | daily milk production per animal (litres)     | 0                                | 0                    | 0             | 0              |                    |               |
    |  90 | total production (litres)                     | 0                                | 0                    | 0             | 0              |                    |               |
    |  91 | sold/exchanged (litres)                       | 0                                | 0                    | 0             | 0              |                    |               |
    |  92 | price (cash)                                  |                                  |                      |               |                |                    |               |
    |  93 | income (cash)                                 | 0                                | 0                    | 0             | 0              |                    |               |
    |  94 | type of milk sold/other use (skim=0, whole=1) | 1                                | 1                    | 1             | 1              | 1                  | 1             |
    |  95 | other use (liters)                            | 0                                | 0                    | 0             | 0              |                    | 0             |
    |  96 | season 2: lactation period (days)             |                                  |                      |               |                |                    |               |
    |  97 | daily milk production per animal (litres)     | 0                                | 0                    | 0             | 0              |                    | 0             |
    |  98 | total production (litres)                     | 0                                | 0                    | 0             | 0              |                    | 0             |
    |  99 | sold/exchanged (litres)                       | 0                                | 0                    | 0             | 0              |                    | 0             |
    | 100 | price (cash)                                  |                                  |                      |               |                |                    |               |
    | 101 | income (cash)                                 | 0                                | 0                    | 0             | 0              |                    | 0             |
    | 102 | type of milk sold/other use (skim=0, whole=1) | 1                                | 1                    | 1             | 1              | 1                  | 1             |
    | 103 | other use (liters)                            | 0                                | 0                    | 0             | 0              |                    | 0             |
    | 104 | % cows' milk sold                             |                                  |                      |               |                |                    |               |
    | 105 | ghee/butter production (kg)                   |                                  |                      |               |                |                    |               |
    | 106 | ghee/butter (other use)                       |                                  |                      |               |                |                    |               |
    | 107 | ghee/butter sales: kg sold                    |                                  |                      |               |                |                    |               |
    | 108 | ghee/butter price (cash)                      |                                  |                      |               |                |                    |               |
    | 109 | ghee/butter income (cash)                     |                                  |                      |               |                |                    |               |
    | 110 | milk+ghee/butter kcals (%) - 1st season       |                                  |                      |               |                |                    |               |
    | 111 | milk+ghee/butter kcals (%) - 2nd season       |                                  |                      |               |                |                    |               |
    | 112 | % cows' ghee/butter sold: ref year            |                                  |                      |               |                |                    |               |
    | 172 | Cow meat: no. animals slaughtered             | 0                                | 0                    | 0             | 0              |                    | 0             |
    | 173 | carcass weight per animal (kg)                | 0                                | 0                    | 0             | 0              |                    | 0             |
    | 174 | kcals (%)                                     | 0                                | 0                    | 0             | 0              |                    | 0             |
    | 189 | Cattle sales - export: no. sold               | 0                                | 0                    | 0             | 0              |                    | 0             |
    | 190 | price (cash)                                  |                                  |                      |               |                |                    |               |
    | 191 | income (cash)                                 | 0                                | 0                    | 0             | 0              |                    | 0             |
    | 192 | Cattle sales - local: no. sold                | 0                                | 0                    | 0             | 0              |                    | 0             |
    | 193 | price (cash)                                  |                                  |                      |               |                |                    |               |
    | 194 | income (cash)                                 | 0                                | 0                    | 0             | 0              |                    | 0             |
    | 195 | cattle offtake (% sold/slaughtered)           |                                  |                      |               |                |                    |               |
"""  # NOQA: E501

import functools
import json
import os
import re
from collections import defaultdict
from pathlib import Path

import django
import pandas as pd
from dagster import AssetExecutionContext, MetadataValue, Output, asset
from django.db.models import DecimalField, FloatField, IntegerField, Q
from django.db.models.functions import Lower

from ..configs import BSSMetadataConfig
from ..partitions import bss_instances_partitions_def
from ..utils import (
    class_from_name,
    convert_numeric_text,
    get_errors_metadata,
    get_sample_data,
    prepare_lookup,
)
from .base import (
    get_all_bss_labels_dataframe,
    get_bss_dataframe,
    get_bss_label_dataframe,
    get_summary_bss_label_dataframe,
)
from .baseline import get_wealth_group_dataframe
from .fixtures import get_fixture_from_instances, import_fixture, validate_instances

# set the default Django settings module
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "hea.settings.production")

# Configure Django with our custom settings before importing any Django classes
django.setup()

from baseline.models import (  # NOQA: E402
    LivelihoodActivity,
    LivelihoodStrategy,
    LivelihoodZoneBaseline,
    MilkProduction,
)
from common.lookups import ClassifiedProductLookup, UnitOfMeasureLookup  # NOQA: E402
from common.models import ClassifiedProduct  # NOQA: E402
from metadata.lookups import SeasonNameLookup  # NOQA: E402
from metadata.models import (  # NOQA: E402
    ActivityLabel,
    LivelihoodActivityScenario,
    LivelihoodStrategyType,
    WealthGroupCategory,
)

pd.set_option("future.no_silent_downcasting", True)  # Avoid future warning about downcasting in pandas 3.0

# Indexes of header rows in the Data3 dataframe (wealth_group_category, district, village, household size)
# The household size is included in the header rows because it is used to calculate the kcals_consumed
HEADER_ROWS = [3, 4, 5, 40]

WORKSHEET_MAP = {
    ActivityLabel.LivelihoodActivityType.LIVELIHOOD_ACTIVITY: "Data",
    ActivityLabel.LivelihoodActivityType.OTHER_CASH_INCOME: "Data2",
    ActivityLabel.LivelihoodActivityType.WILD_FOODS: "Data3",
    ActivityLabel.LivelihoodActivityType.LIVELIHOOD_SUMMARY: "Data",
}

SUBTOTAL_PREFIXES = ("total", "sub-total", "subtotal", "sous-total", "revenu total", "kcal total")

# Fields that are 0, rather than null, for a Baseline Wealth Group that doesn't undertake a Livelihood Strategy that
# another Baseline Wealth Group in the BSS does undertake.
ZERO_FILL_FIELDS = ("income", "expenditure", "percentage_kcals", "kcals_consumed")

# Labels in the 'Data' worksheet that mark the start of a Livelihood Strategy whose detail is actually
# captured on the 'Data2' or 'Data3' worksheet, e.g. 'WILD FOODS -- see worksheet Data 3'.
# A placeholder strategy is started for the heading, but its
# Livelihood Activities are discarded in finalize_strategy(), and the summary rows that follow the
# heading in the Data worksheet (e.g. 'quantity (kg)', 'kcals (%)') must be ignored rather than
# matched to attributes, because the real data is ingested from the Data2/Data3 worksheet.
# The pattern also recognizes:
#   * French labels, e.g. "Main d'oeuvre (récolte) -- voir Data2"
#   * Labels enclosed in parentheses, e.g. 'Petit commerce (see Data 2)'
#   * Labels with a trailing note, e.g. 'Auto-emploi -- voir Data2 (fish farming)'
#   * Older Burkina Faso labels that refer to the next worksheet, which is always Data2,
#     e.g. 'Travaux des champs - voir prochaine feuille'. These don't have a `detail_sheet`.
SEE_OTHER_WORKSHEET_LABEL_PATTERN = re.compile(
    r"^(?P<summary_label>.+?)[ -]*\(?(?:see|voir) (?:worksheet )?+(?:(?P<detail_sheet>data ?[23])|prochaine feuille)"
    r"\)?(?: *\(.*\))?$",
    re.IGNORECASE,
)


def _get_preview(instances: dict[str, list[dict]]) -> MetadataValue:
    """
    Return a JSON preview of the instances, limited to the Baseline and first Community Livelihood Activities.

    The full output is too large for the browser to render, but it can be downloaded. Instances without a
    wealth_group, such as LivelihoodStrategy, are always included. Baseline-level instances have an empty full_name.
    """
    full_names = {
        "",
        next(
            (a["wealth_group"][3] for a in instances.get("LivelihoodActivity", []) if a["wealth_group"][3]),
            "",
        ),
    }
    preview = {
        model_name: [i for i in model_instances if "wealth_group" not in i or i["wealth_group"][3] in full_names]
        for model_name, model_instances in instances.items()
    }
    return MetadataValue.md(f"```json\n{json.dumps(preview, indent=4, ensure_ascii=False)}\n```")


def fill_zero_values_for_baseline_wealth_groups(livelihood_activities: list[dict]) -> None:
    """
    Set blank values to 0 in Baseline Livelihood Activities where another Baseline Wealth Group has a value.
    """
    baseline_activities_by_strategy = defaultdict(list)
    for livelihood_activity in livelihood_activities:
        if livelihood_activity["wealth_group"][3] == "":  # Baseline Wealth Groups have an empty full_name
            baseline_activities_by_strategy[tuple(livelihood_activity["livelihood_strategy"])].append(
                livelihood_activity
            )

    for baseline_activities in baseline_activities_by_strategy.values():
        for field in ZERO_FILL_FIELDS:
            if any(livelihood_activity.get(field) for livelihood_activity in baseline_activities):
                for livelihood_activity in baseline_activities:
                    if livelihood_activity.get(field) in (None, ""):
                        livelihood_activity[field] = 0


def _is_see_other_worksheet_label(label: str | None) -> bool:
    """
    Return True if a Data-worksheet label points to detail that is captured on the Data2 or Data3 worksheet.
    """
    return bool(label) and bool(SEE_OTHER_WORKSHEET_LABEL_PATTERN.match(prepare_lookup(label)))


def _get_row_source(label: str, label_attributes: pd.Series) -> dict:
    """
    Return the BSS label for a row, how it was recognized, and the attributes recognized from it.

    The source is the ActivityLabel status and notes, or the matching regex template. Labels recognized by neither
    an ActivityLabel nor a regex, but which are a Product name, have no status.
    """
    return {
        "label": label,
        "source": " - ".join(filter(None, [label_attributes["status"] or "Product name", label_attributes["notes"]])),
        "attributes": {
            attribute: value
            for attribute, value in label_attributes.items()
            # status and notes are already in the source, and country_id and livelihood_zone_id are the same for every row
            if attribute not in ["activity_label", "status", "notes", "country_id", "livelihood_zone_id"]
            and pd.notna(value)
            and value
        },
    }


def _is_section_header_label(label: str, row_values: pd.Series) -> bool:
    """
    Detect section header labels in the Data2 and Data3 worksheets.

    Examples include:
      * AGRICULTURAL LABOUR INCOME - CULTIVATION (PRE-HARVEST)
      * AGRICULTURAL LABOUR INCOME - HARVEST AND POST-HARVEST
      * CONSTRUCTION-RELATED CASH INCOME
      * WILD FOODS
      * FISHING

    We assume a header will be in all uppercase characters and won't have any data in the row.
    """
    if not label:
        return False

    # Rows with data in columns B onwards are not section headers.
    if row_values.dropna().astype(str).str.strip().any():
        return False
    # Subtotal rows are not section headers.
    if prepare_lookup(label).startswith(SUBTOTAL_PREFIXES):
        return False
    # Assume a section header if the label is uppercase (ignoring trailing text in parentheses)
    # e.g. "AGRICULTURAL LABOUR INCOME - CULTIVATION (pre-harvest)" is a section header.
    return re.match(r"^[A-ZÀ-Ý0-9 ':/\.\>\-]+(\(.*\))?$", label) is not None


def _get_subtotal_indicator(label: str, activity_type: str) -> str | None:
    """
    Detect the indicator for a sub-total in the Data2 and Data3 worksheets.

    Data2 contains OtherCashIncome activities and the indicator is always Income.
    Data3 contains WildFoodGathering, Fishing and Hunting activities which provide
    both Income and Kcals (reported as percentage_kcals for the Wealth Group).
    """
    normalized_label = prepare_lookup(label)
    if normalized_label.startswith(SUBTOTAL_PREFIXES):
        if activity_type == ActivityLabel.LivelihoodActivityType.OTHER_CASH_INCOME:
            return "income"
        elif activity_type == ActivityLabel.LivelihoodActivityType.WILD_FOODS:
            if "kcal" in normalized_label:
                return "percentage_kcals"
            if "income" in normalized_label or "revenu" in normalized_label or "cash" in normalized_label:
                return "income"
    return None


def _add_section_metadata(
    df: pd.DataFrame, livelihood_strategies: list[dict], activity_type: str, num_header_rows: int
) -> list[dict]:
    """
    Add section/sub-total metadata to LivelihoodStrategy instances from Data2 and Data3 worksheets.

    The Data2 and Data3 worksheets contain Livelihood Strategies that are organized into sections,
    for example, AGRICULTURAL LABOUR INCOME - CULTIVATION (PRE-HARVEST). Each section contains a
    footer that provides the sub-total of the `income` and `percentage_kcals` (for Data3) for the
    strategies in that section. There are rows in the Data worksheet for each section in Data2 and
    Data3 that are are used to include the income and percentage_kcals in the overall Baseline. Other
    worksheets, for example the Key Parameters section of the Summ worksheet, reference these section
    sub-total rows rather than the individual Livelihood Strategies.

    This function adds the section/sub-total metadata to each LivelihoodStrategy instance, to enable
    the section rows in Data to be linked to the individual Livelihood Strategies in Data2 and Data3.
    """
    if activity_type not in (
        ActivityLabel.LivelihoodActivityType.OTHER_CASH_INCOME,
        ActivityLabel.LivelihoodActivityType.WILD_FOODS,
    ):
        return livelihood_strategies

    value_columns = df.columns[1:].tolist()
    row_livelihood_strategy_map = {strategy["bss_row"]: strategy for strategy in livelihood_strategies}

    # Iterate through the rows in column A, setting the section header and then adding it to all the strategies
    # in that section and doing the same when we find the sub-total indicators, labels and rows.
    current_section_header_label = None
    current_section_header_row = None
    current_section_strategies = []

    for row in df.iloc[num_header_rows:].index:
        label = df.loc[row, "A"]
        if not label:
            continue

        if row in row_livelihood_strategy_map:
            if not current_section_header_label:
                # If we find a LivelihoodStrategy before we have a section header, then raise an error.
                raise ValueError("Found LivelihoodStrategy from row %s without a section_header_label set" % row)

            # We have found a LivelihoodStrategy, so add the current section header metadata to it
            # and add it to the current section strategies list so we can add the sub-total metadata to it
            # when we find the sub-total rows for the section.
            row_livelihood_strategy_map[row]["section_header_label"] = current_section_header_label
            row_livelihood_strategy_map[row]["section_header_row"] = current_section_header_row
            current_section_strategies.append(row_livelihood_strategy_map[row])
            continue

        subtotal_indicator = _get_subtotal_indicator(label, activity_type)
        if subtotal_indicator:
            # We have a section sub-total row, so add the sub-total metadata to the strategies.
            for strategy in current_section_strategies:
                strategy[f"{subtotal_indicator}_subtotal_label"] = label
                strategy[f"{subtotal_indicator}_subtotal_row"] = row
            continue

        if _is_section_header_label(label, df.loc[row, value_columns]):
            # Check that we found the expected sub-total rows
            if current_section_strategies:
                if "income_subtotal_label" not in current_section_strategies[0]:
                    raise ValueError(
                        "Found new section header '%s' from row %s without an income_subtotal_label set for the previous section with label '%s' from row %s"
                        % (label, row, current_section_header_label, current_section_header_row)
                    )
                if (
                    activity_type == ActivityLabel.LivelihoodActivityType.WILD_FOODS
                    and "percentage_kcals_subtotal_label" not in current_section_strategies[0]
                ):
                    raise ValueError(
                        "Found new section header '%s' from row %s without a percentage_kcals_subtotal_label set for the previous section with label '%s' from row %s"
                        % (label, row, current_section_header_label, current_section_header_row)
                    )
            # The last section was valid, or this is the first section, so initialize the new section.
            current_section_header_label = label
            current_section_header_row = row
            current_section_strategies = []

    # Validate that the final section has the expected subtotals before finishing.
    if current_section_strategies:
        if "income_subtotal_label" not in current_section_strategies[0]:
            raise ValueError(
                "Reached end of worksheet without an income_subtotal_label set for section with label '%s' from row %s"
                % (current_section_header_label, current_section_header_row)
            )
        if (
            activity_type == ActivityLabel.LivelihoodActivityType.WILD_FOODS
            and "percentage_kcals_subtotal_label" not in current_section_strategies[0]
        ):
            raise ValueError(
                "Reached end of worksheet without a percentage_kcals_subtotal_label set for section with label '%s' from row %s"
                % (current_section_header_label, current_section_header_row)
            )

    return livelihood_strategies


def _get_completeness_dataframe(summary_df: pd.DataFrame, column: str) -> pd.DataFrame:
    """
    Build a completeness dataframe for metadata output.
    """
    completeness_df = summary_df[
        ["strategy_type", "wealth_group_category", f"{column}_recognized", f"{column}_summary"]
    ]
    completeness_df.columns = ["strategy_type", "wealth_group_category", "recognized", "summary"]

    # Ignore irrelevant strategy types
    completeness_df = completeness_df[
        completeness_df["strategy_type"].isin(
            completeness_df.groupby("strategy_type", observed=False)[["recognized", "summary"]]
            .sum()
            .sum(axis=1)
            .loc[lambda x: x > 0]
            .index
        )
    ]

    if completeness_df.empty:
        return pd.DataFrame(
            columns=["recognized", "summary", "unrecognized", f"{column}_completeness"],
            index=pd.MultiIndex.from_arrays([[], []], names=["strategy_type", "wealth_group_category"]),
        )

    # Add a total row and pivot the wealth group categories into columns so the final
    # metadata table is easy to scan in Dagster.
    completeness_df = completeness_df.set_index(["strategy_type", "wealth_group_category"])
    completeness_df = completeness_df.unstack()
    completeness_df.loc["Total"] = completeness_df.sum()
    # Drop the rows where every value is NaN
    completeness_df = completeness_df.stack(future_stack=True).dropna(how="all")
    # Add the difference
    completeness_df["unrecognized"] = completeness_df["summary"] - completeness_df["recognized"]
    # Add the completeness percentage
    completeness_df[f"{column}_completeness"] = completeness_df.apply(
        lambda row: (round(row["recognized"] / row["summary"] * 100, 1) if row["summary"] > 0 else pd.NA),
        axis=1,
    )
    # Format the numbers as integers, for better display in the markdown table
    if column in ["income", "expenditure", "kcals_consumed"]:
        for source in ["recognized", "summary", "unrecognized"]:
            completeness_df[source] = completeness_df.apply(
                lambda row: (
                    int(row[source])
                    if (pd.notna(row["recognized"]) and row["recognized"] > 0)
                    or (pd.notna(row["summary"]) and row["summary"] > 0)
                    else pd.NA
                ),
                axis=1,
            )
    else:
        # Format percentage_kcals as percentages.
        for source in ["recognized", "summary", "unrecognized"]:
            completeness_df[source] = (completeness_df[source] * 100).round(1).replace(-0.0, 0.0)

    return completeness_df


@asset(partitions_def=bss_instances_partitions_def)
def livelihood_activity_dataframe(config: BSSMetadataConfig, corrected_files) -> Output[pd.DataFrame]:
    """
    DataFrame of Livelihood Activities from a BSS
    """
    return get_bss_dataframe(
        config,
        corrected_files,
        "Data",
        start_strings=["LIVESTOCK PRODUCTION:", "production animale:"],
        end_strings=[
            "income minus expenditure",
            "Revenus moins dépenses",
            "Revenu moins dépense",
            "revenu moins dépenses",  # 2023 Mali BSSs
            "revenu mois dépenses",  # 2024 DRC BSSs
        ],
        header_rows=HEADER_ROWS,
    )


@asset(partitions_def=bss_instances_partitions_def)
def livelihood_activity_label_dataframe(
    context: AssetExecutionContext,
    config: BSSMetadataConfig,
    livelihood_activity_dataframe,
) -> Output[pd.DataFrame]:
    """
    Dataframe of Livelihood Activity Label References for a single BSS.
    """
    return get_bss_label_dataframe(
        context, config, livelihood_activity_dataframe, "livelihood_activity_dataframe", len(HEADER_ROWS)
    )


@asset(io_manager_key="dataframe_csv_io_manager")
def all_livelihood_activity_labels_dataframe(
    config: BSSMetadataConfig, livelihood_activity_label_dataframe: dict[str, pd.DataFrame]
) -> Output[pd.DataFrame]:
    """
    Combined dataframe of the Livelihood Activity labels in use across all BSSs.
    """
    return get_all_bss_labels_dataframe(config, livelihood_activity_label_dataframe)


@asset(io_manager_key="dataframe_csv_io_manager")
def summary_livelihood_activity_labels_dataframe(
    config: BSSMetadataConfig, all_livelihood_activity_labels_dataframe: pd.DataFrame
) -> Output[pd.DataFrame]:
    """
    Summary of the Livelihood Activity labels in use across all BSSs.
    """
    return get_summary_bss_label_dataframe(
        config, all_livelihood_activity_labels_dataframe, ActivityLabel.LivelihoodActivityType.LIVELIHOOD_ACTIVITY
    )


@asset(partitions_def=bss_instances_partitions_def)
def livelihood_summary_dataframe(config: BSSMetadataConfig, corrected_files) -> Output[pd.DataFrame]:
    """
    DataFrame of the Livelihood Activity Summary from a BSS

    The summary is at the beginning of the Data worksheet, before the main Livelihood Activities.
    It contains the total values for income, expenditure, kcals consumed, etc. by Strategy Type for each Wealth Group.
    """
    return get_bss_dataframe(
        config,
        corrected_files,
        "Data",
        start_strings=["food summary: total (%)", "synthèse de nourriture : total (%)"],
        end_strings=["wealth characteristics", "caractéristiques socio-économiques"],
        header_rows=HEADER_ROWS,
    )


@asset(partitions_def=bss_instances_partitions_def)
def livelihood_summary_label_dataframe(
    context: AssetExecutionContext,
    config: BSSMetadataConfig,
    livelihood_summary_dataframe,
) -> Output[pd.DataFrame]:
    """
    Dataframe of Livelihood Summary Label References for a single BSS
    """
    return get_bss_label_dataframe(
        context, config, livelihood_summary_dataframe, "livelihood_summary_dataframe", len(HEADER_ROWS)
    )


@asset(io_manager_key="dataframe_csv_io_manager")
def all_livelihood_summary_labels_dataframe(
    config: BSSMetadataConfig, livelihood_summary_label_dataframe: dict[str, pd.DataFrame]
) -> Output[pd.DataFrame]:
    """
    Combined dataframe of the Livelihood Summary labels in use across all BSSs.
    """
    return get_all_bss_labels_dataframe(config, livelihood_summary_label_dataframe)


@asset(io_manager_key="dataframe_csv_io_manager")
def summary_livelihood_summary_labels_dataframe(
    config: BSSMetadataConfig, all_livelihood_summary_labels_dataframe: pd.DataFrame
) -> Output[pd.DataFrame]:
    """
    Summary of the Livelihood Summary labels in use across all BSSs.
    """
    return get_summary_bss_label_dataframe(
        config, all_livelihood_summary_labels_dataframe, ActivityLabel.LivelihoodActivityType.LIVELIHOOD_ACTIVITY
    )


@functools.cache
def get_livelihood_activity_regexes() -> list:
    """
    Return a list of regex strings that the attributes associated with an activity label.

    Each entry in the list is a tuple of the compiled regex, the template it was built from, the strategy_type, a True/False value
    that indicates whether the regex marks the start of a new Livelihood Activity, and the attribute
    that the data in the row represents.

    Some activity labels from column A in the Data, Data2, and Data3 worksheets can occur for more than
    one strategy type, for example both the PaymentInKind and OtherCashIncome. Therefore, generally rely
    on the strategy_type detected from the section header in column A, e.g. "PAYMENT IN KIND", and we
    only return the strategy_type when necessary.
    """
    # Fetch the list of regexes, strategy types and start flags
    with open(Path(__file__).parent / "livelihood_activity_regexes.json") as f:
        livelihood_activity_regexes = json.load(f)

    # Create regex patterns for metadata attributes to replace the placeholders in the regexes

    # Dynamically build age_gender_pattern from HouseholdLaborProvider
    age_gender_labels = LivelihoodActivity.HouseholdLaborProvider.get_all_labels()
    age_gender_labels_escaped = [re.escape(label) for label in age_gender_labels]
    age_gender_pattern = r"(?P<household_labor_provider>" + "|".join(age_gender_labels_escaped) + ")"

    # Dynamically build unit_of_measure_pattern from UnitOfMeasure
    unit_of_measure_labels = UnitOfMeasureLookup().prepare_lookup_df()["lookup_key"]
    unit_of_measure_pattern = r"(?P<unit_of_measure_id>" + "|".join(unit_of_measure_labels.map(re.escape)) + ")"

    # œ is outside à-ÿ, but is used in French product names, e.g. 'viande de bœuf'
    product_pattern = r"(?P<product_id>[a-zà-ÿœ][a-zà-ÿœ1-9',/ \.\>\-\(\)]+?)"
    season_pattern = r"(?P<season>season [123abc]|saison [123abc]|[123][a-z] season|[123][a-zà-ÿ] saison|r[eé]colte principale|principale r[eé]colte|gu|deyr+?)"
    # The separator pattern matches optional spaces, an optional colon or hyphen, and optional spaces again.
    # I.e. all the components are optional and the pattern will match even if there are no spaces, colons, or hyphens.
    # This is deliberate and many of the regexes rely on this flexibility to match various formats in the source data.
    separator_pattern = r" *[:-]? *"

    placeholder_patterns = {
        "label_pattern": r"[a-zà-ÿ][a-zà-ÿ1-9',/ \.\>\-\(\)]+?",
        "product_pattern": product_pattern,
        # A product optionally followed by a season, e.g. 'arachide saison a' in 'arachide saison a: nbr unités'.
        # Use product_pattern instead in regexes that capture the season separately, to avoid a duplicate group name.
        "product_season_pattern": rf"{product_pattern}(?:{separator_pattern} {season_pattern})?",
        "payment_product_pattern": r"(?P<payment_product_id>[a-zà-ÿ][a-zà-ÿ1-9',/ \.\>\-\(\)]+?)",
        "labor_pattern": r"(?P<product_id>(?:labou?r|travail|main-d'œuvre|pre-harvest labou?r|labour:? pre-harvest|harvest labou?r|labour:? harvest|post-harvest labou?r|labour:? post-harvest|travail:? pre-r[eéè]colte) *[:-]? *[a-zà-ÿ][a-zà-ÿ1-9',/ \.\>\-\(\)]+?)",
        "season_pattern": season_pattern,
        "age_gender_pattern": age_gender_pattern,
        "unit_of_measure_pattern": unit_of_measure_pattern,
        "nbr_pattern": r"(?:n[bo]?r?e?|no)\.?",
        "quantity_sold_pattern": r"(?:(?:quantité )?vendu(?:e|s|ss|es|ses)?|(?:quantity )?sold)",
        "separator_pattern": separator_pattern,
        "name_of_local_measure_pattern": r"(?:name of (?:local )?(?:meas(?:ure)?\.?)|nom(?: (?:de la mesure(?: locale?)?|de mesure locale?|du mesure|d'unité|mesure(?: locale?)?|unité de mesure))?)",
    }
    # Compile the regexes
    compiled_regexes = []
    for template, strategy_type, is_start, attribute in livelihood_activity_regexes:
        try:
            pattern = re.compile(template.format(**placeholder_patterns), flags=re.IGNORECASE)
            compiled_regexes.append((pattern, template, strategy_type, is_start, attribute))
        except Exception as e:
            raise ValueError(f"Invalid livelihood_activity_regexes entry: {template}") from e

    return compiled_regexes


@functools.cache
def get_livelihood_activity_regular_expression_attributes(label: str) -> dict:
    """
    Return a dict of the attributes for a well-known Livelihood Activity label using regular expression matches.
    """
    label = prepare_lookup(label)
    attributes = {
        "activity_label": None,
        "status": None,
        "strategy_type": None,
        "is_start": None,
        "product_id": None,
        "payment_product_id": None,
        "unit_of_measure_id": None,
        "currency_id": None,
        "season": None,
        "additional_identifier": None,
        "household_labor_provider": None,
        "attribute": None,
        "notes": None,
    }
    for pattern, template, strategy_type, is_start, attribute in get_livelihood_activity_regexes():
        match = pattern.fullmatch(label)
        if match:
            attributes.update(match.groupdict())

            # Labels such as "Femmes - travail domestique" or "Construction - garçons/filles" contain a product and
            # the household members who carry out the activity. A BSS often contains several rowsets for the same
            # product that differ only by household members, so use the original text for the household members as
            # the additional_identifier for the start of the Livelihood Strategy, so that the strategies are unique.
            if (
                is_start
                and attributes["product_id"]
                and attributes["household_labor_provider"]
                and not attributes["additional_identifier"]
            ):
                attributes["additional_identifier"] = attributes["household_labor_provider"]

            # Map household_labor_provider to canonical values using TextChoices
            if "household_labor_provider" in attributes and attributes["household_labor_provider"]:
                try:
                    hlp = LivelihoodActivity.HouseholdLaborProvider(attributes["household_labor_provider"].lower())
                    attributes["household_labor_provider"] = hlp.value
                except ValueError:
                    # Check if it's a display label
                    hlp_label = attributes["household_labor_provider"].lower()
                    for choice_value, choice_label in LivelihoodActivity.HouseholdLaborProvider.choices:
                        if str(choice_label).lower() == hlp_label:
                            attributes["household_labor_provider"] = choice_value
                            break

            attributes["activity_label"] = label
            attributes["status"] = ActivityLabel.LabelStatus.REGULAR_EXPRESSION
            attributes["strategy_type"] = strategy_type
            attributes["is_start"] = is_start
            if isinstance(attribute, dict):
                # Attribute contains a dict of attributes, e.g. notes, etc.
                attributes.update(attribute)
            else:
                # Attribute is a string containing the attribute name
                attributes["attribute"] = attribute
            # Save the matched template, which is much shorter than the expanded pattern, to aid trouble-shooting
            attributes["notes"] = (
                attributes["notes"] + " " + f' r"{template}"' if attributes["notes"] else f'r"{template}"'
            )
            # Return the first matching pattern
            return attributes

    # Didn't match any patterns, so return empty attributes
    return attributes


@functools.cache
def get_livelihood_activity_label_map(activity_type: str) -> dict[str, dict]:
    """
    Return a dict of the attributes for the Livelihood Activities, stored in the ActivityLabel Django model.
    """
    label_map = {
        re.sub(r"\s+", " ", instance["activity_label"].strip().lower()): instance
        for instance in ActivityLabel.objects.filter(
            Q(status=ActivityLabel.LabelStatus.OVERRIDE) | Q(status=ActivityLabel.LabelStatus.IGNORE),
            activity_type=activity_type,
        ).values(
            "activity_label",
            "status",
            "strategy_type",
            "is_start",
            "product_id",
            "payment_product_id",
            "unit_of_measure_id",
            "currency_id",
            "season",
            "additional_identifier",
            "attribute",
            "notes",
        )
    }
    return label_map


@functools.cache
def get_label_attributes(label: str, activity_type: str) -> pd.Series:
    """
    Return the attributes for a LivelihoodActivity label from Column A in the Data, Data2, or Data3 worksheet.

    The most common labels are matched against the list or regular expressions returned from
    get_livelihood_activity_regexes(). This means that common patterns can be matched using
    aliases for product and unit of measure, without needing to maintain every possible label
    individually in the ActivityLabel model.

    Before looking for a regex match, if the label has a corresponding instance in the ActivityLabel
    model with status=OVERRIDE or status=IGNORE, then it returns the attributes from that instance. This allows us to
    support labels that are too complex to match with a regex. For example, the ButterProduction
    labels often contain the name of the milk that the butter is derived from, and so we need to
    return a CPC code that is different to the one matched by the product in the label. This also
    allows us to create new labels to support new BSSs without needing to update code. We use the
    ActivityLabel instances before testing the regexes, so that we can override the regexes if
    necessary, e.g. to ignore labels containing a product_id that doesn't match any of the
    ClassifiedProduct instances.

    The attributes are returned as a Pandas Series so that they are easily converted to a Dataframe.
    If the label isn't recognized at all, then it returns a Series of pd.NA.
    """
    label = prepare_lookup(label)
    try:
        return pd.Series(get_livelihood_activity_label_map(activity_type)[label])
    except KeyError:
        # No entry in the ActivityLabel model instance for this label, so attempt to match against the regexes
        attributes = get_livelihood_activity_regular_expression_attributes(label)
        return pd.Series(attributes)


def get_all_label_attributes(
    labels: pd.Series, activity_type: str, country_code: str | None, livelihood_zone_id: str | None
) -> pd.DataFrame:
    """
    Return a DataFrame of the attributes for all of the labels in the supplied Series.

    The Product, Unit of Measure and Season attributes are processed using the relevant Lookup classes so that the
    resulting DataFrame contains the correct identifiers for these attributes.

    The country_code and livelihood_zone_id parameters are optional so that this function can be used to test
    individual labels, but they should be provided when processing a BSS because the Season lookup is country-specific,
    and may rely on sub-national seasons using zone-specific aliases in some countries.
    """
    # Clear caches for the functions, so that we use the lastest data from the database
    get_label_attributes.cache_clear()
    get_livelihood_activity_label_map.cache_clear()

    # Prepare the lookups, so they cache the individual results
    classifiedproductlookup = ClassifiedProductLookup(
        require_match=False  # It is possible that there won't be any Product matches, e.g. for LivelihoodSummary labels
    )
    unitofmeasurelookup = UnitOfMeasureLookup(
        require_match=False  # It is possible that there won't be any Unit of Measure matches, e.g. for OtherCashIncome
    )
    seasonnamelookup = SeasonNameLookup(
        require_match=False  # It is possible that there won't be any Season matches, e.g. for OtherCashIncome
    )

    # Build a dataframe of the attributes for each Label, including lookups for Product, Unit of Measure and Season
    all_label_attributes = labels.apply(lambda x: get_label_attributes(x, activity_type)).fillna("")
    all_label_attributes = classifiedproductlookup.do_lookup(all_label_attributes, "product_id", "product_id")
    all_label_attributes["product_id"] = all_label_attributes["product_id"].replace(pd.NA, None)

    # If the product_id wasn't recognized, then it may be a product followed by an additional identifier,
    # e.g. "fruits - orange/mandarine".  For any failing product_id lookups, attempt to split the label into a product
    # and an additional identifier and if we get a matching product and a non-null additional identifier, then accept
    # the match and update the additional_identifier attribute.
    # Labels containing household members, e.g. "Femmes - construction - masonry", already have the household members
    # as the additional_identifier, so for those labels we also attempt the match and keep both parts of the identifier,
    # e.g. "femmes - masonry".
    has_household_labor_provider = (
        all_label_attributes.get("household_labor_provider", pd.Series("", index=all_label_attributes.index))
        .fillna("")
        .astype(str)
        .str.strip()
        .ne("")
    )
    unrecognized_product_mask = (
        all_label_attributes["product_id"].isna()
        & all_label_attributes["product_id_original"].fillna("").astype(str).str.strip().ne("")
        & (
            all_label_attributes["additional_identifier"].fillna("").astype(str).str.strip().eq("")
            | has_household_labor_provider
        )
    )
    for row, product_label in all_label_attributes.loc[unrecognized_product_mask, "product_id_original"].items():
        product_id, additional_identifier = classifiedproductlookup.get_prefix(product_label)
        if product_id and additional_identifier:
            existing_identifier = str(all_label_attributes.at[row, "additional_identifier"] or "").strip()
            all_label_attributes.at[row, "product_id"] = product_id
            all_label_attributes.at[row, "additional_identifier"] = (
                f"{existing_identifier} - {additional_identifier}" if existing_identifier else additional_identifier
            )

    # Note that we don't support additional identifiers in the payment_product_id.
    all_label_attributes = classifiedproductlookup.do_lookup(
        all_label_attributes, "payment_product_id", "payment_product_id"
    )
    all_label_attributes["payment_product_id"] = all_label_attributes["payment_product_id"].replace(pd.NA, None)
    all_label_attributes = unitofmeasurelookup.do_lookup(
        all_label_attributes, "unit_of_measure_id", "unit_of_measure_id"
    )
    all_label_attributes["unit_of_measure_id"] = all_label_attributes["unit_of_measure_id"].replace(pd.NA, None)
    # Convert the season alias to an actual Season.name, which is the natural key for a Season.
    # We only do this if the country_id is in the dataframe, so that we can use this function to test labels
    # outside the context of a BSS, e.g. in unit tests, without needing to define country-specific seasons.
    # The country_id is needed for an actual Season lookup because all the BSSs use Season 1 and Season 2 aliases for
    # the seasons and we need to know the Country (and maybe the Strategy Type) to limit the lookup to a small enough
    # set of rows that Season 1 and Season 2 can uniquely identify a specific Season.
    # The all_label_attributes dataframe should also contain a 'strategy_type' column, which will be used by the
    # lookup to restrict the possible matches to Seasons with a matching `purpose` (or those with a null purpose).
    if country_code:
        all_label_attributes["country_id"] = country_code
        all_label_attributes = seasonnamelookup.do_lookup(all_label_attributes, "season", "season")
        # Some countries have sub-national seasons, but still use 'Season 1' and 'Season 2' labels in their BSSs,
        # so we need to be able to match these labels to a specific set of sub-national seasons for each BSS. We do
        # this by overwriting the national-level season we just identified with a zone-specific season, if available.
        # Zone-specific seasons include the livelihood zone code in the alias, e.g. `Season 1 (NG04)`.
        if livelihood_zone_id:
            all_label_attributes["livelihood_zone_id"] = livelihood_zone_id
            all_label_attributes["zone_season"] = all_label_attributes[
                ["season_original", "livelihood_zone_id"]
            ].apply(
                lambda x: (
                    f"{x['season_original'].strip()} ({x['livelihood_zone_id']})"
                    if x["season_original"].strip()
                    else x["season_original"]
                ),
                axis=1,
            )
            all_label_attributes = seasonnamelookup.do_lookup(all_label_attributes, "zone_season", "zone_season")
            # Make a final season column that uses the zone-specific season if available and the national-level season, if not.
            all_label_attributes["season"] = all_label_attributes["zone_season"].fillna(all_label_attributes["season"])
            # Drop the intermediate columns used for the lookup
            all_label_attributes = all_label_attributes.drop(columns=["zone_season", "zone_season_original"])
        all_label_attributes["season"] = all_label_attributes["season"].astype(object).replace(pd.NA, None)
        # Check that we found an actual Season for any labels that contained a season alias
        unrecognized_seasons_df = all_label_attributes[
            (all_label_attributes["season_original"] != "") & (all_label_attributes["season"].isna())
        ]
        if not unrecognized_seasons_df.empty:
            columns = ["activity_label", "status", "strategy_type", "product_id", "season_original", "country_id"]
            if livelihood_zone_id:
                columns.append("livelihood_zone_id")
            raise ValueError(
                f"Unrecognized seasons in {activity_type} labels:\n" + unrecognized_seasons_df[columns].to_markdown()
            )

    # Make sure we keep the same index so we can match by row number
    all_label_attributes.index = labels.index

    # Sometimes, particularly for FoodPurchase, OtherExpenditure and OtherCashIncome, the label in column A
    # is the name of a Product, or an alias for one, with no other text. Therefore, for labels where we haven't
    # identified any attributes, we attempt to match the label as a Product name.  If we find a match, we set the
    # `activity_label` and the `additional_identifier` to the text of the label and set the `product_id`. We set the
    # `additional_identifier` so that we can differentiate between aggregate Livelihood Strategies under a high-level
    # Classified Product, e.g. Skilled Labor, without losing the specific text that was provided in the BSS.
    product_labels = labels[all_label_attributes["activity_label"] == ""].to_frame(name="label")
    if not product_labels.empty:
        product_labels["product_id"] = None
        for row, label in product_labels["label"].fillna("").astype(str).items():
            # Use get_prefix so that we match a leading product followed by additional text.
            product_id, additional_identifier = classifiedproductlookup.get_prefix(label)
            if product_id:
                product_labels.at[row, "product_id"] = product_id
        # Set the activity_label so that get_instances_from_dataframe() doesn't treat these as unrecognized labels
        product_labels.loc[product_labels["product_id"].notna(), "activity_label"] = product_labels.loc[
            product_labels["product_id"].notna(), "label"
        ]
        # Set the additional_identifier so that we can differentiate between different labels that map to the same product
        product_labels.loc[product_labels["product_id"].notna(), "additional_identifier"] = product_labels.loc[
            product_labels["product_id"].notna(), "label"
        ]
        # Labels that contain just a product name or alias and weren't recognized by an Activity Label or regular
        # expression always indicate a new Livelihood Strategy. The values in the row are the expenditure for
        # OtherPurchase, and descriptive notes, such as the task, for other strategy types.
        product_labels.loc[product_labels["product_id"].notna(), "is_start"] = True
        product_labels.loc[product_labels["product_id"].notna(), "attribute"] = "expenditure_or_activity_notes"
        # Copy the product labels back into the main dataframe
        all_label_attributes.update(product_labels.drop(columns=["label"]))

    # Store the common name to aid trouble-shooting.
    all_label_attributes = classifiedproductlookup.get_attribute(
        all_label_attributes,
        "product_id",
        "common_name_en",
        "product_common_name_en",
    ).replace(pd.NA, None)

    return all_label_attributes


@asset(io_manager_key="dataframe_excel_io_manager")
def livelihood_activity_label_recognition_dataframe(
    context: AssetExecutionContext,
    config: BSSMetadataConfig,
    livelihood_activity_label_dataframe: dict[str, pd.DataFrame],
    other_cash_income_label_dataframe: dict[str, pd.DataFrame],
    wild_foods_label_dataframe: dict[str, pd.DataFrame],
    livelihood_summary_label_dataframe: dict[str, pd.DataFrame],
) -> Output[dict[str, pd.DataFrame]]:
    """
    A saved spreadsheet showing how each BSS label is recognized, either from the ActivityLabel model or a regex.
    """
    # Build a dataframe of all the Activity Labels from all BSSs, including the attributes recognized from the labels,
    # including any labels that are matched directly as Products.
    product_name_map = dict(ClassifiedProduct.objects.values_list("cpc", "common_name_en").order_by("cpc"))
    all_labels_df = pd.DataFrame()
    for activity_type, bss_label_dataframes in [
        (
            ActivityLabel.LivelihoodActivityType.LIVELIHOOD_ACTIVITY,
            livelihood_activity_label_dataframe,
        ),
        (
            ActivityLabel.LivelihoodActivityType.OTHER_CASH_INCOME,
            other_cash_income_label_dataframe,
        ),
        (
            ActivityLabel.LivelihoodActivityType.WILD_FOODS,
            wild_foods_label_dataframe,
        ),
        (
            ActivityLabel.LivelihoodActivityType.LIVELIHOOD_SUMMARY,
            livelihood_summary_label_dataframe,
        ),
    ]:
        for bss, label_df in bss_label_dataframes.items():
            if label_df.empty:
                continue
            livelihood_zone_baseline = LivelihoodZoneBaseline.objects.get_by_natural_key(*bss.split("~")[1:])
            recognized_attributes_df = get_all_label_attributes(
                label_df["label"],
                activity_type,
                country_code=livelihood_zone_baseline.livelihood_zone.country_id,
                livelihood_zone_id=livelihood_zone_baseline.livelihood_zone_id,
            )
            recognized_attributes_df["product_name"] = (
                recognized_attributes_df["product_id"].map(product_name_map).fillna("")
            )
            recognized_attributes_df["payment_product_name"] = (
                recognized_attributes_df["payment_product_id"].map(product_name_map).fillna("")
            )

            # Join the recognized attributes to the label dataframe
            label_df["activity_type"] = activity_type
            label_df = label_df.join(
                recognized_attributes_df,
                how="left",
            )
            all_labels_df = pd.concat([all_labels_df, label_df], ignore_index=True)

    # Add the regular expressions
    regex_attributes_df = pd.DataFrame.from_records(
        all_labels_df["label"].astype(str).map(get_livelihood_activity_regular_expression_attributes)
    )
    classifiedproductlookup = ClassifiedProductLookup(require_match=False)
    regex_attributes_df = classifiedproductlookup.do_lookup(regex_attributes_df, "product_id", "product_id")
    regex_attributes_df = classifiedproductlookup.do_lookup(
        regex_attributes_df, "payment_product_id", "payment_product_id"
    )
    regex_attributes_df["product_name"] = regex_attributes_df["product_id"].map(product_name_map).fillna("")
    regex_attributes_df["payment_product_name"] = (
        regex_attributes_df["payment_product_id"].map(product_name_map).fillna("")
    )
    all_labels_df = all_labels_df.join(
        regex_attributes_df,
        how="left",
        lsuffix="",
        rsuffix="_regex",
    )

    # Add the labels from the database
    db_labels_df = pd.DataFrame.from_records(
        ActivityLabel.objects.annotate(label_lower=Lower("activity_label")).values(
            "label_lower",
            "activity_type",
            "status",
            "strategy_type",
            "is_start",
            "product_id",
            "payment_product_id",
            "unit_of_measure_id",
            "currency_id",
            "season",
            "additional_identifier",
            "attribute",
            "notes",
        )
    )
    db_labels_df["product_name"] = db_labels_df["product_id"].map(product_name_map).fillna("")
    db_labels_df["payment_product_name"] = db_labels_df["payment_product_id"].map(product_name_map).fillna("")
    all_labels_df = all_labels_df.join(
        db_labels_df.set_index(["label_lower", "activity_type"]),
        on=("label_lower", "activity_type"),
        how="left",
        lsuffix="",
        rsuffix="_db",
    )

    # Create a deduplicated dataframe of all of the labels
    summary_label_df = all_labels_df.sort_values(by=["label_lower", "activity_type", "row_number", "bss"])
    summary_label_df = (
        summary_label_df.groupby(["label_lower", "activity_type"])
        .agg(
            langs=(
                "lang",
                lambda x: ", ".join(x.sort_values().unique()),
            ),  # Create comma-separated list of unique languages
            datapoint_count_sum=("datapoint_count", "sum"),
            in_summary_sum=("in_summary", "sum"),
            unique_bss_count=("bss", pd.Series.nunique),
            min_row_number=("row_number", "min"),
            max_row_number=("row_number", "max"),
            bss_for_min_row=("bss", "first"),  # Assuming df is sorted by row_number within each group
            bss_for_max_row=("bss", "last"),  # Assuming df is sorted by row_number within each group
        )
        .reset_index()
    )
    summary_label_df = summary_label_df.sort_values(
        by=["min_row_number", "activity_type", "label_lower", "bss_for_min_row", "bss_for_max_row"]
    )
    summary_label_df = summary_label_df.rename(
        columns={"label_lower": "label", "datapoint_count_sum": "datapoint_count", "in_summary_sum": "summary_count"}
    )
    # Add an empty translation column, to match the structure of the ReferenceData label worksheets
    summary_label_df["translation"] = ""
    # For the summary labels repeat the attribute lookup, but without the country-specific season lookup
    summary_label_dfs = []
    for activity_type in summary_label_df["activity_type"].unique():
        activity_type_label_df = summary_label_df[summary_label_df["activity_type"] == activity_type]
        recognized_attributes_df = get_all_label_attributes(
            activity_type_label_df["label"],
            activity_type,
            country_code=None,
            livelihood_zone_id=None,
        )
        activity_type_label_df = activity_type_label_df.join(
            recognized_attributes_df,
            how="left",
        )
        activity_type_label_df["product_name"] = activity_type_label_df["product_id"].map(product_name_map).fillna("")
        activity_type_label_df["payment_product_name"] = (
            activity_type_label_df["payment_product_id"].map(product_name_map).fillna("")
        )
        summary_label_dfs.append(activity_type_label_df)

    # Concatenate all the activity type dataframes back into a single dataframe and put
    # the columns in the correct order to match the ReferenceData activity label worksheets
    summary_label_df = pd.concat(summary_label_dfs, ignore_index=True)[
        [
            "label",
            "langs",
            "datapoint_count",
            "summary_count",
            "unique_bss_count",
            "min_row_number",
            "max_row_number",
            "bss_for_min_row",
            "bss_for_max_row",
            "translation",
            "activity_type",
            "status",
            "is_start",
            "strategy_type",
            "attribute",
            "product_name",
            "payment_product_name",
            "unit_of_measure_id_original",
            "currency_id",
            "season",
            "additional_identifier",
            "notes",
            "household_labor_provider",
            "product_id",
            "payment_product_id",
            "activity_label",
        ]
    ]

    # Join the summary_label_df to the all_labels_df to add the attributes for the recognized labels.
    summary_label_df = summary_label_df.join(
        all_labels_df[
            [
                "label_lower",
                "activity_type",
                "activity_label_regex",
                "strategy_type_regex",
                "is_start_regex",
                "product_id_regex",
                "product_name_regex",
                "payment_product_id_regex",
                "payment_product_name_regex",
                "unit_of_measure_id_regex",
                "season_regex",
                "additional_identifier_regex",
                "attribute_regex",
                "notes_regex",
                "strategy_type_db",
                "is_start_db",
                "product_id_db",
                "product_name_db",
                "payment_product_id_db",
                "payment_product_name_db",
                "unit_of_measure_id_db",
                "season_db",
                "additional_identifier_db",
                "attribute_db",
                "notes_db",
            ]
        ]
        .drop_duplicates()
        .set_index(["label_lower", "activity_type"]),
        on=["label", "activity_type"],
        how="inner",
    )

    return Output(
        {"Label Summary": summary_label_df, "All Labels": all_labels_df},
        metadata={
            "num_labels": len(all_labels_df),
            "num_distinct_labels": len(summary_label_df),
            "num_used_labels": len(summary_label_df[summary_label_df["datapoint_count"] > 0]),
            "num_recognized_labels": len(summary_label_df[summary_label_df["activity_label"] != ""]),
            "pct_recognized_labels": (
                round(len(summary_label_df[summary_label_df["activity_label"] != ""]) / len(summary_label_df) * 100, 1)
                if len(summary_label_df) > 0
                else 0
            ),
            "pct_recognized_used_labels": (
                round(
                    len(
                        summary_label_df[
                            (summary_label_df["datapoint_count"] > 0) & (summary_label_df["activity_label"] != "")
                        ]
                    )
                    / len(summary_label_df[summary_label_df["datapoint_count"] > 0])
                    * 100,
                    1,
                )
                if len(summary_label_df) > 0
                else 0
            ),
        },
    )


def get_instances_from_dataframe(
    context: AssetExecutionContext,
    config: BSSMetadataConfig,
    df: pd.DataFrame,
    livelihood_zone_baseline: LivelihoodZoneBaseline,
    activity_type: str,
    num_header_rows: int,
    partition_key: str,
) -> Output[dict]:
    """
    LivelhoodStrategy and LivelihoodActivity instances extracted from the BSS from the Data, Data2 or Data3 worksheets.
    """
    if df.empty:
        # There are no Livelihood Activities in the BSS for this activity type,
        # so return an empty set of instances.
        return Output(
            {
                "LivelihoodStrategy": [],
                "LivelihoodActivity": [],
            },
            metadata={
                "num_livelihood_strategies": 0,
                "num_livelihood_activities": 0,
            },
        )

    worksheet_name = WORKSHEET_MAP[activity_type]

    errors = []

    # Save the natural key to the livelihood zone baseline for later use.
    livelihood_zone_baseline_key = [
        livelihood_zone_baseline.livelihood_zone_id,
        livelihood_zone_baseline.reference_year_end_date.isoformat(),
    ]

    # Save the identifier for Season 2 because we need it when creating MilkProduction and ButterProduction instances
    # Try to find zone-specific seasons first, and fall back to national-level seasons if necessary.
    seasonnamelookup = SeasonNameLookup()
    dairy_season2_names = []
    for purpose in ["MilkProduction", "ButterProduction"]:
        for alias in ["season 2", "saison 2", "2ème saison"]:
            # Try to find a zone-specific season first
            season_2 = seasonnamelookup.get(
                f"{alias} ({livelihood_zone_baseline.livelihood_zone_id})",
                country_id=livelihood_zone_baseline.livelihood_zone.country_id,
                purpose=purpose,
            )
            # Fall back to a general season if a zone-specific one isn't found
            if not season_2:
                season_2 = seasonnamelookup.get(
                    alias, country_id=livelihood_zone_baseline.livelihood_zone.country_id, purpose=purpose
                )
            # If we found a season, then there is no need to continue looking for other aliases
            if season_2:
                break
        if not season_2:
            raise ValueError(
                "Could not find a Season matching 'Season 2' for purpose '%s' in BSS %s" % (purpose, partition_key)
            )
        dairy_season2_names.append(season_2)

    # Prepare a lookup for ClassifiedProduct, so it caches and reuses the results of .get() lookups
    classifiedproductlookup = ClassifiedProductLookup()

    # Get a dataframe of the Wealth Groups for each column
    wealth_group_df = get_wealth_group_dataframe(df, livelihood_zone_baseline, worksheet_name, partition_key)
    value_columns = df.columns[1:].tolist()

    # Summary columns are those with a Wealth Group Category but not a Community
    summary_columns = wealth_group_df[
        (wealth_group_df["wealth_group_category"].notnull()) & (wealth_group_df["community"].isnull())
    ]["bss_column"].tolist()

    # Get a dataframe of the attributes for each label in column A
    all_label_attributes = get_all_label_attributes(
        df["A"],
        activity_type,
        livelihood_zone_baseline.livelihood_zone.country_id,
        livelihood_zone_baseline.livelihood_zone_id,
    )

    # Check that we recognize all of the activity labels
    # The unrecognized labels are rows after the header rows where column A is not blank,
    # but the matching row in all_label_attributes dataframe has a blank activity_label.
    # Group the resulting dataframe so that we have a label and a list of the rows where it occurs.
    allow_unrecognized_labels = True
    # Identify rows where Column A is non-empty and the label wasn't recognized
    unrecognized_labels = df.iloc[num_header_rows:][
        (df["A"].iloc[num_header_rows:] != "") & (all_label_attributes.iloc[num_header_rows:]["activity_label"] == "")
    ]
    if unrecognized_labels.empty:
        # Keep the same shape as the non-empty case (label, rows, datapoint_count, in_summary)
        unrecognized_labels = pd.DataFrame(columns=["label", "rows", "datapoints", "summary_datapoints"])
    else:
        # Boolean mask of which cells are used
        # Count datapoints per row
        unrecognized_labels["datapoint_count"] = unrecognized_labels.loc[:, value_columns].apply(
            lambda row: sum((row != 0) & (row != "")), axis="columns"
        )
        # Count datapoints per row that are in the summary columns
        unrecognized_labels["summary_datapoint_count"] = unrecognized_labels.loc[:, summary_columns].apply(
            lambda row: sum((row != 0) & (row != "")), axis="columns"
        )
        # Aggregate datapoint count by label
        unrecognized_labels.loc[:, "label"] = prepare_lookup(unrecognized_labels["A"])
        unrecognized_labels = (
            unrecognized_labels.groupby("label")
            .agg(
                rows=("A", lambda x: ",".join(x.index.astype(str))),
                datapoints=("datapoint_count", "sum"),
                summary_datapoints=("summary_datapoint_count", "sum"),
            )
            .reset_index()
        )
        # Sort the rows by the first row number where the label occurs
        unrecognized_labels = unrecognized_labels.sort_values(
            by="rows", key=lambda x: x.str.split(",").str.get(0).astype(int)
        )
        message = f"Unrecognized {activity_type} labels:\n\n" + unrecognized_labels.to_markdown(index=False)
        if allow_unrecognized_labels:
            context.log.warning(message)
        else:
            raise ValueError(message)

    # Process the main part of the sheet to find the Livelihood Activities

    # Regex matching is unreliable because of inconsistencies across BSSs from different countries. However, there are
    # a finite number of activity labels (the value in column A) in use across the global set of BSSs. Therefore,
    # we map the strings to attributes directly.

    # Some of the attributes, such as the Product apply to the following rows as well as the row that they are defined
    # on. Similarly, some values in Column A can appear in more than one LivelihoodStrategy, such as PaymentInKind and
    # OtherCashIncome - the labor description is the same but the compensation is different.
    # Therefore, we iterate over the rows rather than attempting to use vector operations.

    # Initialize variables
    strategy_type = None
    activity_attribute = None
    activity_field_names = None
    numeric_activity_field_names = set()
    livelihood_strategy = previous_livelihood_strategy = None
    livelihood_strategies = []
    livelihood_activities = []
    livelihood_activities_for_strategy = previous_livelihood_activities_for_strategy = []
    # Rows containing attributes that appear before any LivelihoodStrategy has started, for example because the
    # label that starts the strategy (such as 'lait de chamelle') has been deleted from the BSS. These rows are
    # ignored and reported as a single error so that the remaining Livelihood Activities in the BSS still load.
    orphan_rows: list[tuple[int, str, str]] = []

    def report_orphan_rows():
        """
        Record an error for any rows with attributes that were found without an existing Livelihood Strategy.
        """
        if orphan_rows:
            errors.append(
                "Found attributes without an existing LivelihoodStrategy in rows %s-%s, so these rows have been "
                "ignored. Check whether the label that starts the LivelihoodStrategy is missing from row %s or "
                "earlier:\n%s"
                % (
                    orphan_rows[0][0],
                    orphan_rows[-1][0],
                    orphan_rows[0][0],
                    "\n".join(
                        f"  row {orphan_row}: '{orphan_label}': {orphan_attributes}"
                        for orphan_row, orphan_label, orphan_attributes in orphan_rows
                    ),
                )
            )
            orphan_rows.clear()

    def finalize_strategy():
        """
        Finalize and save the current Livelihood Strategy if it has non-empty Livelihood Activities.

        I.e. provided that it has at least one Livelihood Activity where there is some income,
        expenditure or consumption. This excludes empty activities that only contain attributes for,
        for example, 'type_of_milk_sold_or_other_uses'.
        """
        nonlocal livelihood_strategies
        nonlocal livelihood_activities
        nonlocal column
        try:
            # For MeatProduction, if animals_slaughtered is null/0 or carcass_weight is null/0, then a
            # percentage_kcals of 0 is not meaningful (it results from the BSS formula evaluating to 0
            # because there are no animals or no carcass weight). Set it to None so that the activity is
            # treated as empty and not saved to the database.
            if livelihood_strategy and livelihood_strategy["strategy_type"] == "MeatProduction":
                for livelihood_activity in livelihood_activities_for_strategy:
                    if (
                        not livelihood_activity.get("animals_slaughtered")
                        or not livelihood_activity.get("carcass_weight")
                    ) and livelihood_activity.get("percentage_kcals") == 0:
                        livelihood_activity["percentage_kcals"] = None

            # Find the non-empty livelihood activities. We only want to save Livelihood Strategies and Livelihood
            # Activities where there is at least one Livelihood Activity that has non-zero income, expenditure,
            # or consumption. We deliberately ignore Livelihood Activities that contain only zero values because
            # otherwise we end up with duplicate Livelihood Strategies and Activities from unused rows in the BSS.
            # Also ignore any livelihood activities that don't have a Wealth Category component to the Wealth Group
            # natural key. These are from blank columns between Wealth Category groups in the BSS, which sometimes
            # contain data where values or formulae have been copied across all the columns in a row.
            non_empty_livelihood_activities = [
                livelihood_activity
                for livelihood_activity in livelihood_activities_for_strategy
                if livelihood_activity["wealth_group"][2]  # Make sure there is a Wealth Category
                and any(
                    (field in livelihood_activity and livelihood_activity[field])
                    for field in [
                        "quantity_produced",  # MilkProduction may have quantity_produced but not any of the others.
                        "income",
                        "expenditure",
                        "kcals_consumed",
                        "percentage_kcals",
                    ]
                )
            ]

            # If any Baseline Wealth Group has data for this Livelihood Strategy, then save a Livelihood Activity for
            # every Baseline Wealth Group, so that a Wealth Group that doesn't undertake the strategy is reported as 0
            # rather than null. The 0 values are set by fill_zero_values_for_baseline_wealth_groups() once all the
            # strategies are finalized, because ButterProduction can still move kcals to a MilkProduction strategy.
            baseline_wealth_groups = {
                tuple(livelihood_activity["wealth_group"])
                for livelihood_activity in non_empty_livelihood_activities
                if livelihood_activity["wealth_group"][3] == ""
            }
            if baseline_wealth_groups and activity_type != ActivityLabel.LivelihoodActivityType.LIVELIHOOD_SUMMARY:
                for livelihood_activity in livelihood_activities_for_strategy:
                    wealth_group = tuple(livelihood_activity["wealth_group"])
                    if (
                        wealth_group[2]  # Make sure there is a Wealth Category
                        and wealth_group[3] == ""  # Baseline Wealth Groups only
                        and wealth_group not in baseline_wealth_groups  # Don't add a second column for a Wealth Group
                    ):
                        non_empty_livelihood_activities.append(livelihood_activity)
                        baseline_wealth_groups.add(wealth_group)

            # Don't save Livelihood Strategies from the Data worksheet that are captured in more detail on the
            # Data2 or Data3 worksheets. These strategies have entries in the Data sheet like
            # 'Construction cash income -- see Data2'
            if non_empty_livelihood_activities:
                # Assertion to prevent linting from complaining about possible None values
                assert livelihood_strategy is not None, (
                    "Found Livelihood Activities from row %s, but there is no Livelihood Strategy defined." % row
                )
                if _is_see_other_worksheet_label(livelihood_strategy["activity_label"]):
                    non_empty_livelihood_activities = []

            if non_empty_livelihood_activities:
                # Finalize the livelihood strategy and activities, making various adjustments for quirks in the BSS

                # Assertion to prevent linting from complaining about possible None values
                assert livelihood_strategy is not None, (
                    "Found Livelihood Activities from row %s, but there is no Livelihood Strategy defined." % row
                )

                # Copy the product_id for MilkProduction and ButterProduction from the previous livelihood strategy
                # if necessary.
                if (
                    livelihood_strategy["strategy_type"] in ["MilkProduction", "ButterProduction"]
                    and ("product_id" not in livelihood_strategy or not livelihood_strategy["product_id"])
                    and livelihood_strategy["season"] in dairy_season2_names
                    and previous_livelihood_strategy
                    and "product_id" in previous_livelihood_strategy
                    and previous_livelihood_strategy["product_id"]
                ):
                    livelihood_strategy["attribute_rows"]["product_id"] = row
                    livelihood_strategy["product_id"] = previous_livelihood_strategy["product_id"]

                # Copy the milking_animals for camels and cattle from the previous livelihood activities
                # if necessary.
                if (
                    livelihood_strategy["strategy_type"] == "MilkProduction"
                    and livelihood_strategy["season"] in dairy_season2_names
                    and previous_livelihood_activities_for_strategy
                ):
                    # Assertion to prevent linting from complaining about possible None values
                    assert previous_livelihood_strategy is not None, (
                        "Found Previous Livelihood Activities from row %s, but there is no Previous Livelihood Strategy defined."
                        % row
                    )
                    if (
                        "milking_animals" in previous_livelihood_strategy["attribute_rows"]
                        and "milking_animals" not in livelihood_strategy["attribute_rows"]
                    ):
                        livelihood_strategy["attribute_rows"]["milking_animals"] = row
                        for i in range(len(previous_livelihood_activities_for_strategy)):
                            if "milking_animals" in previous_livelihood_activities_for_strategy[i]:
                                livelihood_activities_for_strategy[i]["milking_animals"] = (
                                    previous_livelihood_activities_for_strategy[i]["milking_animals"]
                                )

                # Calculate kcals_consumed if the livelihood activity only contains the percentage_kcals.
                # This is typical for ButterProduction and consumption of green crops.
                # Derive it by multiplying percentage_kcals by:
                #   2100 (kcals per person per day) * 365 (days per year) * average_household_size (from Row 40)
                if (
                    "percentage_kcals" in livelihood_strategy["attribute_rows"]
                    and "kcals_consumed" not in livelihood_strategy["attribute_rows"]
                ):
                    livelihood_strategy["attribute_rows"]["kcals_consumed"] = row
                    for i, livelihood_activity in enumerate(livelihood_activities_for_strategy):
                        # Set the column for troubleshooting
                        column = value_columns[i]
                        # The household size will always be the 4th header row in the dataframe, even though the
                        # original row number (which is the index) will be different between the Data and Data3
                        # worksheets
                        household_size = df.loc[df.index[3], value_columns[i]]

                        # Convert to numeric to handle string values (e.g., "6" instead of 6)
                        try:
                            percentage_kcals = (
                                float(livelihood_activity["percentage_kcals"])
                                if livelihood_activity.get("percentage_kcals") not in ("", None)
                                else None
                            )
                        except (ValueError, TypeError):
                            percentage_kcals = None

                        try:
                            household_size_numeric = (
                                float(household_size) if household_size not in ("", None) else None
                            )
                        except (ValueError, TypeError):
                            household_size_numeric = None

                        # Keep a recorded 0 percentage_kcals as 0 kcals_consumed, rather than None
                        livelihood_activity["kcals_consumed"] = (
                            percentage_kcals * 2100 * 365 * household_size_numeric
                            if percentage_kcals is not None and household_size_numeric
                            else None
                        )

                # Normalize the `type_of_milk_sold_or_other_uses`, e.g. from `type of milk sold/other use (skim=0, whole=1)`  # NOQA: E501
                if "type_of_milk_sold_or_other_uses" in livelihood_strategy["attribute_rows"]:
                    for livelihood_activity in livelihood_activities_for_strategy:
                        livelihood_activity["type_of_milk_sold_or_other_uses"] = (
                            MilkProduction.MilkType.WHOLE
                            if livelihood_activity["type_of_milk_sold_or_other_uses"]
                            else MilkProduction.MilkType.SKIM
                        )

                # Add the `type_of_milk_consumed`, because it is not present in any current BSS
                if (
                    livelihood_strategy["strategy_type"] == "MilkProduction"
                    and "type_of_milk_consumed" not in livelihood_strategy["attribute_rows"]
                ):
                    livelihood_strategy["attribute_rows"]["type_of_milk_consumed"] = row
                    for livelihood_activity in livelihood_activities_for_strategy:
                        # We assume that people drink whole milk. This is not always true, but is the assumption
                        # that is embedded in the ButterProduction calculations in current BSSs
                        livelihood_activity["type_of_milk_consumed"] = MilkProduction.MilkType.WHOLE

                # Move the kcals_consumed and percentage_kcals from ButterProduction
                # to the associated MilkProduction livelihood activities.
                # The current BSSs only record the percentage_kcals for milk and butter consumption combined,
                # and don't contain sufficient information to split the kcals_consumed between milk and butter
                # (or cheese). However, we want to consider this consumption as part of the MilkProduction
                # livelihood strategy, rather than ButterProduction, even though the percentage_kcals
                # immediately follow the ButterProduction rows in the BSS.
                if (
                    livelihood_strategy["strategy_type"] == "ButterProduction"
                    and "percentage_kcals" in livelihood_strategy["attribute_rows"]
                    and any(
                        livelihood_activity.get("percentage_kcals")
                        for livelihood_activity in livelihood_activities_for_strategy
                    )
                ):
                    # Find the corresponding MilkProduction livelihood strategy
                    # First, find the equivalent MilkProduction season for the current ButterProduction strategy.
                    # Try to find a Zone-specific season first, and fall back to a general season if necessary.
                    milk_season = seasonnamelookup.get(
                        f'{livelihood_strategy["season_original"]} ({livelihood_zone_baseline.livelihood_zone_id})',
                        country_id=livelihood_zone_baseline.livelihood_zone.country_id,
                        purpose="MilkProduction",
                    )
                    if not milk_season:
                        milk_season = seasonnamelookup.get(
                            livelihood_strategy["season_original"],
                            country_id=livelihood_zone_baseline.livelihood_zone.country_id,
                            purpose="MilkProduction",
                        )
                    if not milk_season:
                        raise ValueError(
                            f"Could not find a MilkProduction Season matching '{livelihood_strategy['season_original']}' "
                            f"from ButterProduction strategy for season '{livelihood_strategy['season_original']}' "
                            f"({livelihood_strategy['season']}) at row {livelihood_strategy['bss_row']} from:\n"
                        )
                    # Next, find the candidate MilkProduction strategies
                    milk_strategy = None
                    milk_strategies = [
                        strategy
                        for strategy in reversed(livelihood_strategies)
                        if strategy["strategy_type"] == "MilkProduction"
                    ]
                    # Test each strategy in turn
                    for strategy in milk_strategies:
                        if (
                            # Season for the current LivelihoodStrategy hasn't been converted to a natural key yet,
                            # so coerce it to a list for comparison
                            strategy["season"] == [milk_season]
                            and strategy["additional_identifier"] == livelihood_strategy["additional_identifier"]
                        ):
                            milk_strategy = strategy
                            break
                    if not milk_strategy:
                        # Keep only the required attributes so that the error message is clearer
                        milk_strategies = [
                            {
                                k: strategy[k]
                                for k in [
                                    "bss_row",
                                    "strategy_type",
                                    "season_original",
                                    "season",
                                    "product_id",
                                    "additional_identifier",
                                ]
                            }
                            for strategy in milk_strategies
                        ]
                        raise ValueError(
                            f"Could not find the MilkProduction Livelihood Strategy associated with "
                            f"the ButterProduction strategy for season '{livelihood_strategy['season_original']}' "
                            f"({livelihood_strategy['season']}) at row {livelihood_strategy['bss_row']} from:\n"
                            f"{'\n'.join([str(strategy) for strategy in milk_strategies])}"
                        )
                    milk_activities = {
                        tuple(activity["wealth_group"]): activity  # Convert list to tuple to make it hashable
                        for activity in livelihood_activities
                        if activity["livelihood_strategy"]
                        == milk_strategy["livelihood_zone_baseline"]
                        + [
                            milk_strategy["strategy_type"],
                            milk_strategy["product_id"],
                            milk_strategy["season"][0],
                            milk_strategy["additional_identifier"],
                        ]
                    }
                    moved_any = False
                    for butter_activity in livelihood_activities_for_strategy:
                        if butter_activity["percentage_kcals"] or butter_activity["percentage_kcals"] == 0:
                            milk_activity = milk_activities.get(tuple(butter_activity["wealth_group"]))
                            if not milk_activity or "percentage_kcals" in milk_activity:
                                continue
                            # We found a matching MilkProduction activity that doesn't already have
                            # percentage_kcals set, so move the values across
                            moved_any = True
                            for field in ["percentage_kcals", "kcals_consumed"]:
                                milk_activity[field] = butter_activity.pop(field)
                    if moved_any:
                        # Add the fields to the MilkProduction strategy's attribute_rows
                        for field in ["percentage_kcals", "kcals_consumed"]:
                            if (
                                field not in milk_strategy["attribute_rows"]
                                and field in livelihood_strategy["attribute_rows"]
                            ):
                                milk_strategy["attribute_rows"][field] = livelihood_strategy["attribute_rows"][field]
                                field_row = livelihood_strategy["attribute_rows"][field]
                                # A calculated kcals_consumed points at the next strategy's row and has no source
                                if field_row in livelihood_strategy["row_sources"]:
                                    milk_strategy["row_sources"][field_row] = livelihood_strategy["row_sources"][
                                        field_row
                                    ]
                        # If we have moved all of the percentage_kcals and kcals_consumed from the ButterProduction
                        # livelihood activities, then remove these attributes from the ButterProduction strategy.
                        for field in ["percentage_kcals", "kcals_consumed"]:
                            if not any(
                                field in livelihood_activity
                                and (livelihood_activity[field] or livelihood_activity[field] == 0)
                                for livelihood_activity in livelihood_activities_for_strategy
                            ):
                                del livelihood_strategy["attribute_rows"][field]

                # Add the `times_per_year` to FoodPurchase, PaymentInKind and OtherCashIncome,
                # because it is not in the current BSSs
                if (
                    "times_per_month" in livelihood_strategy["attribute_rows"]
                    and "months_per_year" in livelihood_strategy["attribute_rows"]
                    and "times_per_year" not in livelihood_strategy["attribute_rows"]
                    and "times_per_year" in activity_field_names
                ):
                    livelihood_strategy["attribute_rows"]["times_per_year"] = row
                    for livelihood_activity in livelihood_activities_for_strategy:
                        livelihood_activity["times_per_year"] = (
                            livelihood_activity["times_per_month"] * livelihood_activity["months_per_year"]
                            if livelihood_activity["times_per_month"] and livelihood_activity["months_per_year"]
                            else 0
                        )

                # Calculate the times per year if the livelihood activity only contains the unit_multiple or
                # people_per_household and the kcals_consumed. For some livelihood strategies, this is implicit in
                # the formula used to calculate percentage_kcals in the BSS. For example:
                # School Feeding: `=IF(B534="","",B534/B$40*5/12*5/7*0.33)`.
                # I.e. percentage_kcals = number_of_children / average_household_size * 5/12 * 5/7 * 0.33,
                # which implies that children receive school meals 5 days a week, 5 months a year, and those meals
                # contain 1/3 of the required daily kcals, i.e. 2100 / 3 = 700 kcals.
                # We can calculate the times_per_year by dividing the kcals_consumed by the kcals_per_unit and the
                # unit_multiple (i.e. the number of children receiving school meals). This will give the correct
                # answer even if the number of months per year or days per week is different. However, it will not
                # return the correct answer if the formula in the BSS is using a different value for the percentage
                # of daily calories per person provided by the school meals, typically 0.33.
                # Similarly, for Labor Migration: `=IF(B553="","",B553/B$40*B554/12)`
                # I.e. percentage_kcals = number_of_people / average_household_size * number_of_months / 12.
                # which implies that household members who migrate temporarily do not consume the household's food
                # during those months and instead obtain their full kcals (2100) from other sources.
                if (
                    "percentage_kcals" in livelihood_strategy["attribute_rows"]
                    and (
                        "unit_multiple" in livelihood_strategy["attribute_rows"]
                        or "people_per_household" in livelihood_strategy["attribute_rows"]
                    )
                    and "product_id" in livelihood_strategy["attribute_rows"]
                    and "times_per_year" not in livelihood_strategy["attribute_rows"]
                    and "times_per_year" in activity_field_names
                ):
                    livelihood_strategy["attribute_rows"]["times_per_year"] = row
                    for i, livelihood_activity in enumerate(livelihood_activities_for_strategy):
                        # Set the column for troubleshooting
                        column = value_columns[i]
                        kcals_per_unit = classifiedproductlookup.get_instance(
                            livelihood_strategy["product_id"]
                        ).kcals_per_unit
                        number_of_units = livelihood_activity.get("unit_multiple", None) or livelihood_activity.get(
                            "people_per_household", None
                        )
                        if kcals_per_unit == 2100:
                            # Labor Migration (see the `payment_per_time` handling below): the migrant obtains
                            # their full daily kcals (2100) elsewhere for the whole time that they are away, so
                            # dividing kcals_consumed by kcals_per_unit gives the number of days away, not the
                            # number of times per year that the household is paid.
                            # The BSS doesn't record the number of times that the migrant is paid/remits. It only
                            # records the `payment_per_time` (e.g. "savings/remittance each time (per person)") and
                            # the total `income`, which are both entered directly. Therefore, for
                            # OtherCashIncome we derive times_per_year from those values, so that
                            # income = payment_per_time * people_per_household * times_per_year always holds.
                            # For example, NG04 'Data'!Q632 has 1 person away for 1 month, with 15000 each time
                            # and 30000 income, i.e. 2 payments; and 'Data'!H632 has 1 person away for 2 months,
                            # with 7000 each time and 7000 income, i.e. 1 payment.
                            # If the income or payment_per_time are not available (e.g. for PaymentInKind), then
                            # assume that migrants are paid/remit once per month that they are away, so
                            # times_per_year is months_per_year, not a kcal-based calculation.
                            income = livelihood_activity.get("income")
                            payment_per_time = livelihood_activity.get("payment_per_time")
                            if (
                                livelihood_strategy["strategy_type"] == "OtherCashIncome"
                                and income
                                and payment_per_time
                                and number_of_units
                            ):
                                livelihood_activity["times_per_year"] = income / (payment_per_time * number_of_units)
                            else:
                                livelihood_activity["times_per_year"] = livelihood_activity.get("months_per_year") or 0
                        else:
                            livelihood_activity["times_per_year"] = (
                                round(livelihood_activity["kcals_consumed"] / kcals_per_unit / number_of_units)
                                if number_of_units
                                and kcals_per_unit
                                and livelihood_activity["kcals_consumed"] is not None
                                else 0
                            )

                # Add the `quantity_purchased` to FoodPurchase and OtherPurchase, if it is missing.
                if (
                    livelihood_strategy["strategy_type"] in ["FoodPurchase", "OtherPurchase"]
                    and "quantity_purchased" in activity_field_names
                    and "quantity_purchased" not in livelihood_strategy["attribute_rows"]
                    and "times_per_year" in livelihood_strategy["attribute_rows"]
                    and "unit_multiple" in livelihood_strategy["attribute_rows"]
                ):
                    livelihood_strategy["attribute_rows"]["quantity_purchased"] = row
                    for i, livelihood_activity in enumerate(livelihood_activities_for_strategy):
                        # Set the column for troubleshooting
                        column = value_columns[i]
                        livelihood_activity["quantity_purchased"] = (
                            livelihood_activity["unit_multiple"] * livelihood_activity["times_per_year"]
                            if livelihood_activity.get("times_per_year") and livelihood_activity.get("unit_multiple")
                            else 0
                        )

                # Add the `payment_per_time` and `unit_of_measure` to PaymentInKind, if they are missing.
                # For example, labor migration is recorded in the BSS as the number of household members who
                # migrate, and the number of months that they are absent for. This is coded as a product (S9HD)
                # with a kcals_per_unit of 2100, so the payment_per_time is 1 and the unit_of_measure is 'ea'.
                if (
                    "payment_per_time" in activity_field_names
                    and "payment_per_time" not in livelihood_strategy["attribute_rows"]
                    and "product_id" in livelihood_strategy["attribute_rows"]
                ):
                    kcals_per_unit = classifiedproductlookup.get_instance(
                        livelihood_strategy["product_id"]
                    ).kcals_per_unit
                    if kcals_per_unit == 2100:
                        livelihood_strategy["attribute_rows"]["payment_per_time"] = row
                        if "unit_of_measure_id" not in livelihood_strategy["attribute_rows"]:
                            livelihood_strategy["attribute_rows"]["unit_of_measure_id"] = row
                            livelihood_strategy["unit_of_measure_id"] = "ea"
                        for livelihood_activity in livelihood_activities_for_strategy:
                            livelihood_activity["payment_per_time"] = 1

                # Add the natural keys for the livelihood strategy to the activities.
                # This is the last step so that we are sure that the attributes in the livelihood_strategy are
                # final. For example, the Season 1, etc. alias has been replaced with the real natural key.
                for i, livelihood_activity in enumerate(livelihood_activities_for_strategy):
                    livelihood_activity["livelihood_strategy"] = livelihood_zone_baseline_key + [
                        livelihood_strategy["strategy_type"],
                        livelihood_strategy["product_id"] or "",  # Natural key components must be "" rather than None
                        livelihood_strategy["season"] or "",  # Natural key components must be "" rather than None
                        livelihood_strategy["additional_identifier"],
                    ]

                # Natural keys are always a list, so convert the season name if it is set
                if livelihood_strategy["season"]:
                    livelihood_strategy["season"] = [livelihood_strategy["season"]]

                # Some Livelihood Activities are only partially defined and have data for the Wealth Groups,
                # but not for the Summary. In these cases, we can ignore the Wealth Group-level Livelihood Activity
                # data. Note that if there is Summary data, then we need to include the Livelihood Strategy and
                # Activities in the fixture, or raise an exception.
                strategy_is_valid = True

                # Find the non-empty summary activities, so we can use them to decide whether to raise errors.
                # Note that we don't count activities that have 0 values for income, expenditure, etc.
                non_empty_summary_activities = [
                    livelihood_activity
                    for livelihood_activity in livelihood_activities_for_strategy
                    if livelihood_activity["wealth_group"][3] == ""
                    and any(
                        (field in livelihood_activity and livelihood_activity[field])
                        for field in [
                            "quantity_produced",  # MilkProduction may have quantity_produced but not any of the others.
                            "income",
                            "expenditure",
                            "kcals_consumed",
                            "percentage_kcals",
                        ]
                    )
                ]

                # Check the Livelihood Strategy has a Season if one is required.
                # (e.g. for MilkProduction and ButterProduction).
                if (
                    livelihood_strategy["strategy_type"] in LivelihoodStrategy.REQUIRES_SEASON
                    and activity_type != ActivityLabel.LivelihoodActivityType.LIVELIHOOD_SUMMARY
                    and ("season" not in livelihood_strategy or not livelihood_strategy["season"])
                ):
                    strategy_is_valid = False
                    # Include the header rows so that we can see which Wealth Groups are affected
                    rows = df.index[:num_header_rows].tolist() + [livelihood_strategy["bss_row"]]
                    error_message = "Cannot determine season from '%s' for %s %s on row %s for label '%s':\n%s" % (
                        livelihood_strategy["season_original"],
                        "summary" if non_empty_summary_activities else "non-summary",
                        livelihood_strategy["strategy_type"],
                        livelihood_strategy["bss_row"],
                        livelihood_strategy["activity_label"],
                        get_sample_data(df, rows).to_markdown(),
                    )
                    if not non_empty_summary_activities:
                        # No summary activities so we don't need to log an error, a warning is sufficient
                        context.log.warning(error_message)
                    else:
                        # Summary activities exist, so we need to raise an error
                        errors.append(error_message)

                # Check the Livelihood Strategy has a product_id if one is required.
                if (
                    livelihood_strategy["strategy_type"] in LivelihoodStrategy.REQUIRES_PRODUCT
                    and activity_type != ActivityLabel.LivelihoodActivityType.LIVELIHOOD_SUMMARY
                    and ("product_id" not in livelihood_strategy or not livelihood_strategy["product_id"])
                ):
                    strategy_is_valid = False
                    # Include the header rows so that we can see which Wealth Groups are affected
                    rows = df.index[:num_header_rows].tolist() + [livelihood_strategy["bss_row"]]
                    error_message = "Cannot determine product_id from '%s' for %s %s on row %s for label '%s':\n%s" % (
                        livelihood_strategy["product_id_original"],
                        "summary" if non_empty_summary_activities else "non-summary",
                        livelihood_strategy["strategy_type"],
                        livelihood_strategy["bss_row"],
                        livelihood_strategy["activity_label"],
                        get_sample_data(df, rows).to_markdown(),
                    )
                    if not non_empty_summary_activities:
                        # No summary activities so we don't need to log an error, a warning is sufficient
                        context.log.warning(error_message)
                    else:
                        # Summary activities exist, so we need to raise an error
                        errors.append(error_message)

                # For invalid strategies, we have appended an error, and can raise them all at the end.
                if strategy_is_valid:

                    # Add the natural keys to support lookups and foreign key validation
                    livelihood_strategy["natural_key"] = livelihood_strategy["livelihood_zone_baseline"] + [
                        livelihood_strategy["strategy_type"],
                        livelihood_strategy["product_id"] or "",  # Natural key components must be "" rather than None
                        # livelihood_strategy['season'] is a natural key itself, so it is stored as a list even though it only
                        # has a single component - the season name - so take the first element of the list.
                        # Natural key components must be "" rather than None
                        livelihood_strategy["season"][0] if livelihood_strategy["season"] else "",
                        livelihood_strategy["additional_identifier"],
                    ]
                    for livelihood_activity in non_empty_livelihood_activities:
                        livelihood_activity["natural_key"] = (
                            livelihood_activity["wealth_group"][
                                :3
                            ]  # code, reference_year_end_date, wealth_group_category
                            + livelihood_activity["livelihood_strategy"][
                                2:
                            ]  # strategy_type, product_id, season, additional_identifier
                            + [livelihood_activity["wealth_group"][3]]  # full_name
                        )

                    # Append the stategies and activities to the lists of instances to create.
                    livelihood_strategies.append(livelihood_strategy)
                    livelihood_activities += non_empty_livelihood_activities

        except Exception as e:
            raise RuntimeError(
                "Unhandled error in BSS %s saving Livelihood Strategy from '%s'!%s with label '%s'"
                % (
                    partition_key,
                    worksheet_name,
                    livelihood_strategy["bss_row"],
                    livelihood_strategy["activity_label"],
                )
            ) from e

    def initialize_strategy():
        """
        Initialize a new Livelihood Strategy for the current row.
        """
        nonlocal strategy_type
        nonlocal previous_livelihood_strategy
        nonlocal previous_livelihood_activities_for_strategy
        nonlocal livelihood_strategy
        nonlocal livelihood_activities_for_strategy
        nonlocal activity_attribute
        nonlocal activity_field_names
        nonlocal numeric_activity_field_names

        # There are cases where attributes get copied to the new Livelihood Strategy or Livelihood Activities,
        # notably for MilkProduction and ButterProduction for camels and cattle.
        # Therefore, take a copy of the previous livelihood_strategy in case we need it.
        previous_livelihood_strategy = livelihood_strategy.copy() if livelihood_strategy else None
        previous_livelihood_activities_for_strategy = [
            livelihood_activity.copy() for livelihood_activity in livelihood_activities_for_strategy
        ]

        # Headings like CROP PRODUCTION: set the strategy type for subsequent rows.
        # Some other labels imply specific strategy types, such as MilkProduction, MeatProduction or LivestockSales
        # For Livelihood Summary activities, the strategy_type is always set from the label_attributes.
        if (
            label_attributes["strategy_type"]
            or activity_type == ActivityLabel.LivelihoodActivityType.LIVELIHOOD_SUMMARY
        ):
            strategy_type = label_attributes["strategy_type"]

            # In the Summary section at the top of the Data worksheet, many of the labels are ambiguous but the
            # rows are organized into percentage_kcals, income and expenditure sections. Therefore, we can set the
            # Strategy Type based on the activity_attribute.
            if strategy_type == "ReliefGift_or_Purchase":
                if activity_attribute in ("percentage_kcals", "income"):
                    strategy_type = LivelihoodStrategyType.RELIEF_GIFT_OTHER
                elif activity_attribute == "expenditure":
                    strategy_type = LivelihoodStrategyType.OTHER_PURCHASE
                else:
                    errors.append(
                        "Invalid strategy_type %s for attribute %s from label '%s' on row %s"
                        % (strategy_type, activity_attribute, label, row)
                    )
                    activity_attribute = None
            elif strategy_type == "CashIncome_or_Purchase":
                if activity_attribute == "income":
                    strategy_type = LivelihoodStrategyType.OTHER_CASH_INCOME
                elif activity_attribute == "expenditure":
                    strategy_type = LivelihoodStrategyType.OTHER_PURCHASE
                else:
                    errors.append(
                        "Invalid strategy_type %s for attribute %s from label '%s' on row %s"
                        % (strategy_type, activity_attribute, label, row)
                    )
                    activity_attribute = None

            # Get the valid fields names so we can determine if the attribute is stored in LivelihoodActivity.extra
            # Livelihood Summary activities only contain kcals, income and expenditure, and aren't stored in
            # the database, so can use the base LivelihoodActivity model.
            model = (
                LivelihoodActivity
                if activity_type == ActivityLabel.LivelihoodActivityType.LIVELIHOOD_SUMMARY
                else class_from_name(f"baseline.models.{strategy_type}")
            )
            activity_field_names = [field.name for field in model._meta.concrete_fields]
            # Also include values that point directly to the primary key of related objects
            activity_field_names += [
                field.get_attname()
                for field in model._meta.concrete_fields
                if field.get_attname() not in activity_field_names
            ]
            # Numeric fields, whose values must be converted to numbers if they are stored as text in the BSS.
            numeric_activity_field_names = {
                field.name
                for field in model._meta.concrete_fields
                if isinstance(field, (DecimalField, FloatField, IntegerField))
            }

        # Raise an error if we find attributes without a strategy_type being set, unless we are processing
        # the Livelihood Summary section, where we set the attribute from the section heading without wanting
        # to save the actual data.
        if not strategy_type and activity_type != ActivityLabel.LivelihoodActivityType.LIVELIHOOD_SUMMARY:
            raise ValueError("Found attributes %s from row %s without a strategy_type set" % (label_attributes, row))

        # Initialize the new livelihood strategy
        livelihood_strategy = {
            "livelihood_zone_baseline": livelihood_zone_baseline_key,
            "strategy_type": strategy_type,
            "season": label_attributes.get("season", None),
            "product_id": label_attributes.get("product_id", None),
            "product_common_name_en": label_attributes.get("product_common_name_en", None),
            "unit_of_measure_id": label_attributes.get("unit_of_measure_id", None),
            "currency_id": livelihood_zone_baseline.currency_id,
            "additional_identifier": label_attributes.get("additional_identifier", None),
            # Save the sheet, row, label and attribute/row map, to aid trouble-shooting
            "bss_sheet": worksheet_name,
            "bss_row": row,
            "activity_label": label,
            # Similarly, save the original values (i.e. aliases) for season, product and unit of measure.
            "season_original": label_attributes.get("season_original", None),
            "product_id_original": label_attributes.get("product_id_original", None),
            "unit_of_measure_original": label_attributes.get("unit_of_measure_id_original", None),
        }
        # Keep track of how the label in each row was recognized, to aid trouble-shooting. Attributes inferred by
        # the rules in this function record the current row in attribute_rows, but the row source describes the label.
        livelihood_strategy["row_sources"] = {row: _get_row_source(label, label_attributes)}
        # Keep track of which row each attribute came from, to aid trouble-shooting
        livelihood_strategy["attribute_rows"] = {
            attribute: row
            for attribute in [
                "strategy_type",
                "season",
                "product_id",
                "unit_of_measure_id",
                "currency_id",
                "additional_identifier",
            ]
            if livelihood_strategy[attribute]
        }

        # Initialize the list of livelihood activities for the new livelihood strategy
        livelihood_activities_for_strategy = [
            {
                "livelihood_zone_baseline": livelihood_zone_baseline_key,
                "strategy_type": livelihood_strategy["strategy_type"],
                "scenario": LivelihoodActivityScenario.BASELINE,
                "wealth_group": wealth_group_df.iloc[i]["natural_key"],
                # Include the column and row to aid trouble-shooting
                "bss_sheet": worksheet_name,
                "bss_column": value_columns[i],
                "bss_row": row,
                "activity_label": label,
            }
            for i in range(len(value_columns))
        ]

        # The label that starts a PaymentInKind Livelihood Strategy may also specify the payment_product, for
        # example the 'Exode: nbr. pers par Mènage' Override for Labor Migration. Some of these strategies don't
        # have a subsequent 'paiement en kg par fois (céréale)' row that specifies the payment_product, so use the
        # value from the start label as the default for the Livelihood Activities. Don't record it in the
        # attribute_rows, so that a subsequent payment_per_time row can still override it without raising an error.
        if label_attributes["payment_product_id"] and "payment_product_id" in activity_field_names:
            for livelihood_activity in livelihood_activities_for_strategy:
                livelihood_activity["payment_product_id"] = label_attributes["payment_product_id"]

    # Iterate over the rows
    for row in df.iloc[num_header_rows:].index:  # Ignore the Wealth Group header rows
        column = None
        try:
            label = df.loc[row, "A"]
            if not label:
                # Ignore blank rows
                continue
            # Get the attributes
            label_attributes = all_label_attributes.loc[row]
            if label_attributes["status"] == ActivityLabel.LabelStatus.IGNORE:
                # Ignore any row explicitly marked as IGNORE, even if it contains values.
                continue
            if (
                not label_attributes[
                    [
                        "strategy_type",
                        "is_start",
                        "product_id",
                        "unit_of_measure_id",
                        "season",
                        "additional_identifier",
                        "attribute",
                    ]
                ]
                .astype(bool)
                .any()
            ):
                # Ignore rows that don't contain any relevant data (or which aren't recognized by get_label_attributes)
                continue

            # When we process the values for the LivelihoodActivity records, we need to know the actual attribute
            # that the values in this row are for. Livelihood Summary rows are grouped by percentage_kcals, income and
            # expenditure, so we can keep the activity_attribute from the previous Livelihood Strategy if it hasn't
            # been set by the label_attributes.
            if (
                activity_type != ActivityLabel.LivelihoodActivityType.LIVELIHOOD_SUMMARY
                or label_attributes["attribute"]
            ):
                activity_attribute = label_attributes["attribute"]

            if label_attributes["is_start"]:

                report_orphan_rows()
                finalize_strategy()
                initialize_strategy()

            else:

                # Ignore the summary rows that follow a '-- see Data2'/'-- see Data3' heading in the
                # Data worksheet (e.g. 'quantity (kg)', 'kcals per kg', 'kcals (%)'). The placeholder
                # strategy is discarded in finalize_strategy() and the real data is ingested from the
                # Data2/Data3 worksheet, so matching these rows to attributes here only produces
                # spurious "Invalid strategy_type" / "values without an identified attribute" errors.
                if livelihood_strategy and _is_see_other_worksheet_label(livelihood_strategy["activity_label"]):
                    continue

                # We are not starting a new Livelihood Strategy, but there may be
                # additional attributes that need to be added to the current one.

                # If we have attributes but haven't started a livelihood_strategy, then record the row so that it
                # can be reported as an error, and ignore it, so that the rest of the BSS can still be loaded.
                if not livelihood_strategy:
                    additional_attributes = [label_attributes["attribute"]] if label_attributes["attribute"] else []
                    for attribute in [
                        "is_start",
                        "product_id",
                        "unit_of_measure_id",
                        "season",
                        "additional_identifier",
                    ]:
                        if label_attributes[attribute] and not pd.isna(label_attributes[attribute]):
                            additional_attributes.append(f"{attribute}={label_attributes[attribute]}")
                    orphan_rows.append((row, label_attributes["activity_label"], ", ".join(additional_attributes)))
                    continue

                # Only update expected keys, and only if we found a value for that attribute that doesn't conflict with
                # an existing value.
                for attribute, value in label_attributes.items():
                    if attribute in livelihood_strategy and attribute not in ["activity_label", "pattern"] and value:
                        if not livelihood_strategy[attribute]:
                            # Attribute not yet set for the `livelihood_strategy`, so it is safe to set it.
                            livelihood_strategy[attribute] = value
                            livelihood_strategy["attribute_rows"][attribute] = row

                        # If this attribute is already set for the `livelihood_strategy`, then the value should be the
                        # same. For example, we may detect the unit of measure multiple times for a single
                        # `livelihood_strategy`:
                        #     Maize rainfed: kg produced
                        #     sold/exchanged (kg)
                        #     other use (kg)
                        # But if we receive different values for the same attribute, it probably indicates a metadata
                        # inconsistency for that attribute (or possibly a failure to recognize the start of the next
                        # Livelihood Strategy
                        elif (
                            attribute not in ["product_id", "product_common_name_en"]
                            and livelihood_strategy[attribute] != value
                            and not attribute.endswith("_original")
                        ) or (
                            # For the product_id we only check using startswith because sometimes the subsequent rows
                            # specify a parent of the main product for the Livelihood Strategy. For example, for a
                            # LivestockSales strategy, the first row may be Sheep - Export Quantity (L02122HB) but a
                            # subsequent row, such as percentage_sold_slaughtered, may be  for just Sheep (L02122).
                            # We also ignore Shoats (L02129AA) because the offtake for shoats (sheep and goats
                            # together) may be specified after the Livelihood Strategies for sheep and goats
                            # separately.
                            # @TODO Note that percentage_sold_slaughtered (i.e. % offtake) should really be a
                            # Wealth Group Characteristic Value rather than a Livelihood Activity attribute. In future,
                            # we could attempt to create a single Wealth Group Characteristic Value when we encounter
                            # this attribute.
                            attribute == "product_id"
                            and not livelihood_strategy["product_id"].startswith(value)
                            and not value == "L02129AA"
                        ):
                            errors.append(
                                "Found different value '%s' from row %s for existing attribute '%s' with value '%s' from row %s"
                                % (
                                    value,
                                    row,
                                    attribute,
                                    livelihood_strategy[attribute],
                                    livelihood_strategy["attribute_rows"][attribute],
                                )
                            )
                    elif attribute in activity_field_names and value:
                        # This is an attribute for the LivelihoodActivity rather than the LivelihoodStrategy,
                        # so add it to the livelihood activities for this strategy.
                        if attribute not in livelihood_strategy["attribute_rows"]:
                            livelihood_strategy["attribute_rows"][attribute] = row
                            for livelihood_activity in livelihood_activities_for_strategy:
                                livelihood_activity[attribute] = value
                        elif livelihood_activities_for_strategy[0][attribute] != value:
                            errors.append(
                                "Found different value '%s' from row %s for existing attribute '%s' with value '%s' from row %s for activity with label '%s'"
                                % (
                                    value,
                                    row,
                                    attribute,
                                    livelihood_activities_for_strategy[0][attribute],
                                    livelihood_strategy["attribute_rows"][attribute],
                                    label,
                                )
                            )
                    elif (
                        attribute.endswith("_original")
                        and attribute.removesuffix("_original") in activity_field_names
                        and value
                    ):
                        # Keep the original value of the attribute to aid trouble-shooting.
                        for livelihood_activity in livelihood_activities_for_strategy:
                            livelihood_activity[attribute] = value

            # Update the LivelihoodActivity records
            if df.loc[row, value_columns].astype(str).str.strip().any():

                # Some labels are ambiguous and map to different attributes depending on the strategy_type.
                if activity_attribute == "quantity_produced_or_purchased":
                    if livelihood_strategy["strategy_type"] == LivelihoodStrategyType.CROP_PRODUCTION:
                        activity_attribute = "quantity_produced"
                    elif livelihood_strategy["strategy_type"] == LivelihoodStrategyType.PAYMENT_IN_KIND:
                        activity_attribute = "quantity_produced"
                    elif livelihood_strategy["strategy_type"] == LivelihoodStrategyType.FOOD_PURCHASE:
                        activity_attribute = "unit_multiple"
                    elif livelihood_strategy["strategy_type"] == LivelihoodStrategyType.RELIEF_GIFT_OTHER:
                        activity_attribute = "unit_multiple"
                    elif livelihood_strategy["strategy_type"] == LivelihoodStrategyType.OTHER_CASH_INCOME:
                        activity_attribute = "payment_per_time"
                    else:
                        errors.append(
                            "Invalid strategy_type %s for attribute %s from label '%s' on row %s"
                            % (strategy_type, activity_attribute, label, row)
                        )
                        activity_attribute = None
                elif activity_attribute == "expenditure_or_activity_notes":
                    # A label that only names a product holds the expenditure for OtherPurchase. For other strategy
                    # types it holds text, such as the unit of purchase or the task, and the income or expenditure
                    # is on a later row, so we must not use those attributes here or the later row is skipped.
                    if livelihood_strategy["strategy_type"] == LivelihoodStrategyType.OTHER_PURCHASE:
                        activity_attribute = "expenditure"
                    elif (~pd.to_numeric(df.loc[row, value_columns], errors="coerce").fillna(0).isin([0, 1])).any():
                        # Find any numbers in the row that are not 0 or 1.
                        # Numbers come from a label that was only partly recognized, e.g. 'Tomate: quantité vendu',
                        # so leave the attribute unset and report the values, rather than hide them in the notes.
                        # Blanks, text and placeholder 0s and 1s, e.g. from summary columns, don't count as numbers.
                        activity_attribute = None
                    else:
                        activity_attribute = "activity_notes"

                # For Payment In Kind and Other Cash Income the attribute for payment_per_time sometimes uses a label
                # that normally matches the price attribute.
                if activity_attribute == "price":
                    if livelihood_strategy["strategy_type"] in (
                        LivelihoodStrategyType.PAYMENT_IN_KIND,
                        LivelihoodStrategyType.OTHER_CASH_INCOME,
                    ):
                        activity_attribute = "payment_per_time"

                # Some BSS incorrectly specify the product in the value columns instead of in the label column
                # Therefore, if we have specified the product__name as the attribute, check that the product
                # can be identified and is the same for all columns and then add it to the Livelihood Strategy.
                elif activity_attribute == "product__name":
                    product_name_df = pd.DataFrame(df.loc[row, value_columns]).rename(columns={row: "product__name"})
                    product_name_df["product__name"] = product_name_df["product__name"].replace(["", 0], pd.NA)
                    if product_name_df["product__name"].dropna().nunique() > 0:
                        try:
                            product_name_df = classifiedproductlookup.do_lookup(
                                product_name_df, "product__name", "product_id"
                            )
                            if product_name_df["product_id"].nunique() > 1:
                                # Only log a warning, so that the code that checks for a valid product when
                                # the livelihood strategy is finalized can raise an error if necessary, depending
                                # on whether there are any summary livelihood activities.
                                context.log.warning(
                                    "Found multiple products %s on row %s for label '%s'"
                                    % (
                                        ", ".join(product_name_df["product__name"].dropna().astype(str).unique()),
                                        row,
                                        label,
                                    )
                                )
                            elif product_name_df["product_id"].nunique() == 1:
                                if not livelihood_strategy["product_id"]:
                                    livelihood_strategy["product_id"] = product_name_df["product_id"].dropna().iloc[0]
                                    livelihood_strategy["product_common_name_en"] = (
                                        classifiedproductlookup.get_attribute(
                                            product_name_df, "product_id", "common_name_en", "product_common_name_en"
                                        )["product_common_name_en"]
                                        .dropna()
                                        .iloc[0]
                                    )
                                elif (
                                    livelihood_strategy["product_id"]
                                    and livelihood_strategy["product_id"]
                                    != product_name_df["product_id"].dropna().iloc[0]
                                ):
                                    # Include the header rows so that we can see which Wealth Groups are affected
                                    rows = df.index[:num_header_rows].tolist() + [row]
                                    errors.append(
                                        "Found different products %s and %s in label and other columns on row %s for label '%s':\n%s"
                                        % (
                                            livelihood_strategy["product_id"],
                                            product_name_df["product_id"].iloc[0],
                                            row,
                                            label,
                                            get_sample_data(df, rows).to_markdown(),
                                        )
                                    )

                        except ValueError:
                            if not livelihood_strategy["product_id"]:
                                # Include the header rows so that we can see which Wealth Groups are affected
                                rows = df.index[:num_header_rows].tolist() + [row]
                                errors.append(
                                    "Failed to identify product from %s on row %s for label '%s':\n%s"
                                    % (
                                        ", ".join(product_name_df["product__name"].dropna().astype(str).unique()),
                                        row,
                                        label,
                                        get_sample_data(df, rows).to_markdown(),
                                    )
                                )

                # Some BSS incorrectly specify the product in the label in column A, but not the attribute.
                # Therefore, we infer the missing attribute if possible.
                if not activity_attribute or (
                    activity_attribute == "product__name"
                    and (livelihood_strategy["product_id"] or livelihood_strategy["product_id_original"])
                ):
                    # Check the following row, and attempt to infer the attribute for this row
                    next_label_attributes = all_label_attributes.loc[row + 1].fillna("")
                    if next_label_attributes["attribute"] == "name_of_local_measure":
                        activity_attribute = "number_of_local_measures"
                    elif (
                        livelihood_strategy["strategy_type"] == LivelihoodStrategyType.OTHER_PURCHASE
                        and label_attributes["is_start"]
                        and next_label_attributes["is_start"]
                    ):
                        activity_attribute = "expenditure"
                    elif (
                        livelihood_strategy["strategy_type"] == LivelihoodStrategyType.CROP_PRODUCTION
                        and next_label_attributes["attribute"] == "price"
                    ):
                        activity_attribute = "quantity_sold"

                # Make sure we have an attribute!
                if not activity_attribute:
                    # We can ignore the values if they are all 0 or all 1, as they are typically just
                    # copy/paste errors from the previous row, or a note that data exists for the
                    # Livelihood Activity without containing any actual data.
                    values = df.loc[row, value_columns].replace("", pd.NA).dropna().astype(str).str.strip().unique()
                    if values.size > 1 or values[0] not in ["0", "1"]:
                        # Include the header rows so that we can see which Wealth Groups are affected
                        rows = df.index[:num_header_rows].tolist() + [row]
                        errors.append(
                            "Found values %s without an identified attribute on row %s for label '%s':\n%s"
                            % (
                                ", ".join(values),
                                row,
                                label,
                                get_sample_data(df, rows).to_markdown(),
                            )
                        )

                # If the activity label that marks the start of a Livelihood Strategy is not
                # recognized by the get_label_attributes lookup, then repeated labels like
                # `kcals (%)` will appear to be duplicate attributes for the previous
                # LivelihoodStrategy. Therefore, if we have `allow_unrecognized_labels` we
                # need to ignore the duplicates, and if we don't we should raise an error.
                elif activity_attribute in livelihood_strategy["attribute_rows"]:
                    if allow_unrecognized_labels:
                        # Skip to the next row
                        continue
                    else:
                        errors.append(
                            "Found duplicate attribute '%s' for label '%s' in row %s that was already found in row %s for this LivelihoodStrategy"
                            % (
                                activity_attribute,
                                label,
                                row,
                                livelihood_strategy["attribute_rows"][activity_attribute],
                            )
                        )

                # Add the attribute to the LivelihoodStrategy.attribute_rows, assuming we have a strategy_type.
                # Some rows may have set attributes without setting a strategy_type, for example in the
                # Livelihood Summary section.
                elif strategy_type:
                    livelihood_strategy["attribute_rows"][activity_attribute] = row
                    livelihood_strategy["row_sources"][row] = _get_row_source(label, label_attributes)
                    # Assertion to prevent linting from complaining about possible None values
                    assert activity_field_names is not None, (
                        "Found activity_attribute %s from row %s, but there is no Livelihood Strategy and therefore no activity_field_names defined."
                        % (activity_attribute, row)
                    )
                    for i, value in enumerate(df.loc[row, value_columns]):
                        # Some attributes are stored in LivelihoodActivity.extra rather than individual fields.
                        if activity_attribute not in activity_field_names:
                            if "extra" not in livelihood_activities_for_strategy[i]:
                                livelihood_activities_for_strategy[i]["extra"] = {}
                            livelihood_activities_for_strategy[i]["extra"][activity_attribute] = value
                        else:
                            if activity_attribute in numeric_activity_field_names:
                                value = convert_numeric_text(value)
                            livelihood_activities_for_strategy[i][activity_attribute] = value

        except Exception as e:
            if column:
                raise RuntimeError(
                    "Unhandled error in BSS %s processing cell '%s'!%s%s for label '%s'"
                    % (partition_key, worksheet_name, column, row, label)
                ) from e
            else:
                raise RuntimeError(
                    "Unhandled error in BSS %s processing row '%s'!%s with label '%s'"
                    % (partition_key, worksheet_name, row, label)
                ) from e

    # Report any orphaned rows that weren't followed by a new strategy, and finalize the last strategy
    report_orphan_rows()
    finalize_strategy()

    # Baseline Wealth Groups that don't undertake a Livelihood Strategy in the BSS have 0 values rather than null
    if activity_type != ActivityLabel.LivelihoodActivityType.LIVELIHOOD_SUMMARY:
        fill_zero_values_for_baseline_wealth_groups(livelihood_activities)

    # Augment the OtherCashIncome, WildFoodGathering, Fishing and Hunting strategies
    # from the Data2 and Data3 worksheets with additional attributes to capture what
    # section they are in and how the section subtotals are linked to the rows in the
    # Data worksheet. This information is required to allow us to map the '- see Data2'
    # and '- see Data3' rows in the Data worksheet to the actual LivelihoodStrategy
    # instances they represent, which is required to, for example, find the
    # LivelihoodStrategy linked to a KeyParameter instance.
    livelihood_strategies = _add_section_metadata(
        df,
        livelihood_strategies,
        activity_type,
        num_header_rows,
    )

    result = {
        "LivelihoodStrategy": livelihood_strategies,
        "LivelihoodActivity": livelihood_activities,
    }
    metadata = {
        "num_livelihood_strategies": len(livelihood_strategies),
        "num_livelihood_activities": len(livelihood_activities),
        "num_unrecognized_labels": len(unrecognized_labels),
    }
    if not unrecognized_labels.empty:
        metadata["unrecognized_labels"] = MetadataValue.md(unrecognized_labels.to_markdown(index=False))
    if livelihood_strategies and activity_type != ActivityLabel.LivelihoodActivityType.LIVELIHOOD_SUMMARY:
        seasons_df = pd.DataFrame(
            [
                (
                    livelihood_strategy["strategy_type"],
                    livelihood_strategy["season_original"],
                    livelihood_strategy["season"][0] if livelihood_strategy["season"] else None,
                )
                for livelihood_strategy in livelihood_strategies
                if livelihood_strategy.get("season") or livelihood_strategy.get("season_original")
            ],
            columns=("strategy_type", "season_original", "season"),
        ).drop_duplicates()
        if seasons_df["season"].isna().any():
            metadata["unrecognized_seasons"] = MetadataValue.md(
                seasons_df[seasons_df["season"].isna()].to_markdown(index=False)
            )

        if seasons_df["season"].notna().any():
            metadata["recognized_seasons"] = MetadataValue.md(
                seasons_df[seasons_df["season"].notna()].to_markdown(index=False)
            )
    metadata["pct_rows_recognized"] = round(
        (
            1
            - len(
                df.iloc[num_header_rows:][
                    prepare_lookup(df.iloc[num_header_rows:]["A"]).isin(unrecognized_labels["label"])
                ]
            )
            / len(df.iloc[num_header_rows:])
        )
        * 100,
        1,
    )
    metadata["pct_used_rows_recognized"] = round(
        (
            1
            - len(
                df.iloc[num_header_rows:][
                    prepare_lookup(df.iloc[num_header_rows:]["A"]).isin(
                        unrecognized_labels[unrecognized_labels["datapoints"] > 0]["label"]
                    )
                ]
            )
            / len(df.iloc[num_header_rows:])
        )
        * 100,
        1,
    )
    metadata["pct_used_summary_rows_recognized"] = round(
        (
            1
            - len(
                df.iloc[num_header_rows:][
                    prepare_lookup(df.iloc[num_header_rows:]["A"]).isin(
                        unrecognized_labels[unrecognized_labels["summary_datapoints"] > 0]["label"]
                    )
                ]
            )
            / len(df.iloc[num_header_rows:])
        )
        * 100,
        1,
    )
    metadata["preview"] = _get_preview(result)

    if errors:
        if config.strict:
            raise RuntimeError(
                "Missing or inconsistent metadata in BSS %s worksheet '%s':\n%s"
                % (partition_key, worksheet_name, "\n".join(errors))
            )
        else:
            context.log.error(
                "Missing or inconsistent metadata in BSS %s worksheet '%s':\n%s"
                % (partition_key, worksheet_name, "\n".join(errors))
            )
            metadata["errors"] = get_errors_metadata(errors)

    return Output(
        result,
        metadata=metadata,
    )


def get_annotated_instances_from_dataframe(
    context: AssetExecutionContext,
    config: BSSMetadataConfig,
    livelihood_activity_dataframe: pd.DataFrame,
    livelihood_summary_dataframe: pd.DataFrame,
    activity_type: str,
    num_header_rows: int,
) -> Output[dict]:
    """
    Get the LivelhoodStrategy and LivelihoodActivity instances from the BSS, annotated with completeness information.

    Completeness of the recognized detail livelihood activities is calculated as a percentage of the total income,
    expenditure and kcals_consumed reported in the livelihood summary section at the top of the Data worksheet.
    """
    # Find the metadata for this BSS
    partition_key = context.asset_partition_key_for_output()
    livelihood_zone_baseline = LivelihoodZoneBaseline.objects.get_by_natural_key(*partition_key.split("~")[1:])

    # Get the detail LivelihoodStrategy and LivelihoodActivity instances
    output = get_instances_from_dataframe(
        context,
        config,
        livelihood_activity_dataframe,
        livelihood_zone_baseline,
        activity_type,
        num_header_rows,
        partition_key,
    )

    if output.value["LivelihoodActivity"]:
        # Get the summary instances
        reported_summary_output = get_instances_from_dataframe(
            context,
            config,
            livelihood_summary_dataframe,
            livelihood_zone_baseline,
            ActivityLabel.LivelihoodActivityType.LIVELIHOOD_SUMMARY,
            # The summary section is on the Data worksheet, so has the same number of header rows
            # regardless of the activity_type. The Summary dataframe doesn't include the average_household_size
            # so there are only 3 header rows (wealth_group_category, district and village) rather than 4.
            3,
            partition_key,
        )
        if not reported_summary_output.value["LivelihoodActivity"]:
            raise RuntimeError(
                "Cannot identify Summary Livelihood Activities in BSS %s worksheet '%s'"
                % (partition_key, WORKSHEET_MAP[activity_type])
            )

        # Annotate the output metadata with completeness information
        # Get the summary dataframe, filtered to the BaselineLivelihoodActivities and grouped by strategy_type
        summary_df = pd.DataFrame(reported_summary_output.value["LivelihoodActivity"])
        summary_df = summary_df[
            (summary_df["scenario"] == LivelihoodActivityScenario.BASELINE)  # Baseline activities only
            & summary_df["wealth_group"].apply(lambda x: x[3] == "")  # Baseline-level activities, not community ones.
        ]
        for col in ["income", "expenditure", "percentage_kcals", "kcals_consumed"]:
            if col not in summary_df.columns:
                summary_df[col] = 0
            else:
                summary_df[col] = pd.to_numeric(summary_df[col], errors="coerce").fillna(0)
        summary_df["wealth_group_category"] = summary_df["wealth_group"].apply(lambda x: x[2])

        # A Baseline Wealth Group without any reconciled data in the Livelihood Summary is a column that was never
        # completed in the BSS, e.g. the VP column in SO03, so it is N/A rather than 0 for every Livelihood Strategy.
        # Therefore, remove its Livelihood Activities that don't have any values, i.e. the ones that only contain the
        # 0 values from fill_zero_values_for_baseline_wealth_groups().
        reconciled_wealth_group_categories = set(
            summary_df.loc[summary_df[list(ZERO_FILL_FIELDS)].ne(0).any(axis="columns"), "wealth_group_category"]
        )
        output.value["LivelihoodActivity"] = [
            livelihood_activity
            for livelihood_activity in output.value["LivelihoodActivity"]
            if livelihood_activity["wealth_group"][3] != ""  # Community Wealth Groups are unchanged
            or livelihood_activity["wealth_group"][2] in reconciled_wealth_group_categories
            or any(livelihood_activity.get(field) for field in ("quantity_produced",) + ZERO_FILL_FIELDS)
        ]
        output.metadata["num_livelihood_activities"] = len(output.value["LivelihoodActivity"])
        output.metadata["preview"] = _get_preview(output.value)

        summary_df = (
            summary_df[
                [
                    "strategy_type",
                    "wealth_group_category",
                    "income",
                    "expenditure",
                    "percentage_kcals",
                    "kcals_consumed",
                ]
            ]
            .groupby(["strategy_type", "wealth_group_category"])
            .sum()
        )

        # Add the recognized Livelihood Activities, also filtered to the BaselineLivelihoodActivities and grouped by strategy_type
        recognized_activities_df = pd.DataFrame(output.value["LivelihoodActivity"])
        recognized_activities_df = recognized_activities_df[
            (recognized_activities_df["scenario"] == LivelihoodActivityScenario.BASELINE)
            & recognized_activities_df["wealth_group"].apply(
                lambda x: x[3] == ""
            )  # Baseline-level activities, not community ones.
        ]
        for column in ["income", "expenditure", "percentage_kcals", "kcals_consumed"]:
            if column in recognized_activities_df:
                recognized_activities_df[column] = pd.to_numeric(
                    recognized_activities_df[column], errors="coerce"
                ).fillna(0)
            else:
                recognized_activities_df[column] = 0
        recognized_activities_df["wealth_group_category"] = recognized_activities_df["wealth_group"].apply(
            lambda x: x[2]
        )
        recognized_activities_df = (
            recognized_activities_df[
                [
                    "strategy_type",
                    "wealth_group_category",
                    "income",
                    "expenditure",
                    "percentage_kcals",
                    "kcals_consumed",
                ]
            ]
            .groupby(["strategy_type", "wealth_group_category"])
            .sum()
        )

        summary_df = summary_df.join(
            recognized_activities_df,
            on=["strategy_type", "wealth_group_category"],
            lsuffix="_summary",
            rsuffix="_recognized",
        ).fillna(0)

        # Sort the rows so that Strategy Types and Wealth Group Categories appear in the same order as in the BSS
        summary_df = summary_df.reset_index(drop=False)
        ordered_strategy_types = ["LivestockProduction"] + [x for x in LivelihoodStrategyType] + ["Total"]
        summary_df["strategy_type"] = pd.Categorical(
            summary_df["strategy_type"],
            categories=ordered_strategy_types,
            ordered=True,
        )
        ordered_wealth_group_categories = list(
            WealthGroupCategory.objects.all().order_by("ordering").values_list("code", flat=True)
        ) + ["All"]
        summary_df["wealth_group_category"] = pd.Categorical(
            summary_df["wealth_group_category"],
            categories=ordered_wealth_group_categories,
            ordered=True,
        )
        summary_df = summary_df.sort_values(by=["strategy_type", "wealth_group_category"])

        completeness_dfs = {}
        for column in ["income", "expenditure", "percentage_kcals", "kcals_consumed"]:
            completeness_dfs[column] = _get_completeness_dataframe(summary_df, column)

        # Add the completeness summary to the output metadata
        def get_overall_recognized_percentage(metric: str) -> int:
            completeness_df = completeness_dfs[metric]
            if completeness_df.empty:
                return 0

            recognized_total = completeness_df.loc["Total", "recognized"].sum()
            summary_total = completeness_df.loc["Total", "summary"].sum()
            return round(recognized_total / summary_total * 100) if summary_total > 0 else 0

        output.metadata["pct_income_recognized"] = get_overall_recognized_percentage("income")
        output.metadata["pct_expenditure_recognized"] = get_overall_recognized_percentage("expenditure")
        output.metadata["pct_kcals_consumed_recognized"] = get_overall_recognized_percentage("kcals_consumed")
        completeness_summary = "### Completeness of recognized Livelihood Activities compared to the summary for Baseline-level activities\n"
        for column in ["income", "expenditure", "percentage_kcals", "kcals_consumed"]:
            completeness_summary += f"<details>\n\n<summary>{column.replace('_', ' ').title()}</summary>\n\n"
            completeness_summary += f"#### {column.replace('_', ' ').title()}\n\n"
            completeness_summary += (
                completeness_dfs[column]
                .replace(pd.NA, None)
                .reset_index()
                .to_markdown(index=False, floatfmt=",.1f", intfmt=",")
            )
            completeness_summary += "\n\n</details>\n\n"
        output.metadata["completeness_summary"] = MetadataValue.md(completeness_summary)

        # Move the preview and errors metadata item to the end of the dict
        if "errors" in output.metadata:
            output.metadata["errors"] = output.metadata.pop("errors")
        output.metadata["preview"] = output.metadata.pop("preview")

    return output


@asset(partitions_def=bss_instances_partitions_def, io_manager_key="json_io_manager")
def livelihood_activity_instances(
    context: AssetExecutionContext,
    config: BSSMetadataConfig,
    livelihood_activity_dataframe: pd.DataFrame,
    livelihood_summary_dataframe: pd.DataFrame,
) -> Output[dict]:
    """
    LivelhoodStrategy and LivelihoodActivity instances extracted from the BSS.
    """
    return get_annotated_instances_from_dataframe(
        context,
        config,
        livelihood_activity_dataframe,
        livelihood_summary_dataframe,
        ActivityLabel.LivelihoodActivityType.LIVELIHOOD_ACTIVITY,
        len(HEADER_ROWS),
    )


@asset(partitions_def=bss_instances_partitions_def, io_manager_key="json_io_manager")
def livelihood_activity_valid_instances(
    context: AssetExecutionContext,
    config: BSSMetadataConfig,
    livelihood_activity_instances: dict,
    wealth_characteristic_instances: dict,
) -> Output[dict]:
    """
    Valid LivelhoodStrategy and LivelihoodActivity instances from a BSS, ready to be loaded via a Django fixture.
    """
    partition_key = context.asset_partition_key_for_output()
    # Livelihood Activities depend on the Wealth Groups, so copy them from the wealth_characteristic_instances, making
    # sure that the WealthGroup is the first entry in the dict, so that the lookup keys have been created before
    # validate_instances processes the child model and needs them.
    if any(instances for instances in livelihood_activity_instances.values()):
        livelihood_activity_instances = {
            **{"WealthGroup": wealth_characteristic_instances["WealthGroup"]},
            **livelihood_activity_instances,
        }
    output = validate_instances(context, config, livelihood_activity_instances, partition_key)
    output.metadata["preview"] = _get_preview(output.value)
    return output


@asset(partitions_def=bss_instances_partitions_def, io_manager_key="json_io_manager")
def livelihood_activity_fixture(
    context: AssetExecutionContext,
    config: BSSMetadataConfig,
    livelihood_activity_valid_instances: dict,
) -> Output[list[dict]]:
    """
    Django fixture for the Livelihood Activities from a BSS.
    """
    return get_fixture_from_instances(livelihood_activity_valid_instances)


@asset(partitions_def=bss_instances_partitions_def, pool="django_loaddata")
def imported_livelihood_activities(
    context: AssetExecutionContext,
    livelihood_activity_fixture,
) -> Output[None]:
    """
    Imported Django fixtures for a BSS, added to the Django database.
    """
    return import_fixture(livelihood_activity_fixture)
