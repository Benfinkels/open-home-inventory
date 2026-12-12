"""Standalone Excel snapshot of the stored insurance schedule."""

from contextlib import closing
from decimal import Decimal, InvalidOperation, localcontext
from pathlib import Path
import sqlite3
from tempfile import NamedTemporaryFile

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

from .csv_exporter import CSV_HEADERS

FIELDS = ("id", *CSV_HEADERS)
MIN_EXCEL_NUMBER = Decimal("2.2251e-308")
MAX_EXCEL_NUMBER = Decimal("9.99999999999999e307")
AMOUNTS = {
    "estimated_replacement_value_usd": "Replacement Value (USD)",
    "estimated_acv_usd": "Actual Cash Value (USD)",
    "purchase_price_usd": "Purchase Price (USD)",
}


def _title(field):
    if field == "id":
        return "Asset ID"
    return AMOUNTS.get(field, field.replace("_", " ").title())


def _numeric(value, field):
    try:
        result = Decimal(str(value))
    except InvalidOperation as exc:
        raise ValueError(f"{field} must be a number") from exc
    if not result.is_finite():
        raise ValueError(f"{field} must be finite")
    digits = "".join(map(str, result.as_tuple().digits)).rstrip("0")
    if result and (not MIN_EXCEL_NUMBER <= result.copy_abs() <= MAX_EXCEL_NUMBER or len(digits) > 15):
        raise ValueError(f"{field} exceeds the numeric precision of this Excel export")
    return result


def _value(item, field):
    value = item.get(field)
    if value is None or value == "":
        return None
    if field in AMOUNTS or field == "quantity":
        return _numeric(value, field)
    if field == "receipt_verified":
        if value not in (True, False):
            raise ValueError("receipt_verified must be a boolean or 0/1")
        return bool(value)

    value = str(value)
    if len(value) > 32767:
        raise ValueError(f"{field} exceeds Excel's 32,767-character limit")
    return value


def _write_numeric(cell, value):
    # Give the numeric cell its exact decimal spelling rather than coercing it through a float.
    cell.value = str(value)
    cell.data_type = "n"


def _currency(cell, value):
    places = max(2, -value.normalize().as_tuple().exponent)
    if places > 15 or value.adjusted() > 14:
        cell.number_format = '"$"0.00000000000000E+00'
    else:
        cell.number_format = '"$"#,##0.' + "0" * places


def _header(sheet, labels):
    sheet.append(labels)
    for cell in sheet[1]:
        cell.font = Font(color="FFFFFF", bold=True)
        cell.fill = PatternFill("solid", fgColor="24415C")
    sheet.freeze_panes = "A2"
    for index, name in enumerate(labels, 1):
        sheet.column_dimensions[get_column_letter(index)].width = max(14, len(name) + 2)


def export_inventory_xlsx(items, output_path):
    """Write Summary and Asset Schedule sheets from the same inventory records."""
    workbook = Workbook()
    summary = workbook.active
    summary.title = "Summary"
    schedule = workbook.create_sheet("Asset Schedule")
    _header(schedule, [_title(field) for field in FIELDS])
    totals = dict.fromkeys(AMOUNTS, Decimal(0))
    verified_count = 0

    with localcontext() as context:
        # Cover the span between Excel's smallest and largest values before checking the sum.
        context.prec = 640
        for row, item in enumerate(items, 2):
            for column, field in enumerate(FIELDS, 1):
                value = _value(item, field)
                cell = schedule.cell(row, column, value)
                if isinstance(value, str):
                    # Apply the string type even for formula-shaped text and Excel error tokens.
                    cell.data_type = "s"
                elif isinstance(value, Decimal):
                    _write_numeric(cell, value)
                    if field in AMOUNTS:
                        totals[field] += value
                        _currency(cell, value)
                elif field == "receipt_verified" and value:
                    verified_count += 1
    schedule.auto_filter.ref = schedule.dimensions

    _header(summary, ["Metric", "Value"])
    summary.append(["Assets", len(items)])
    summary.append(["Receipt-Backed Assets", verified_count])
    for field, label in AMOUNTS.items():
        value = _numeric(totals[field], label)
        summary.append([label])
        cell = summary.cell(summary.max_row, 2)
        _write_numeric(cell, value)
        _currency(cell, value)
    summary.column_dimensions["A"].width = 30
    summary.column_dimensions["B"].width = 18

    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    # Publish only after the writer has produced a complete workbook.
    with NamedTemporaryFile(dir=output_path.parent, suffix=".xlsx", delete=False) as scratch:
        temporary_path = Path(scratch.name)
    try:
        workbook.save(temporary_path)
        temporary_path.replace(output_path)
    finally:
        temporary_path.unlink(missing_ok=True)
        workbook.close()


def export_inventory_database_xlsx(db_path, output_path):
    """Export saved active assets without initializing or migrating the database."""
    source = Path(db_path).resolve()
    destination = Path(output_path)
    if destination.suffix.lower() != ".xlsx":
        raise ValueError("the output path must end in .xlsx")
    if source == destination.resolve():
        raise ValueError("the workbook path must differ from the inventory database")
    with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as connection:
        connection.row_factory = sqlite3.Row
        rows = [dict(row) for row in connection.execute("SELECT * FROM items ORDER BY id")]
    export_inventory_xlsx([row for row in rows if row.get("review_status") != "archived"], destination)
