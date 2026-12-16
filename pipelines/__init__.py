import warnings

import fsspec
from dagster import Definitions, EnvVar
from gdrivefs.core import GoogleDriveFileSystem

from .assets.base import (
    bss_metadata,
    completed_bss_metadata,
    corrected_files,
    original_files,
)
from .assets.baseline import baseline_instances, community_instances
from .assets.error_report import error_report
from .assets.fixtures import (
    consolidated_fixture,
    imported_baseline,
    imported_communities,
    uploaded_baselines,
)
from .assets.key_parameter import (
    key_parameter_dataframe,
    key_parameter_instances,
    key_parameter_valid_instances,
    livelihood_activity_groups,
)
from .assets.livelihood_activity import (
    all_livelihood_activity_labels_dataframe,
    all_livelihood_summary_labels_dataframe,
    imported_livelihood_activities,
    livelihood_activity_dataframe,
    livelihood_activity_fixture,
    livelihood_activity_instances,
    livelihood_activity_label_dataframe,
    livelihood_activity_label_recognition_dataframe,
    livelihood_activity_valid_instances,
    livelihood_summary_dataframe,
    livelihood_summary_label_dataframe,
    summary_livelihood_activity_labels_dataframe,
    summary_livelihood_summary_labels_dataframe,
)
from .assets.livelihood_product_category import (
    imported_livelihood_product_categories,
    livelihood_product_category_dataframe,
    livelihood_product_category_fixture,
    livelihood_product_category_instances,
    livelihood_product_category_valid_instances,
    other_food_purchase_summ_dataframe,
)
from .assets.other_cash_income import (
    all_other_cash_income_labels_dataframe,
    imported_other_cash_income_activities,
    other_cash_income_dataframe,
    other_cash_income_fixture,
    other_cash_income_instances,
    other_cash_income_label_dataframe,
    other_cash_income_valid_instances,
    summary_other_cash_income_labels_dataframe,
)
from .assets.seasonal_calendar import (
    all_seasonal_calendar_labels_dataframe,
    imported_seasonal_activities,
    seasonal_activity_fixture,
    seasonal_activity_instances,
    seasonal_activity_valid_instances,
    seasonal_calendar_dataframe,
    seasonal_calendar_label_dataframe,
    summary_seasonal_calendar_labels_dataframe,
)
from .assets.wealth_characteristic import (
    all_wealth_characteristic_labels_dataframe,
    imported_wealth_characteristics,
    summary_wealth_characteristic_labels_dataframe,
    wealth_characteristic_dataframe,
    wealth_characteristic_fixture,
    wealth_characteristic_instances,
    wealth_characteristic_label_dataframe,
    wealth_characteristic_valid_instances,
)
from .assets.wild_foods import (
    all_wild_foods_labels_dataframe,
    imported_wild_foods_activities,
    summary_wild_foods_labels_dataframe,
    wild_foods_dataframe,
    wild_foods_fixture,
    wild_foods_instances,
    wild_foods_label_dataframe,
    wild_foods_valid_instances,
)
from .jobs.fixtures import (
    create_consolidated_fixture,
    extract_dataframes,
    import_baseline_from_fixture,
    import_communities_from_fixture,
    import_seas_cal_from_fixture,
    summarize_dataframes,
    update_external_assets,
    upload_baselines,
)
from .jobs.metadata import load_all_geographies, update_metadata
from .resources import (
    DataFrameCSVIOManager,
    DataFrameExcelIOManager,
    JSONIOManager,
    PickleIOManager,
)
from .sensors import bss_instance_sensor, pipeline_status_sensor

# Register our gdrivefs fork as the handler for gdrive:// paths. Newer fsspec releases (including the 2026.9.0
# required by HEA-1491) map gdrive:// to the `gdrive_fsspec` module, which the fork does not provide, so without
# this explicit registration UPath("gdrive://...") fails with "ImportError: Please install gdrive_fs".
fsspec.register_implementation("gdrive", GoogleDriveFileSystem, clobber=True)

# Ignore ExperimentalWarning: Function `DagsterInstance.report_runless_asset_event`
warnings.filterwarnings("ignore", r"Function `DagsterInstance.report_runless_asset_event` is experimental")

defs = Definitions(
    assets=[
        bss_metadata,
        completed_bss_metadata,
        original_files,
        corrected_files,
        baseline_instances,
        community_instances,
        livelihood_activity_dataframe,
        livelihood_activity_label_dataframe,
        all_livelihood_activity_labels_dataframe,
        summary_livelihood_activity_labels_dataframe,
        livelihood_summary_dataframe,
        livelihood_summary_label_dataframe,
        all_livelihood_summary_labels_dataframe,
        summary_livelihood_summary_labels_dataframe,
        livelihood_activity_label_recognition_dataframe,
        livelihood_activity_instances,
        livelihood_activity_valid_instances,
        livelihood_activity_fixture,
        imported_livelihood_activities,
        other_cash_income_dataframe,
        other_cash_income_label_dataframe,
        all_other_cash_income_labels_dataframe,
        summary_other_cash_income_labels_dataframe,
        other_cash_income_instances,
        other_cash_income_valid_instances,
        other_cash_income_fixture,
        imported_other_cash_income_activities,
        livelihood_activity_groups,
        key_parameter_dataframe,
        key_parameter_instances,
        key_parameter_valid_instances,
        wild_foods_dataframe,
        wild_foods_label_dataframe,
        all_wild_foods_labels_dataframe,
        summary_wild_foods_labels_dataframe,
        wild_foods_instances,
        wild_foods_valid_instances,
        wild_foods_fixture,
        imported_wild_foods_activities,
        livelihood_product_category_dataframe,
        other_food_purchase_summ_dataframe,
        livelihood_product_category_instances,
        livelihood_product_category_valid_instances,
        livelihood_product_category_fixture,
        imported_livelihood_product_categories,
        wealth_characteristic_dataframe,
        wealth_characteristic_label_dataframe,
        all_wealth_characteristic_labels_dataframe,
        summary_wealth_characteristic_labels_dataframe,
        wealth_characteristic_instances,
        wealth_characteristic_valid_instances,
        wealth_characteristic_fixture,
        imported_wealth_characteristics,
        seasonal_calendar_dataframe,
        seasonal_calendar_label_dataframe,
        all_seasonal_calendar_labels_dataframe,
        summary_seasonal_calendar_labels_dataframe,
        seasonal_activity_instances,
        seasonal_activity_valid_instances,
        seasonal_activity_fixture,
        imported_seasonal_activities,
        consolidated_fixture,
        uploaded_baselines,
        imported_communities,
        imported_baseline,
        error_report,
    ],
    jobs=[
        update_metadata,
        update_external_assets,
        upload_baselines,
        import_communities_from_fixture,
        extract_dataframes,
        summarize_dataframes,
        create_consolidated_fixture,
        import_baseline_from_fixture,
        load_all_geographies,
        import_seas_cal_from_fixture,
    ],
    resources={
        "io_manager": PickleIOManager(base_path=EnvVar("DAGSTER_ASSET_BASE_PATH")),  # Used by default
        "json_io_manager": JSONIOManager(base_path=EnvVar("DAGSTER_ASSET_BASE_PATH")),
        "dataframe_csv_io_manager": DataFrameCSVIOManager(base_path=EnvVar("DAGSTER_ASSET_BASE_PATH")),
        "dataframe_excel_io_manager": DataFrameExcelIOManager(base_path=EnvVar("DAGSTER_ASSET_BASE_PATH")),
    },
    sensors=[bss_instance_sensor, pipeline_status_sensor],
)
