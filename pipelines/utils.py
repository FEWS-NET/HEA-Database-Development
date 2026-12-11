import importlib
import re
from collections.abc import Iterable

import pandas as pd
from dagster import MetadataValue

# Indentation for the continuation lines of a multi-line error message in an `errors` metadata entry
ERROR_CONTINUATION_INDENT = "    "

EXCEL_FORMULA_REFERENCE_RE = re.compile(
    r"(?:(?P<sheet>'(?:[^']|'')+'|[A-Za-z0-9_]+)!)?"
    r"(?P<start_col>\$?[A-Z]{1,3})(?P<start_row>\$?\d+)"
    r"(?::(?P<end_col>\$?[A-Z]{1,3})(?P<end_row>\$?\d+))?"
)

# A plain number stored as text, e.g. "2", " 50 ", "1.5" or "-3". Deliberately excludes the other strings that
# float() accepts, such as "1e3", "1_000", "nan" and "inf", and the Unicode digits that str.isnumeric() accepts,
# such as "½" and "²". A decimal comma, e.g. "2,5", is not converted either.
NUMERIC_TEXT_RE = re.compile(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)")


def name_from_class(obj):
    """
    Get the fully qualified dot-notation string name for an object or class
    """
    if not hasattr(obj, "__qualname__") or not hasattr(obj, "__module__"):
        # o is not a class, so we need to get the class from the object
        obj = obj.__class__
    module = "" if obj.__module__ in (None, str.__module__) else obj.__module__ + "."
    return module + obj.__qualname__


def class_from_name(full_name):
    """
    Load a class from a dot-notation string name
    """
    try:
        module_name, class_name = full_name.rsplit(".", 1)
    except ValueError as e:
        raise ValueError(f"Can't extract separate module and class names from '{full_name}'") from e
    # load the module, will raise ImportError if module cannot be loaded
    m = importlib.import_module(module_name)
    # get the class, will raise AttributeError if class cannot be found
    c = getattr(m, class_name)
    return c


def get_index(search_text: str | list[str], data: pd.Series, offset: int = 0) -> int | None:
    """
    Return the index of the first value in a Series that matches the text, or None if there is no match.

    Note that the search is case-insensitive.

    The text to search for can be a string or a list of strings, in which case the function
    returns the first cell that matches any of the supplied strings.
    """
    # Make sure we have an iterable that we can pass to `.isin()`
    if isinstance(search_text, str) or not isinstance(search_text, Iterable):
        search_text = [str(search_text)]
    # Make sure that the search terms are lowercase and stripped of leading/trailing whitespace
    search_text = [str(search_term).lower().strip() for search_term in search_text]
    # Convert the Series to a set of True/False values based on whether they match one of the
    # search_text values.
    matches = data.astype(str).str.lower().str.strip().isin(search_text)
    # If we don't find a match, return None
    if not matches.any():
        return None
    # Use idxmax to return the index of the first match.
    # This works because in Pandas True > False, so idxmax() returns the index of the first True.
    result = matches.idxmax()
    # Offset the index if necessary
    if offset:
        result = data.index[data.index.get_loc(result) + offset]
    return result


def get_sample_data(df: pd.DataFrame, rows: list[int], max_columns: int = 10) -> pd.DataFrame:
    """
    Get a sample of the data to include in an error message.

    The BSS contains many columns, and including all of them in an error
    message makes the message unreadable, so return the first and last columns
    up to the specified number of columns.
    """
    # Use replace/dropna/fillna so that the sample only includes the columns that have data
    sample_data = df.loc[rows].replace("", pd.NA).dropna(axis="columns", subset=rows[-1]).fillna("")
    # Don't show more than max_columns in the error message, to make the message more readable
    leading_cols = max_columns // 2
    if sample_data.shape[1] > max_columns:
        sample_data = pd.concat(
            [
                sample_data.iloc[:, :leading_cols],
                # Add a column of "..." to indicate that there are more columns
                pd.DataFrame(["..."] * sample_data.shape[0], columns=["..."], index=sample_data.index),
                sample_data.iloc[:, (leading_cols + 1 - max_columns) :],
            ],
            axis="columns",
        )
    return sample_data


def prepare_lookup(data: str | list[str] | pd.Series | pd.DataFrame) -> pd.Series | pd.DataFrame:
    """
    Prepare a Series or DataFrame for lookup operations by converting to lowercase strings and stripping whitespace.
    """
    if isinstance(data, pd.DataFrame):
        result = data
    elif isinstance(data, (list, pd.Series)):
        result = pd.DataFrame(data)
    else:
        # Handle other types (like str, int, float)
        result = pd.DataFrame([data])

    result = result.map(str).map(str.strip).map(str.lower).replace(r"\s+", " ", regex=True)

    if isinstance(data, pd.DataFrame):
        return result
    elif isinstance(data, (list, pd.Series)):
        return result.iloc[:, 0]
    return result.iloc[0, 0]


def verbose_pivot(df: pd.DataFrame, values: str | list[str], index: str | list[str], columns: str | list[str]):
    """
    Pivot a DataFrame, or log a detailed exception in the event of a failure

    Failures are typically caused by duplicate entries in the index.
    """
    # Make sure index and columns are lists so we can concatenate them in the error handler, if needed.
    if isinstance(index, str):
        index = [index]
    if isinstance(columns, str):
        columns = [columns]
    try:
        return pd.pivot(df, values=values, index=index, columns=columns).reset_index()
    except ValueError as e:
        # Need to fillna, otherwise the groupby returns an empty dataframe
        duplicates = df.fillna("").groupby(index + columns).size().reset_index(name="count")

        # Filter for the entries that appear more than once, i.e., duplicates
        duplicates = duplicates[duplicates["count"] > 1]

        error_df = pd.merge(df.fillna(""), duplicates[index + columns], on=index + columns)

        raise ValueError(str(e) + "\n" + error_df.to_markdown()) from e


def get_cell_formula(worksheet, cell_reference: str) -> str | None:
    """
    Return the formula string from a worksheet cell, or None if the cell does not contain a formula.
    """
    value = worksheet[cell_reference].value
    return value if isinstance(value, str) and value.startswith("=") else None


def get_formula_references(formula: str, default_sheet: str | None = None) -> list[dict[str, str | int | bool]]:
    """
    Decode an Excel formula and return the referenced cells/ranges.

    Each reference includes the sheet name (or the supplied default sheet), the
    start/end coordinates, the row numbers and whether the reference is a range.
    Duplicate references are removed.
    """
    references = []
    seen = set()

    for match in EXCEL_FORMULA_REFERENCE_RE.finditer(formula):
        sheet = match.group("sheet")
        if sheet:
            if sheet.startswith("'") and sheet.endswith("'"):
                sheet = sheet[1:-1].replace("''", "'")
        else:
            sheet = default_sheet

        start_col = match.group("start_col").replace("$", "")
        start_row = int(match.group("start_row").replace("$", ""))
        end_col = match.group("end_col")
        end_row = match.group("end_row")
        if end_col:
            end_col = end_col.replace("$", "")
        if end_row:
            end_row = int(end_row.replace("$", ""))
        else:
            end_row = start_row
            end_col = start_col

        reference = {
            "sheet": sheet or "",
            "start_coordinate": f"{start_col}{start_row}",
            "start_col": start_col,
            "start_row": start_row,
            "end_coordinate": f"{end_col}{end_row}",
            "end_col": end_col,
            "end_row": end_row,
            "is_range": bool(match.group("end_col")),
        }
        key = tuple(reference.items())
        if key not in seen:
            seen.add(key)
            references.append(reference)

    return references


def get_errors_metadata(errors: list[str]) -> MetadataValue:
    """
    Format a list of error messages as an `errors` metadata entry.
    """
    formatted_errors = [error.replace("\n", f"\n{ERROR_CONTINUATION_INDENT}") for error in errors]
    return MetadataValue.md(f'```text\n{"\n".join(formatted_errors)}\n```')


def convert_numeric_text(value, integer: bool = False):
    """
    Convert a number stored as text in a BSS cell into an int or float.

    Excel cells formatted as text (e.g. MG01 'Data'!BB452 containing "2") still behave as numbers in BSS formulas,
    but are read as strings. Left as strings, values derived from them in the pipeline are silently corrupted by
    Python sequence repetition, e.g. times_per_month 2 * months_per_year "2" gives times_per_year "22".
    """
    if not isinstance(value, str) or not NUMERIC_TEXT_RE.fullmatch(value.strip()):
        return value
    number = float(value.strip())
    if number.is_integer():
        return int(number)
    return value if integer else number
