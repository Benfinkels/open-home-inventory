"""
Unit tests for Storage and Exporter Subsystems: SQLite database CRUD,
insurance CSV format generation, and executive markdown appraisal reports.
"""

from decimal import Decimal
import os
import sqlite3
import sys

from openpyxl import load_workbook
import pytest
from src.cli import main
from src.storage.database import InventoryDatabase
from src.storage.csv_exporter import export_inventory_csv
from src.storage.markdown_exporter import export_inventory_markdown
from src.storage.xlsx_exporter import export_inventory_xlsx
from src.reconciliation.appraisal import PortfolioAuditStats


def test_sqlite_inventory_crud(tmp_path):
    db_file = tmp_path / "test_inventory.db"
    db = InventoryDatabase(str(db_file))

    item = {
        "item_name": "Studio Display 27-inch 5K",
        "category": "Electronics & Computers",
        "brand": "Apple",
        "model_or_identifiers": "MK0U3LL/A",
        "condition": "Excellent",
        "estimated_replacement_value_usd": 1599.00,
        "receipt_verified": True,
        "purchase_price_usd": 1599.00,
        "purchase_date": "2023-05-12",
        "merchant": "Apple Store",
        "order_number": "W918274610",
        "serial_number": "C02XYZ123ABC",
        "receipt_evidence": "Apple Store Order #W918274610",
        "source_image": "apple_display.jpg",
        "description": "5K Retina studio monitor"
    }

    item_id = db.save_item(item)
    assert item_id > 0

    items = db.get_all_items()
    assert len(items) == 1
    assert items[0]["item_name"] == "Studio Display 27-inch 5K"
    assert items[0]["receipt_verified"] == 1
    assert items[0]["serial_number"] == "C02XYZ123ABC"


def test_exporters(tmp_path):
    items = [
        {
            "item_name": "Aeron Chair Size B",
            "category": "Office & Furniture",
            "brand": "Herman Miller",
            "model_or_identifiers": "Aeron-B-Graphite",
            "condition": "Excellent",
            "estimated_replacement_value_usd": 1250.00,
            "receipt_verified": True,
            "purchase_price_usd": 1195.00,
            "purchase_date": "2023-03-10",
            "merchant": "Design Within Reach",
            "order_number": "DWR-88412",
            "serial_number": "HM-AERON-88412-B",
            "receipt_evidence": "DWR Order #DWR-88412",
            "source_image": "office_chair.jpg",
            "description": "Ergonomic mesh workstation chair"
        }
    ]

    csv_path = tmp_path / "test_schedule.csv"
    export_inventory_csv(items, str(csv_path))
    assert os.path.exists(csv_path)

    with open(csv_path, "r", encoding="utf-8") as f:
        csv_content = f.read()
    assert "Aeron Chair Size B" in csv_content
    assert "HM-AERON-88412-B" in csv_content
    assert "TRUE" in csv_content

    md_path = tmp_path / "test_report.md"
    stats = PortfolioAuditStats(
        total_items=1,
        total_replacement_value_usd=1250.00,
        verified_items_count=1,
        verified_valuation_usd=1250.00,
        verification_percentage=100.0,
        categories={"Office & Furniture": {"count": 1, "value": 1250.00, "verified_count": 1, "verified_val": 1250.00}}
    )
    export_inventory_markdown(items, stats, str(md_path))
    assert os.path.exists(md_path)

    with open(md_path, "r", encoding="utf-8") as f:
        md_content = f.read()
    assert "Executive Portfolio Summary" in md_content
    assert "Aeron Chair Size B" in md_content
    assert "$1,250.00 USD" in md_content


def test_xlsx_inventory_snapshot_preserves_fields_and_totals(tmp_path):
    items = [
        {
            "id": 71,
            "item_name": "=1+1",
            "category": "Workshop",
            "quantity": 2,
            "estimated_replacement_value_usd": Decimal("64.125"),
            "estimated_acv_usd": 7.25,
            "receipt_verified": True,
            "purchase_price_usd": 0,
            "order_number": "00012345678901234567",
            "serial_number": "000042",
            "description": "#N/A",
        },
        {
            "id": 72,
            "item_name": "Fixture cabinet",
            "quantity": 1,
            "estimated_replacement_value_usd": 17.35,
            "estimated_acv_usd": 4.75,
            "receipt_verified": False,
            "purchase_price_usd": None,
            "purchase_date": "2026-01-08",
            "serial_number": "000043",
        },
        {"id": 73, "item_name": "Unvalued fixture", "estimated_replacement_value_usd": ""},
    ]
    path = tmp_path / "schedule.xlsx"
    export_inventory_xlsx(items, path)
    with open(path, "rb") as st:
        book = load_workbook(st)
    try:
        assert book.sheetnames == ["Summary", "Asset Schedule"]
        schedule = book["Asset Schedule"]
        headers = {cell.value: cell.column for cell in schedule[1]}

        def cell(row, key):
            return schedule.cell(row, headers[key])

        assert [cell(row, "Asset ID").value for row in (2, 3, 4)] == ["71", "72", "73"]
        for key, value in {
            "Item Name": "=1+1",
            "Description": "#N/A",
            "Order Number": "00012345678901234567",
            "Serial Number": "000042",
        }.items():
            assert (cell(2, key).value, cell(2, key).data_type) == (value, "s")
        assert cell(2, "Quantity").value == 2
        assert cell(2, "Receipt Verified").value is True
        assert cell(3, "Receipt Verified").value is False
        assert cell(4, "Receipt Verified").value is None
        assert cell(3, "Purchase Date").value == "2026-01-08"
        assert cell(2, "Purchase Price (USD)").value == 0
        assert cell(3, "Purchase Price (USD)").value is None
        assert cell(4, "Replacement Value (USD)").value is None
        rate = cell(2, "Replacement Value (USD)")
        assert rate.value == 64.125 and rate.data_type == "n" and rate.number_format.endswith(".000")
        summary = dict(list(book["Summary"].values)[1:])
        assert summary == {
            "Assets": 3,
            "Receipt-Backed Assets": 1,
            "Replacement Value (USD)": 81.475,
            "Actual Cash Value (USD)": 12.0,
            "Purchase Price (USD)": 0,
        }
        for key in ("Replacement Value (USD)", "Actual Cash Value (USD)", "Purchase Price (USD)"):
            assert Decimal(str(summary[key])) == sum(
                Decimal(str(cell(row, key).value)) for row in (2, 3, 4) if cell(row, key).value is not None
            )
    finally:
        book.close()


def test_xlsx_empty_inventory_and_invalid_text(tmp_path):
    path = tmp_path / "schedule.xlsx"
    export_inventory_xlsx([], path)
    book = load_workbook(path)
    try:
        assert book["Asset Schedule"].max_row == 1
        assert all(value == 0 for _, value in list(book["Summary"].values)[1:])
    finally:
        book.close()
    original = path.read_bytes()
    with pytest.raises(ValueError, match="32,767-character"):
        export_inventory_xlsx([{"serial_number": "0" * 32768}], path)
    with pytest.raises(ValueError, match="numeric precision"):
        export_inventory_xlsx([{"purchase_price_usd": Decimal("1.234567890123456")}], path)
    assert path.read_bytes() == original


def test_cli_xlsx_exports_active_items_from_read_only_snapshot(tmp_path, monkeypatch):
    source = tmp_path / "old inventory.db"
    # The export should read a legacy DB without attempting to add missing columns or tables.
    with sqlite3.connect(source) as conn:
        conn.execute("CREATE TABLE items (id INTEGER PRIMARY KEY, item_name TEXT, review_status TEXT)")
        conn.executemany("INSERT INTO items VALUES (?, ?, ?)", [
            (1, "Active fixture", None),
            (2, "Archived fixture", "archived"),
        ])
    snapshot = source.read_bytes()
    output = tmp_path / "out" / "schedule.xlsx"
    monkeypatch.setattr(sys, "argv", [
        "inventory-ai", "export", "--format", "xlsx", "--db-path", str(source), "--output", str(output),
    ])
    main()
    assert source.read_bytes() == snapshot
    assert set(output.parent.iterdir()) == {output}
    book = load_workbook(output)
    try:
        assert len(list(book["Asset Schedule"].values)) == 2
        assert book["Asset Schedule"]["A2"].value == "1"
        assert book["Asset Schedule"]["B2"].value == "Active fixture"
    finally:
        book.close()


def test_cli_xlsx_does_not_create_a_missing_database(tmp_path, monkeypatch):
    source = tmp_path / "absent.db"
    output = tmp_path / "schedule.xlsx"
    monkeypatch.setattr(sys, "argv", [
        "inventory-ai", "export", "--db-path", str(source), "--output", str(output),
    ])
    with pytest.raises(SystemExit) as error:
        main()
    assert error.value.code == 2
    assert not source.exists()
    assert not output.exists()


@pytest.mark.parametrize(
    ("has_config", "explicit", "expected_name"),
    [
        (True, False, "Configured fixture"),
        (True, True, "Default-location fixture"),
        (False, False, "Default-location fixture"),
    ],
)
def test_cli_xlsx_resolves_inventory_path(tmp_path, monkeypatch, has_config, explicit, expected_name):
    monkeypatch.chdir(tmp_path)
    default = tmp_path / "data" / "inventory.db"
    configured = tmp_path / "configured" / "inventory.db"
    for path, name in ((default, "Default-location fixture"), (configured, "Configured fixture")):
        db = InventoryDatabase(str(path))
        db.save_item({"item_name": name, "estimated_replacement_value_usd": 12.125})
    if has_config:
        config = tmp_path / "config"
        config.mkdir()
        (config / "default_config.yaml").write_text("storage:\n  db_path: ./configured/inventory.db\n", encoding="utf-8")

    baseline = {path: path.read_bytes() for path in (default, configured)}
    output = tmp_path / "schedule.xlsx"
    args = ["inventory-ai", "export", "--output", str(output)]
    if explicit:
        args.extend(["--db-path", str(default)])
    monkeypatch.setattr(sys, "argv", args)
    main()

    book = load_workbook(output, read_only=True)
    try:
        assert book["Asset Schedule"]["B2"].value == expected_name
        assert book["Summary"]["B4"].value == 12.125
    finally:
        book.close()
    assert {path: path.read_bytes() for path in baseline} == baseline
