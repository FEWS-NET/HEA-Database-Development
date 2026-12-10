"""
Dagster assets related to Wealth Group Characteristics, read from the 'WB' worksheet in a BSS.

An example of relevant rows from the worksheet:
    |     | A                                              | B                   | C                                          | D                                          | E                                          | F                                          | G                |
    |----:|:-----------------------------------------------|:--------------------|:-------------------------------------------|:-------------------------------------------|:-------------------------------------------|:-------------------------------------------|:-----------------|
    |   1 | MALAWI HEA BASELINES 2015                      | Southern Lakeshore  | Southern Lakeshore                         |                                            |                                            |                                            |                  |
    |   2 |                                                |                     | Community interviews                       |                                            |                                            |                                            |                  |
    |   3 | WEALTH GROUP                                   |                     |                                            |                                            |                                            |                                            |                  |
    |   4 | District                                       | Salima and Mangochi | Salima                                     | Salima                                     | Salima                                     | Salima                                     | Dedza            |
    |   5 | Village                                        |                     | Mtika                                      | Pemba                                      | Ndembo                                     | Makanjira                                  | Kasakala         |
    |   6 | Interview number:                              |                     | 1                                          | 2                                          | 3                                          | 4                                          | 5                |
    |   7 | Interviewers                                   |                     | Kandiwo, Ethel, Fyawupi, Daniel, Chipiliro | Kandiwo, Ethel, Fyawupi, Daniel, Chipiliro | Kandiwo, Ethel, Fyawupi, Chipiliro, Daniel | Kandiwo, Ethel, Fyawupi, Chipiliro, Daniel | Chipiliro, Imran |
    |   8 | Wealth characteristics                         |                     |                                            |                                            |                                            |                                            |                  |
    |   9 | Wealth breakdown (% of households)             | VP                  | 36                                         | 35                                         | 52                                         | 43                                         | 41               |
    |  10 |                                                | P                   | 27                                         | 29                                         | 16                                         | 29                                         | 34               |
    |  11 |                                                | M                   | 29                                         | 23                                         | 23                                         | 20                                         | 18               |
    |  12 |                                                | B/O                 | 8                                          | 13                                         | 9                                          | 8                                          | 7                |
    |  13 |                                                |                     | 100                                        | 100                                        | 100                                        | 100                                        | 100              |
    |  14 | HH size                                        | VP                  | 8                                          | 8                                          | 7                                          | 8                                          | 7                |
    |  15 |                                                | P                   | 9                                          | 8                                          | 7                                          | 7                                          | 7                |
    |  16 |                                                | M                   | 10                                         | 5                                          | 7                                          | 6                                          | 7                |
    |  17 |                                                | B/O                 | 15                                         | 10                                         | 7                                          | 6                                          | 7                |
    |  18 | Land area owned (acres)                        | VP                  | 1.4                                        | 0.75                                       | 0.5                                        | 2                                          | 1                |
    |  19 |                                                | P                   | 1.4                                        | 0.75                                       | 1                                          | 2                                          | 1                |
    |  20 |                                                | M                   | 1.4                                        | 0.75                                       | 1.5                                        | 2                                          | 1                |
    |  21 |                                                | B/O                 | 1.4                                        | 0.75                                       | 2                                          | 2                                          | 2                |
    |  66 | Cattle: Oxen number owned                      | VP                  | 0                                          | 0                                          | 0                                          | 0                                          | 0                |
    |  67 |                                                | P                   | 0                                          | 0                                          | 0                                          | 0                                          | 0                |
    |  68 |                                                | M                   | 0                                          | 0                                          | 0                                          | 0                                          | 0                |
    |  69 |                                                | B/O                 | 0                                          | 0                                          | 0                                          | 0                                          | 0                |
    |  70 | Cattle: total owned at start of year           | VP                  | 0                                          | 0                                          | 0                                          | 0                                          | 0                |
    |  71 | adult females                                  | VP                  | 0                                          | 0                                          | 0                                          | 0                                          | 0                |
    |  72 | no.born during year                            | VP                  |                                            |                                            |                                            |                                            |                  |
    |  73 | no. sold                                       | VP                  |                                            |                                            |                                            |                                            |                  |
    |  74 | no. slaughtered                                | VP                  |                                            |                                            |                                            |                                            |                  |
    |  75 | no. died                                       | VP                  |                                            |                                            |                                            |                                            |                  |
    |  76 | no. bought                                     | VP                  |                                            |                                            |                                            |                                            |                  |
    |  77 | no. at end of reference year                   | VP                  |                                            |                                            |                                            |                                            |                  |
    |  78 | Cattle: total owned at start of year           | P                   | 0                                          | 0                                          | 0                                          | 0                                          | 0                |
    |  79 | adult females                                  | P                   | 0                                          | 0                                          | 0                                          | 0                                          | 0                |
    |  80 | no.born during year                            | P                   |                                            |                                            |                                            |                                            |                  |
    |  81 | no. sold                                       | P                   |                                            |                                            |                                            |                                            |                  |
    |  82 | no. slaughtered                                | P                   |                                            |                                            |                                            |                                            |                  |
    |  83 | no. died                                       | P                   |                                            |                                            |                                            |                                            |                  |
    |  84 | no. bought                                     | P                   |                                            |                                            |                                            |                                            |                  |
    |  85 | no. at end of reference year                   | P                   |                                            |                                            |                                            |                                            |                  |
    |  86 | Cattle: total owned at start of year           | M                   | 0                                          | 0                                          | 3                                          | 5                                          | 0                |
    |  87 | adult females                                  | M                   | 0                                          | 0                                          | 2                                          | 3                                          | 0                |
    |  88 | no.born during year                            | M                   |                                            |                                            |                                            |                                            |                  |
    |  89 | no. sold                                       | M                   |                                            |                                            |                                            |                                            |                  |
    |  90 | no. slaughtered                                | M                   |                                            |                                            |                                            |                                            |                  |
    |  91 | no. died                                       | M                   |                                            |                                            |                                            |                                            |                  |
    |  92 | no. bought                                     | M                   |                                            |                                            |                                            |                                            |                  |
    |  93 | no. at end of reference year                   | M                   |                                            |                                            |                                            |                                            |                  |
    |  94 | Cattle: total owned at start of year           | B/O                 | 15                                         | 9                                          | 30                                         | 18                                         | 3                |
    |  95 | adult females                                  | B/O                 | 13                                         | 6                                          | 24                                         | 14                                         | 2                |
    |  96 | no.born during year                            | B/O                 |                                            |                                            |                                            |                                            |                  |
    |  97 | no. sold                                       | B/O                 |                                            |                                            |                                            |                                            |                  |
    |  98 | no. slaughtered                                | B/O                 |                                            |                                            |                                            |                                            |                  |
    |  99 | no. died                                       | B/O                 |                                            |                                            |                                            |                                            |                  |
    | 100 | no. bought                                     | B/O                 |                                            |                                            |                                            |                                            |                  |
    | 101 | no. at end of reference year                   | B/O                 |                                            |                                            |                                            |                                            |                  |
    | 170 | Chicken number owned                           | VP                  | 6                                          | 8                                          | 1                                          | 3                                          | 3                |
    | 171 |                                                | P                   | 9                                          | 10                                         | 4                                          | 10                                         | 4                |
    | 172 |                                                | M                   | 13                                         | 10                                         | 10                                         | 30                                         | 6                |
    | 173 |                                                | B/O                 | 25                                         | 25                                         | 25                                         | 40                                         | 7                |
    | 186 | Main food crops                                | VP                  | 2                                          | 2                                          | 2                                          | 2                                          | 2                |
    | 187 |                                                | P                   | 2                                          | 2                                          | 2                                          | 2                                          | 2                |
    | 188 |                                                | M                   | 3                                          | 3                                          | 3                                          | 3                                          | 3                |
    | 189 |                                                | B/O                 | 3                                          | 3                                          | 3                                          | 3                                          | 3                |
    | 190 | Main cash crops                                | VP                  | 1                                          | 3                                          | 2                                          | 1                                          | 1                |
    | 191 |                                                | P                   | 2                                          | 3                                          | 2                                          | 1                                          | 1                |
    | 192 |                                                | M                   | 2                                          | 3                                          | 2                                          | 2                                          | 2                |
    | 193 |                                                | B/O                 | 2                                          | 3                                          | 2                                          | 2                                          | 2                |
    | 194 | Main source of cash income 1st                 | VP                  | Casual labour                              | Casual labour                              | Agric Labour                               | Agricultural Labour                        | Agric ganyu      |
    | 195 |                                                | P                   | agricultural labour                        | Casual labour                              | Handcrafts                                 | Agricultural Labour                        | Kabanza,         |
    | 196 |                                                | M                   | agricultural labour                        | small businesses                           | Crop sales                                 | Crop sales                                 | Kabaza business, |
    | 197 |                                                | B/O                 | Businesses                                 | crop sales                                 | Crop sales                                 | Fish sales                                 | Small business,  |
"""  # NOQA: E501

import datetime
import json
import os
import re
from collections import defaultdict

import django
import pandas as pd
from dagster import AssetExecutionContext, MetadataValue, Output, asset

from ..configs import BSSMetadataConfig
from ..partitions import bss_instances_partitions_def
from ..utils import prepare_lookup, verbose_pivot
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
    LivelihoodZoneBaseline,
    WealthGroupCharacteristicValue,
)
from metadata.lookups import (  # NOQA: E402
    WealthCharacteristicLookup,
    WealthGroupCategoryLookup,
)
from metadata.models import (  # NOQA: E402
    WealthCharacteristic,
    WealthCharacteristicLabel,
)

# Indexes of header rows in the Data3 dataframe (wealth_group_category, district, village)
HEADER_ROWS = [3, 4, 5]

# Numeric Wealth Characteristics where a missing value is unknown rather than 0, because they describe the Wealth
# Group itself rather than something that households have or do, or because 0 isn't a meaningful value.
WEALTH_GROUP_ATTRIBUTE_CHARACTERISTICS = (
    "percentage of households",
    "household size",
    "percentage of female-headed households",
    "percentage of male-headed households",
    "number of wives per husband",
    "typical age at marriage - boys",
    "typical age at marriage - girls",
    "season ranking",
)

# Section headings that are sometimes repeated in Column A of the WB worksheet and don't describe the row.
WB_HEADING_LABELS = [
    "Wealth characteristics",
    "Caractéristiques socio-économiques",
    "Caractéristiques de richesse",
]

# Explanatory notes that authors sometimes leave in Column A of the WB worksheet, referring to other labels or forms
# rather than to the contents of the row - see HEA-994.
# These should be treated as if the cell were blank.
WB_NOISE_LABEL_PATTERNS = [re.escape(label) for label in WB_HEADING_LABELS] + [
    # Any reference to a line on the TSS, e.g. "TSS ligne 27", "TSS ligne 3=""", "TSS line 4" or "TSS row 27" (NG04)
    r".*tss\s*(?:ligne|line|row).*",
    r"f\d\s*(?:pas|non)\s*f\d.*",  # References to another form, e.g. "F3 pas F4 (pas TSS)"
    r"f\d\s*seulement\s*\(?\s*pas\s*(?:sur|dans)?\s*tss\s*\)?",  # e.g. "F3 seulement (pas sur TSS)" (CD01, CD34, CD05)
    r"cl\s*only\s*\(?\s*not\s*in\s*tss\s*\)?",  # English equivalent, e.g. "CL only (not in TSS)" (Nigeria NG04)
]


@asset(partitions_def=bss_instances_partitions_def)
def wealth_characteristic_dataframe(config: BSSMetadataConfig, corrected_files) -> Output[pd.DataFrame]:
    """
    DataFrame of Wealth Group Characteristic Values from a BSS
    """
    return get_bss_dataframe(
        config,
        corrected_files,
        "WB",
        start_strings=WB_HEADING_LABELS,
        end_strings=["Informations sur les équidés"],
        header_rows=HEADER_ROWS,
        # The final three relevant columns are Summary/From/To in Row 4. Range/Interval will be in the cell above
        # From (i.e. in Row 3) so force two additional summary columns.
        num_summary_cols=2,
        ignore_label_patterns=WB_NOISE_LABEL_PATTERNS,
    )


@asset(partitions_def=bss_instances_partitions_def)
def wealth_characteristic_label_dataframe(
    context: AssetExecutionContext,
    config: BSSMetadataConfig,
    wealth_characteristic_dataframe,
) -> Output[pd.DataFrame]:
    """
    Dataframe of Wealth Group Characteristic Label References
    """
    return get_bss_label_dataframe(
        context, config, wealth_characteristic_dataframe, "wealth_characteristic_dataframe", len(HEADER_ROWS)
    )


@asset(io_manager_key="dataframe_csv_io_manager")
def all_wealth_characteristic_labels_dataframe(
    config: BSSMetadataConfig, wealth_characteristic_label_dataframe: dict[str, pd.DataFrame]
) -> Output[pd.DataFrame]:
    """
    Combined dataframe of the Wealth Group Characteristic labels in use across all BSSs.
    """
    return get_all_bss_labels_dataframe(config, wealth_characteristic_label_dataframe)


@asset(io_manager_key="dataframe_csv_io_manager")
def summary_wealth_characteristic_labels_dataframe(
    config: BSSMetadataConfig, all_wealth_characteristic_labels_dataframe: pd.DataFrame
) -> Output[pd.DataFrame]:
    """
    Summary of the Wealth Group Characteristic labels in use across all BSSs.
    """
    return get_summary_bss_label_dataframe(config, all_wealth_characteristic_labels_dataframe, "WealthCharacteristic")


def whole_number_percentage_in_columns(df: pd.DataFrame, row, columns, partition_key: str) -> bool:
    """
    A value is only ambiguous in isolation if it equals exactly 1 - it could be a
    fraction meaning 100%, or a whole number meaning 1%. Every other value is unambiguous on its
    own: anything > 1 can only be a whole-number percentage (a fraction can't exceed 1.0 = 100%),
    and anything < 1 (e.g. 0.02, 0.97) can only already be a fraction - nobody enters "0.02"
    intending the implausibly tiny "0.02%". So this only needs to detect whether the group has an
    unambiguous (i.e. not exactly 1) whole-number sibling, to resolve any ambiguous "1"s in it.
    """
    for value_column in columns:
        raw_value = df.loc[row, value_column]
        if not str(raw_value).strip():
            continue
        try:
            if float(raw_value) > 1:
                return True
        except (TypeError, ValueError) as e:
            raise ValueError(
                "Error in %s converting percentage value '%s' to float from 'WB'!%s%s"
                % (partition_key, raw_value, value_column, row)
            ) from e
    return False


def resolve_percentage(raw_value, group_is_whole_number_percentage: bool):
    """
    Only convert an ambiguous "1" using the group's scale, every other non-blank value converts
    (or doesn't) based on its own magnitude, regardless of its group.
    """
    if not str(raw_value).strip():
        return raw_value
    raw_value = float(raw_value)
    if raw_value == 1:
        return raw_value / 100 if group_is_whole_number_percentage else raw_value
    return raw_value / 100 if raw_value > 1 else raw_value


def get_wealth_characteristic_label_map() -> dict[str, dict]:
    """
    Return recognized WB labels, including labels that are intentionally ignored.
    """
    return {
        instance.pop("wealth_characteristic_label").lower(): instance
        for instance in WealthCharacteristicLabel.objects.filter(
            status__in=[
                WealthCharacteristicLabel.LabelStatus.COMPLETE,
                WealthCharacteristicLabel.LabelStatus.IGNORE,
            ]
        ).values(
            "wealth_characteristic_label",
            "status",
            "wealth_characteristic_id",
            "product_id",
            "unit_of_measure_id",
            "wealth_characteristic__has_product",
            "wealth_characteristic__variable_type",
        )
    }


def is_ignored_wealth_characteristic_label(attributes: dict) -> bool:
    """
    Return True when a recognized WB label is configured only to suppress matching rows.
    """
    return attributes.get("status") == WealthCharacteristicLabel.LabelStatus.IGNORE


def get_wealth_characteristic_attributes(
    label: str,
    label_map: dict[str, dict],
    wealthcharacteristiclookup: WealthCharacteristicLookup,
) -> dict:
    """
    Return attributes from a configured label or a direct WealthCharacteristic match.

    Configured labels take precedence because they may override a direct match with
    product or unit metadata, or explicitly mark the row to be ignored.
    """
    attributes = label_map.get(label)
    if attributes is not None:
        return attributes.copy()

    wealth_characteristic = wealthcharacteristiclookup.get_instance(label)
    if not wealth_characteristic:
        return {}

    return {
        "wealth_characteristic_id": wealth_characteristic.code,
        "product_id": None,
        "unit_of_measure_id": None,
        "wealth_characteristic__has_product": wealth_characteristic.has_product,
        "wealth_characteristic__variable_type": wealth_characteristic.variable_type,
    }


def is_zero_value(value) -> bool:
    """
    Return True if a cell value is a numeric zero, including a zero stored as text, e.g. "0" or " 0.0 ".
    """
    if isinstance(value, bool):
        return False
    if isinstance(value, (int, float)):
        return value == 0
    if isinstance(value, str) and value.strip():
        try:
            return float(value) == 0
        except ValueError:
            return False
    return False


def get_zero_summary_values(
    wealth_group_characteristic_values: list[dict], wealth_group_categories: list[str], summary_column: str
) -> list[dict]:
    """
    Return 0 Summary values for the Baseline Wealth Groups that don't have a numeric Wealth Characteristic.

    The agreed reporting rule is that a Wealth Group shows 0 if it doesn't have something that is in the BSS, and
    N/A if it isn't in the BSS at all.

    The main loop in wealth_characteristic_instances() skips zero and blank cells for numeric Wealth
    Characteristics, because hidden rows with a copied-down label contain zeros that would duplicate the real values.
    This function then adds the 0 values if any Baseline Wealth Group has a Summary value for
    a Wealth Characteristic (and product), then each of the other `wealth_group_categories` gets a Summary value of
    0. The min_value and max_value are also 0 if the existing Summary values have a range.
    WEALTH_GROUP_ATTRIBUTE_CHARACTERISTICS are excluded.
    """
    summary_values_by_characteristic = defaultdict(dict)
    for wealth_group_characteristic_value in wealth_group_characteristic_values:
        if (
            wealth_group_characteristic_value["reference_type"]
            == WealthGroupCharacteristicValue.CharacteristicReference.SUMMARY
            and wealth_group_characteristic_value.get("wealth_characteristic__variable_type")
            == WealthCharacteristic.VariableType.NUM
            and wealth_group_characteristic_value["wealth_characteristic_id"]
            not in WEALTH_GROUP_ATTRIBUTE_CHARACTERISTICS
        ):
            characteristic = (
                wealth_group_characteristic_value["wealth_characteristic_id"],
                wealth_group_characteristic_value.get("product_id") or "",
            )
            wealth_group_category = wealth_group_characteristic_value["wealth_group"][2]
            summary_values_by_characteristic[characteristic][wealth_group_category] = wealth_group_characteristic_value

    zero_values = []
    for summary_values in summary_values_by_characteristic.values():
        has_range = any(
            str(summary_value.get(field) or "").strip()
            for summary_value in summary_values.values()
            for field in ["min_value", "max_value"]
        )
        template = next(iter(summary_values.values()))
        for wealth_group_category in wealth_group_categories:
            if wealth_group_category in summary_values:
                continue
            zero_value = {key: value for key, value in template.items() if key != "bss_row"}
            zero_value["wealth_group"] = template["wealth_group"][:2] + [wealth_group_category, ""]
            zero_value["natural_key"] = zero_value["wealth_group"][:3] + template["natural_key"][3:]
            zero_value["value"] = 0
            zero_value["min_value"] = 0 if has_range else ""
            zero_value["max_value"] = 0 if has_range else ""
            zero_value["bss_column"] = summary_column
            zero_values.append(zero_value)
    return zero_values


@asset(partitions_def=bss_instances_partitions_def, io_manager_key="json_io_manager")
def wealth_characteristic_instances(
    context: AssetExecutionContext,
    config: BSSMetadataConfig,
    wealth_characteristic_dataframe,
    livelihood_summary_dataframe,
) -> Output[dict]:
    """
    WealthGroup and WealthGroupCharacteristicValue instances extracted from the BSS.
    """
    # Find the metadata for this BSS
    partition_key = context.asset_partition_key_for_output()
    livelihood_zone_baseline = LivelihoodZoneBaseline.objects.get_by_natural_key(*partition_key.split("~")[1:])

    df = wealth_characteristic_dataframe
    num_header_rows = 3  # wealth group category, district, village

    # Prepare the lookups, so they cache the individual results
    wealthgroupcategorylookup = WealthGroupCategoryLookup()
    wealthcharacteristiclookup = WealthCharacteristicLookup()
    label_map = get_wealth_characteristic_label_map()
    context.log.info("Loaded %d Wealth Characteristic Labels", len(label_map))

    # Get a dataframe of the Wealth Groups for each column
    wealth_group_df = get_wealth_group_dataframe(df, livelihood_zone_baseline, "WB", partition_key).set_index(
        "bss_column", drop=False
    )

    # Prepare the label column for matching against the label_map
    prepared_labels = prepare_lookup(df["A"])

    # Resolve each distinct label once. WealthCharacteristicLabel matches take precedence, with direct
    # WealthCharacteristic matches providing a lightweight path for characteristics that need no extra metadata.
    label_attributes = {}
    for label in prepared_labels.iloc[num_header_rows:].unique():
        if not label:
            continue
        attributes = get_wealth_characteristic_attributes(label, label_map, wealthcharacteristiclookup)
        if attributes:
            label_attributes[label] = attributes

    # Check that we recognize all of the wealth characteristic labels
    allow_unrecognized_labels = True
    unrecognized_labels = (
        df.iloc[num_header_rows:][
            ~prepared_labels.iloc[num_header_rows:].isin(label_attributes)
            & (prepared_labels.iloc[num_header_rows:] != "")
        ]
        .groupby("A")
        .apply(lambda x: ", ".join(x.index.astype(str)), include_groups=False)
    )
    if unrecognized_labels.empty:
        unrecognized_labels = pd.DataFrame(columns=["label", "rows"])
    else:
        unrecognized_labels = unrecognized_labels.reset_index()
        unrecognized_labels.columns = ["label", "rows"]
        message = "Unrecognized wealth characteristic labels:\n\n" + unrecognized_labels.to_markdown(index=False)
        if allow_unrecognized_labels:
            context.log.warning(message)
        else:
            raise ValueError(message)

    # Process the main part of the sheet to find the Wealth Group Characteristic Values

    # Regex matching is unreliable because of inconsistencies across BSSs from different countries. However, there are
    # a finite number of wealth characteristic labels (the value in column A) in use across the global set of BSSs.
    # Therefore, we map the strings to attributes directly.

    # Although the structure of this worksheet is not as complicated as the Data sheet, and we could build the fixture
    # using vector DataFrame operations, it is easier to maintain this code if it follows the same structure as the
    # `livelihood_activity_instances`. Therefore, we iterate over the rows rather than use vector operations.

    # Iterate over the rows
    wealth_group_characteristic_values = []
    last_product_id = None
    for row in df.iloc[num_header_rows:].index:  # Ignore the Wealth Group header rows
        label = prepared_labels[row]
        if not label:
            # Ignore blank rows
            continue
        # Get the attributes, taking a copy because product inheritance may alter them for this row.
        attributes = label_attributes.get(label, {}).copy()
        if is_ignored_wealth_characteristic_label(attributes):
            # Ignore any row explicitly recognized only so that it can be skipped.
            continue
        if not attributes:
            # Ignore rows that don't contain any relevant data (or whose labels weren't recognized)
            continue
        # Apply product inheritance
        if attributes.get("product_id"):
            last_product_id = attributes.get("product_id")
        elif attributes.get("wealth_characteristic__has_product"):
            if not last_product_id:
                raise ValueError(
                    "Wealth Characteristic Label '%s' in row %s requires a product, but there is no previous product to inherit"
                    % (label, row)
                )
            attributes["product_id"] = last_product_id
        else:
            # The current label doesn't need a product (and doesn't have one), so clear the last_product_id
            # so that it isn't inherited by subsequent labels.
            last_product_id = None

        # Lookup the Wealth Group Category from Column B
        wealth_group_category = wealthgroupcategorylookup.get(df.loc[row, "B"])
        if not wealth_group_category:
            # Ignore rows that don't contain a Wealth Group Category, which are typically calculated totals of the
            # per-Wealth Group Category values, e.g. MWKAS_30Sep15.xlsx has a row 13 that contains the sum of the
            # percentage of households data in rows 9-12.
            continue

        # Create the WealthGroupCharacteristic records
        if any(value for value in df.loc[row, "C":]):
            is_percentage = "percentage" in (attributes.get("wealth_characteristic_id") or "").lower()
            is_numeric = (
                attributes.get("wealth_characteristic__variable_type") == WealthCharacteristic.VariableType.NUM
            )

            # The Community and Wealth Group values and the Summary value/min_value/max_value
            # are checked as two independent groups.
            # I think that is common for most BSSes to have the same scale within a group
            #  E.g. Burkina Faso BF01 'WB' row 9("percentage of households" for VP),
            # which has whole-number Community Interviews (15, 18, 9, ...) but a Summary that is already a
            # fraction (0.22). Conversely, see Mali ML05 'WB' row 345 ("percentage of female-headed
            # households" for VP), where a "1" among the Community Interview values (3, 3, 1, 2, 3, ...) is
            # only recognizable as 1% because its siblings in that same group are all > 1.
            community_columns = [
                value_column
                for value_column in df.columns[2:-3]
                if wealth_group_df.loc[value_column, "full_name"]
                and (
                    not wealth_group_df.loc[value_column, "wealth_group_category"]
                    or wealth_group_df.loc[value_column, "wealth_group_category"] == wealth_group_category
                )
            ]
            community_group_is_whole_number_percentage = is_percentage and whole_number_percentage_in_columns(
                df, row, community_columns, partition_key
            )
            summary_group_is_whole_number_percentage = is_percentage and whole_number_percentage_in_columns(
                df, row, df.columns[-3:], partition_key
            )

            # Iterate over the value columns, from Column C to the the Summary Column.
            # We don't iterate over the last two columns because they contain the min_value and max_value that are
            # part of the Summary Wealth Characteristic Value rather than a separate Wealth Characteristic Value.
            for column in df.columns[2:-2]:
                value = df.loc[row, column]
                try:
                    # Add find the reference_type:
                    # Wealth Group (Form 4) values will have a full name and a wealth group category from Row 3
                    if (
                        wealth_group_df.loc[column, "full_name"]
                        and wealth_group_df.loc[column, "wealth_group_category"]
                    ):
                        reference_type = WealthGroupCharacteristicValue.CharacteristicReference.WEALTH_GROUP
                    # Community (Form 3) values will have a full name from Rows 4 and 5, but no wealth group category
                    elif wealth_group_df.loc[column, "full_name"]:
                        reference_type = WealthGroupCharacteristicValue.CharacteristicReference.COMMUNITY
                    # Summary values will not have full name or a wealth category, and will be in the last 3 columns
                    elif column == df.columns[-3]:
                        reference_type = WealthGroupCharacteristicValue.CharacteristicReference.SUMMARY
                    # There is no full name, and this isn't the summary, so we can ignore this column. This happens
                    # because there are typically blank columns in BSS between each wealth group category. For example,
                    # in MWKAS_30Sep15.xlsx they are in columns L, V, AF, AP and AZ
                    else:
                        reference_type = None

                    # Ignore zero values for numeric Wealth Characteristics. The Summary also has a min_value and
                    # max_value, so only ignore it if they are also zero or blank, e.g. to keep a range of 0-3.
                    if is_numeric:
                        if reference_type == WealthGroupCharacteristicValue.CharacteristicReference.SUMMARY:
                            summary_values = [value, df.loc[row, df.columns[-2]], df.loc[row, df.columns[-1]]]
                            if all(is_zero_value(v) or not str(v).strip() for v in summary_values):
                                continue
                        elif is_zero_value(value):
                            continue

                    # Only store Wealth Group Characteristic Values that have a value (which is non-zero for numeric
                    # Wealth Characteristics, but might be zero for other Wealth Characteristics).
                    # Ignore columns where we couldn't determine the reference_type. Even though these are
                    # supposed to be blank columns, they sometimes contain 0 values for some rows, particularly where
                    # the Wealth Characteristic Value for the adjacent columns is also 0.
                    # Ignore Form 4 Wealth Group Characteristic Values where the Value is for a different Wealth Group
                    # to the one being interviewed. I.e. if there is a Wealth Group Category on Row 3 it must match the
                    # Wealth Group Category in Column B.
                    if (
                        value != ""
                        and reference_type
                        and (
                            not wealth_group_df.loc[column, "wealth_group_category"]
                            or wealth_group_df.loc[column, "wealth_group_category"] == wealth_group_category
                        )
                    ):
                        wealth_group_characteristic_value = attributes.copy()

                        # The natural key for the Wealth Group is made up of the Livelihood Zone Baseline, the
                        # Wealth Group Category from column B and the Community Full Name from Rows 4 and 5.
                        wealth_group_characteristic_value["wealth_group"] = [
                            livelihood_zone_baseline.livelihood_zone_id,
                            livelihood_zone_baseline.reference_year_end_date.isoformat(),
                            wealth_group_category,
                            # Note that we need to use the actual name from the instance, not the one calculated from
                            # the BSS, which might have been matched using an alias.
                            (
                                wealth_group_df.loc[column, "community"][2]
                                if wealth_group_df.loc[column, "community"]
                                else ""
                            ),
                        ]

                        wealth_group_characteristic_value["reference_type"] = reference_type

                        # If this is the summary, then also save the min and max values.
                        if reference_type == WealthGroupCharacteristicValue.CharacteristicReference.SUMMARY:
                            min_value = df.loc[row, df.columns[-2]]
                            max_value = df.loc[row, df.columns[-1]]
                            if is_percentage:
                                value = resolve_percentage(value, summary_group_is_whole_number_percentage)
                                min_value = resolve_percentage(min_value, summary_group_is_whole_number_percentage)
                                max_value = resolve_percentage(max_value, summary_group_is_whole_number_percentage)
                            # `value` is a JSONField that expects a float, str or list, not a date/datetime,
                            # so serialize date/datetime cell values (e.g. from a BSS correction) to isoformat.
                            if isinstance(min_value, (datetime.date, datetime.datetime)):
                                min_value = min_value.isoformat()
                            if isinstance(max_value, (datetime.date, datetime.datetime)):
                                max_value = max_value.isoformat()
                            wealth_group_characteristic_value["min_value"] = min_value
                            wealth_group_characteristic_value["max_value"] = max_value
                        elif is_percentage:
                            value = resolve_percentage(value, community_group_is_whole_number_percentage)

                        if isinstance(value, (datetime.date, datetime.datetime)):
                            value = value.isoformat()

                        wealth_group_characteristic_value["value"] = value

                        # Save the column and row, to aid trouble-shooting
                        wealth_group_characteristic_value["bss_sheet"] = "WB"
                        wealth_group_characteristic_value["bss_column"] = column
                        wealth_group_characteristic_value["bss_row"] = row

                        # Add the natural key to support lookups and foreign key validation
                        wealth_group_characteristic_value["natural_key"] = wealth_group_characteristic_value[
                            "wealth_group"
                        ][
                            :3  # livelihood_zone, reference_year_end_date, wealth_group_category
                        ] + [
                            wealth_group_characteristic_value["wealth_characteristic_id"],
                            wealth_group_characteristic_value["reference_type"],
                            wealth_group_characteristic_value["product_id"]
                            or "",  # Natural key components must be "" rather than None
                            wealth_group_characteristic_value["wealth_group"][3],  # full_name
                        ]

                        wealth_group_characteristic_values.append(wealth_group_characteristic_value)

                except Exception as e:
                    raise RuntimeError(
                        "Unhandled error in %s processing cell 'WB'!%s%s" % (partition_key, column, row)
                    ) from e

    # Baseline Wealth Groups that don't have a numeric Wealth Characteristic in the BSS have a 0 value rather than none.
    # A Wealth Group without any Summary values was never completed in the BSS, so it is N/A rather than 0.
    # The WEALTH_GROUP_ATTRIBUTE_CHARACTERISTICS don't count, because they are often filled in from the wealth
    # breakdown for a Wealth Group that wasn't interviewed, e.g. P-FHH in ML01 2023-06-30.
    summary_wealth_group_categories = {
        value["wealth_group"][2]
        for value in wealth_group_characteristic_values
        if value["reference_type"] == WealthGroupCharacteristicValue.CharacteristicReference.SUMMARY
        and value["wealth_characteristic_id"] not in WEALTH_GROUP_ATTRIBUTE_CHARACTERISTICS
    }
    wealth_group_categories = [
        category
        for category in dict.fromkeys(wealth_group_df["wealth_group_category"].dropna())
        if category in summary_wealth_group_categories
    ]
    wealth_group_characteristic_values += get_zero_summary_values(
        wealth_group_characteristic_values, wealth_group_categories, df.columns[-3]
    )

    # Build the Wealth Group dataframe that will be used to create the Wealth Group instances
    # A Wealth Group is the intersection of a Wealth Group Category and a Community (including a null Community for
    # a Baseline Wealth Group containing the summary values).
    # Drop the rows from the wealth_group_df that don't have a Wealth Group Category, which came from the columns for
    # the Community interviews and the summary values.
    wealth_group_df = wealth_group_df[wealth_group_df["wealth_group_category"].notnull()]
    # We also need to add an extra row for each Wealth Group Category with a null Community, to create the
    # Baseline Wealth Groups. Take the distinct Wealth Group Categories from across all of the columns
    # as there are cases where a Community's Wealth Group interview columns don't necessarily cover
    # every Wealth Group Category (e.g. HT04 BSS has a missing entry for the first B/O interview for the
    # Bas-coussin community that silently dropped any category missing from that Community.
    baseline_wealth_group_df = wealth_group_df.drop_duplicates(subset="wealth_group_category")[
        [
            "wealth_group_category_original",
            "wealth_group_category",
            "livelihood_zone_baseline",
        ]
    ].reset_index(drop=True)
    baseline_wealth_group_df["community"] = None
    baseline_wealth_group_df["district"] = ""
    baseline_wealth_group_df["name"] = ""
    baseline_wealth_group_df["full_name"] = ""
    baseline_wealth_group_df["natural_key"] = baseline_wealth_group_df["wealth_group_category"].apply(
        lambda wealth_group_category: [
            livelihood_zone_baseline.livelihood_zone_id,
            livelihood_zone_baseline.reference_year_end_date.isoformat(),
            wealth_group_category,
            "",
        ]
    )
    # Now that the Baseline Wealth Groups have been identified, drop the columns that have a Wealth Group Category
    # but no Community name. These are unused template interview columns (e.g. SO03 'WB'!M:T for VP), or separator
    # columns that repeat the Wealth Group Category. The loop above doesn't create any Wealth Group Characteristic
    # Values for these columns, and if we kept them they would share the natural key of the Baseline Wealth Group
    # (which also has a blank full_name) and create duplicate Wealth Groups.
    wealth_group_df = wealth_group_df[wealth_group_df["full_name"] != ""]
    wealth_group_df = pd.concat(
        [
            wealth_group_df,
            baseline_wealth_group_df,
        ]
    )

    # Add the percentage of households and average household size to the wealth groups

    # Create a dataframe of the Wealth Group Characteristic Values so that we can extract the
    # percentage of households and average household size, and run additional validation.
    # Zero values for numeric Wealth Characteristics aren't saved, so there might not be any values at all.
    value_df = pd.DataFrame.from_records(wealth_group_characteristic_values)
    if value_df.empty:
        value_df = pd.DataFrame(columns=["wealth_group", "wealth_characteristic_id", "reference_type", "value"])
    value_df["wealth_group_category"] = value_df["wealth_group"].apply(lambda wealth_group: wealth_group[2])
    value_df["full_name"] = value_df["wealth_group"].apply(lambda wealth_group: wealth_group[3])

    # Filter the Wealth Group Characteristic Values to just those attributes,
    # where the source is either the Wealth Group Interview or the Summary.
    # (The Community Interview values aren't used for the Wealth Group household size or percentage of households).
    extra_attributes_df = value_df[
        value_df["wealth_characteristic_id"].isin(["percentage of households", "household size"])
        & value_df["reference_type"].isin(
            [
                WealthGroupCharacteristicValue.CharacteristicReference.WEALTH_GROUP,
                WealthGroupCharacteristicValue.CharacteristicReference.SUMMARY,
            ]
        )
    ][["wealth_group_category", "full_name", "wealth_characteristic_id", "value"]]
    extra_attributes_df = verbose_pivot(
        extra_attributes_df,
        values="value",
        index=["wealth_group_category", "full_name"],
        columns="wealth_characteristic_id",
    )
    extra_attributes_df = extra_attributes_df.rename(
        columns={
            "percentage of households": "percentage_of_households",
            "household size": "average_household_size",
        }
    )
    # The pivot only contains columns for attributes that have at least one value, so add any that are missing.
    for column in ["percentage_of_households", "average_household_size"]:
        if column not in extra_attributes_df.columns:
            extra_attributes_df[column] = None

    # Add the extra attributes to the Wealth Groups
    wealth_group_df = pd.merge(
        wealth_group_df, extra_attributes_df, on=["full_name", "wealth_group_category"], how="left"
    )

    # We also need total income, expenditure and kcals from the summary section on the Data worksheet
    # First drop any rows that aren't the header rows except the totals. The totals rows are identified by
    # having a label that starts with "Total" or "Synthèse"
    summary_df = livelihood_summary_dataframe[
        (livelihood_summary_dataframe.index.isin(HEADER_ROWS))
        | (livelihood_summary_dataframe["A"].str.lower().str.startswith("total"))
        | (livelihood_summary_dataframe["A"].str.lower().str.startswith("synthèse"))
        | (livelihood_summary_dataframe["A"].str.lower().str.startswith("food summary"))
        | (livelihood_summary_dataframe["A"].str.lower().str.startswith("income summary"))
        | (livelihood_summary_dataframe["A"].str.lower().str.startswith("expenditure summary"))
    ]
    # Check we found the expected number of rows
    if summary_df.shape[0] != 6:
        raise ValueError(
            f'Expected 6 rows in summary_df, but found {summary_df.shape[0]}: {", ".join(summary_df.iloc[:, 0].tolist())}'
        )
    # Rename the headings in column A for the totals rows
    summary_df.iloc[3, 0] = "percentage_kcals"
    summary_df.iloc[4, 0] = "income"
    summary_df.iloc[5, 0] = "expenditure"

    # Find the Wealth Group for each column in the Data worksheet, keeping only the columns that identify a single
    # Wealth Group, so that the merge with the wealth_group_df below doesn't create duplicate Wealth Groups.
    # This drops unused template interview columns that have a Wealth Group Category in Row 3 but no Community
    # name (e.g. SO03 'Data'!B:I for VP), which would otherwise all match the Baseline Wealth Group.
    data_wealth_group_df = get_wealth_group_dataframe(summary_df, livelihood_zone_baseline, "Data", partition_key)
    data_wealth_group_df = data_wealth_group_df[data_wealth_group_df["wealth_group_category"].notnull()]
    is_community_column = data_wealth_group_df["full_name"] != ""
    row_3_labels = summary_df.loc[3]
    is_summary_column = ~is_community_column & data_wealth_group_df["bss_column"].map(
        lambda column: not (
            isinstance(row_3_labels.get(column), str)
            and row_3_labels.get(column).strip()
            and wealthgroupcategorylookup.get(row_3_labels.get(column))
        )
    )
    data_wealth_group_df = pd.concat(
        [
            data_wealth_group_df[is_community_column],
            data_wealth_group_df[is_summary_column].drop_duplicates(subset="wealth_group_category"),
        ]
    )

    # Now transpose the dataframe and then join it to the wealth groups so we can access
    # the real full_name and wealth_category
    summary_df = pd.merge(
        summary_df.set_index("A").transpose(),
        data_wealth_group_df.set_index("bss_column"),
        left_index=True,
        right_index=True,
    )

    # Add the summary attributes to the Wealth Groups
    wealth_group_df = pd.merge(
        wealth_group_df,
        summary_df[["full_name", "wealth_group_category", "income", "expenditure", "percentage_kcals"]],
        on=["full_name", "wealth_group_category"],
        how="left",
    )

    # Calculate the kcals_consumed
    # Derive it by multiplying percentage_kcals by:
    #   2100 (kcals per person per day) * 365 (days per year) * average_household_size
    # Convert columns to numeric to handle string values from the dataframe
    wealth_group_df["percentage_kcals"] = pd.to_numeric(wealth_group_df["percentage_kcals"], errors="coerce")
    wealth_group_df["average_household_size"] = pd.to_numeric(
        wealth_group_df["average_household_size"], errors="coerce"
    )
    wealth_group_df["kcals_consumed"] = (
        wealth_group_df["percentage_kcals"] * 2100 * 365 * wealth_group_df["average_household_size"]
    )

    # Some fields will contain pd.NA, e.g. percentage_of_households for Community Wealth Groups, so replace with None
    wealth_group_df = wealth_group_df.astype(object).replace(pd.NA, None)

    # Add the bss_sheet so that we can get better references in error messages
    wealth_group_df["bss_sheet"] = "WB"

    result = {
        "WealthGroup": wealth_group_df.to_dict(orient="records"),
        "WealthGroupCharacteristicValue": wealth_group_characteristic_values,
    }
    metadata = {
        "num_wealth_groups": len(wealth_group_df),
        "num_wealth_group_characteristic_values": len(wealth_group_characteristic_values),
        "num_unrecognized_labels": len(unrecognized_labels),
        "pct_rows_recognized": round(
            (
                1
                - len(df.iloc[num_header_rows:][df.iloc[num_header_rows:]["A"].isin(unrecognized_labels["label"])])
                / len(df.iloc[num_header_rows:])
            )
            * 100
        ),
        "preview": MetadataValue.md(f"```json\n{json.dumps(result, indent=4, ensure_ascii=False, default=str)}\n```"),
    }
    if not unrecognized_labels.empty:
        metadata["unrecognized_labels"] = MetadataValue.md(unrecognized_labels.to_markdown(index=False))

    return Output(
        result,
        metadata=metadata,
    )


@asset(partitions_def=bss_instances_partitions_def, io_manager_key="json_io_manager")
def wealth_characteristic_valid_instances(
    context: AssetExecutionContext,
    config: BSSMetadataConfig,
    wealth_characteristic_instances,
) -> Output[dict]:
    """
    Valid  WealthGroup and WealthGroupCharacteristicValue instances from a BSS, ready to be loaded via a Django fixture.
    """
    partition_key = context.asset_partition_key_for_output()
    return validate_instances(context, config, wealth_characteristic_instances, partition_key)


@asset(partitions_def=bss_instances_partitions_def, io_manager_key="json_io_manager")
def wealth_characteristic_fixture(
    context: AssetExecutionContext,
    config: BSSMetadataConfig,
    wealth_characteristic_valid_instances,
) -> Output[list[dict]]:
    """
    Django fixture for the Livelihood Activities from a BSS.
    """
    return get_fixture_from_instances(wealth_characteristic_valid_instances)


@asset(partitions_def=bss_instances_partitions_def, pool="django_loaddata")
def imported_wealth_characteristics(
    context: AssetExecutionContext,
    wealth_characteristic_fixture,
) -> Output[None]:
    """
    Imported Django fixtures for a BSS, added to the Django database.
    """
    return import_fixture(wealth_characteristic_fixture)
