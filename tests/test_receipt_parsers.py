"""
Unit tests for Merchant Receipt Parsers: Amazon, Micro Center,
Best Buy, Direct OEM, and Specialty Bike Shops.
"""

import pytest
from src.receipts.parsers.amazon import AmazonReceiptParser
from src.receipts.parsers.microcenter import MicroCenterReceiptParser
from src.receipts.parsers.bestbuy import BestBuyReceiptParser
from src.receipts.parsers.direct_oem import DirectOEMReceiptParser
from src.receipts.parsers.bike_shops import BikeShopReceiptParser
from src.receipts.parser_registry import ReceiptParserRegistry, normalize_merchant, parse_receipt_text


def test_amazon_parser():
    parser = AmazonReceiptParser()
    sender = "auto-confirm@amazon.com"
    subject = "Your Amazon.com order of Dell UltraSharp 4K"
    body = """
    Order #: 112-9842109-8472911
    Order Date: August 10, 2023

    Item(s) Ordered:
    1 of: Dell UltraSharp 27 4K USB-C Hub Monitor (U2723QE)
    Price: $579.99

    Grand Total: $616.24
    """
    assert parser.can_parse(sender, subject, body) is True
    receipt = parser.parse("msg-amz-01", "2023-08-10", sender, subject, body)
    assert receipt is not None
    assert receipt.merchant == "Amazon.com"
    assert receipt.order_number == "112-9842109-8472911"
    assert len(receipt.items) == 1
    assert "Dell UltraSharp" in receipt.items[0].name
    assert receipt.items[0].price_usd == 579.99


def test_microcenter_parser():
    parser = MicroCenterReceiptParser()
    sender = "e-receipt@microcenter.com"
    subject = "Micro Center eReceipt"
    body = """
    Store: #055 Metro Micro Center
    Order Number: MC-892410-ORD
    Purchase Date: 2023-11-15

    ITEMS PURCHASED:
    1. NVIDIA GEFORCE RTX 4090 FOUNDERS EDITION 24GB GDDR6X
       SKU: 489218
       Serial Number: SN-RTX4090-FE-2024-8842
       Price: $1,599.99

    TOTAL: $1,699.98
    """
    assert parser.can_parse(sender, subject, body) is True
    receipt = parser.parse("msg-mc-01", "2023-11-15", sender, subject, body)
    assert receipt is not None
    assert receipt.merchant == "Micro Center"
    assert receipt.order_number == "MC-892410-ORD"
    assert len(receipt.items) == 1
    assert "RTX 4090" in receipt.items[0].name
    assert receipt.items[0].serial_number == "SN-RTX4090-FE-2024-8842"
    assert receipt.items[0].price_usd == 1599.99


def test_bike_shop_parser():
    parser = BikeShopReceiptParser()
    sender = "orders@wheelworks.com"
    subject = "Wheelworks Cycling Pro Shop Invoice"
    body = """
    Invoice Number: WW-2023-4921
    Date: April 20, 2023

    Item: Specialized Tarmac SL7 Expert Di2 Road Bicycle
    Frame Serial Number: WSBC604291884T
    Unit Price: $6,500.00
    Total Paid: $6,906.25
    """
    assert parser.can_parse(sender, subject, body) is True
    receipt = parser.parse("msg-ww-01", "2023-04-20", sender, subject, body)
    assert receipt is not None
    assert receipt.merchant == "Wheelworks Cycling"
    assert receipt.order_number == "WW-2023-4921"
    assert len(receipt.items) == 1
    assert "Specialized Tarmac" in receipt.items[0].name
    assert receipt.items[0].serial_number == "WSBC604291884T"
    assert receipt.items[0].price_usd == 6500.00


def test_parse_receipt_text_convenience():
    raw_text = """
    Store: #055 Metro Micro Center
    Order Number: MC-990011
    Purchase Date: 2024-02-01
    1. Intel Core i9-14900K Processor
       SKU: 618291
       Price: $549.99
    TOTAL: $549.99
    """
    receipt = parse_receipt_text(raw_text)
    assert receipt is not None
    assert receipt.merchant == "Micro Center"
    assert len(receipt.items) == 1
    assert "Core i9-14900K" in receipt.items[0].name


def test_newegg_html_order_with_subject_number():
    body = """
    <h2>Order details</h2>
    <div>Example Graphics Card</div>
    <div>Item #: TEST-GPU-1</div><div>S/N: SAMPLE-CARD</div>
    <div>Qty: 1</div><div>Unit Price: $1,249.00</div>
    <div>Subtotal: $1,249.00</div><div>Grand Total: $1,310.00</div>
    """
    receipt = parse_receipt_text(
        body, sender="Newegg.com Orders <example@shop.invalid>", subject="Order # DEMO-01 confirmed",
        date="2025-04-02T12:00:00", message_id="example-email"
    )
    assert receipt.merchant == "Newegg"
    assert receipt.order_number == "DEMO-01"
    assert receipt.source_message_id == "example-email"
    assert receipt.purchase_date == "2025-04-02"
    assert receipt.total_usd == 1310.00
    assert len(receipt.items) == 1
    item = receipt.items[0]
    assert (item.name, item.sku, item.serial_number) == ("Example Graphics Card", "TEST-GPU-1", "SAMPLE-CARD")
    assert item.price_usd == 1249.00


@pytest.mark.parametrize("label", ["Item #:", "Item #", "SKU"])
def test_newegg_order_with_labels_and_values_in_separate_cells(label):
    body = f"""
    <table>
      <tr><td>Newegg</td></tr>
      <tr><td>Order #:</td><td>DEMO-04</td></tr>
      <tr><td>Example Cable</td></tr>
      <tr><td>{label}</td><td>SKU-GREEN</td></tr>
      <tr><td>Qty:</td><td>2</td><td>Unit Price:</td><td>$12.00</td></tr>
      <tr><td>Serial Number:</td><td>SAMPLE-GREEN</td></tr>
      <tr><td>Total:</td><td>$24.00</td></tr>
    </table>
    """
    receipt = parse_receipt_text(body)
    assert (receipt.order_number, receipt.total_usd) == ("DEMO-04", 24.00)
    cable, = receipt.items
    assert (cable.name, cable.sku, cable.serial_number) == ("Example Cable", "SKU-GREEN", "SAMPLE-GREEN")
    assert (cable.quantity, cable.price_usd) == (2, 12.00)


def test_newegg_split_item_name_without_sku_starts_a_new_item():
    body = """
    <table>
      <tr><td>Newegg Order # DEMO-06</td></tr>
      <tr><td>Item: NVIDIA GeForce Example Card</td></tr>
      <tr><td>S/N:</td><td></td></tr>
      <tr><td>SKU</td><td>TEST-GPU-2</td></tr>
      <tr><td>Unit Price:</td><td>$100.00</td></tr>
      <tr><td>Item:</td><td>Example Display</td></tr>
      <tr><td>Serial Number:</td><td>SAMPLE-DISPLAY</td></tr>
      <tr><td>Price:</td><td>$50.00</td></tr>
    </table>
    """
    receipt = parse_receipt_text(body)
    assert receipt.merchant == "Newegg"
    card, display = receipt.items
    assert (card.name, card.sku, card.serial_number) == ("NVIDIA GeForce Example Card", "TEST-GPU-2", None)
    assert (display.name, display.sku, display.serial_number) == ("Example Display", None, "SAMPLE-DISPLAY")
    assert (card.price_usd, display.price_usd) == (100.0, 50.0)


def test_newegg_text_order_keeps_details_with_each_item():
    body = """
    NEWEGG.COM
    Sales Order Number: DEMO-02

    Item: NVIDIA Example Card
    SKU: TEST-GPU-2
    Unit Price: $100.00
    Quantity: 2

    Item: Example Display
    Item #: TEST-SCREEN
    Serial Number: SAMPLE-DISPLAY
    Price: $50.00

    Shipping: $5.00
    Order Total: $255.00
    """
    receipt = parse_receipt_text(body)
    assert receipt.merchant == "Newegg"
    assert receipt.order_number == "DEMO-02"
    assert receipt.total_usd == 255.00
    card, display = receipt.items
    assert (card.name, card.quantity, card.price_usd) == ("NVIDIA Example Card", 2, 100.00)
    assert (card.sku, card.serial_number) == ("TEST-GPU-2", None)
    assert (display.name, display.quantity, display.price_usd) == ("Example Display", 1, 50.00)
    assert (display.sku, display.serial_number) == ("TEST-SCREEN", "SAMPLE-DISPLAY")


@pytest.mark.parametrize("sku_position", [1, 2, 3])
def test_newegg_split_detail_before_sku_is_not_a_product(sku_position):
    details = ["Qty:\n2", "Serial Number:\nSAMPLE-X", "Price:\n$22.00"]
    details.insert(sku_position, "SKU: TEST-ITEM")
    body = "\n".join(["Newegg Order # DEMO-07", "Item: Sample Device", *details])
    item, = parse_receipt_text(body).items
    assert (item.name, item.sku, item.serial_number) == ("Sample Device", "TEST-ITEM", "SAMPLE-X")
    assert (item.quantity, item.price_usd) == (2, 22.0)


@pytest.mark.parametrize("first", ["Cable\nItem #: TEST-CABLE", "Item: Cable"])
@pytest.mark.parametrize("second", ["Adapter", "Item:\nAdapter"])
def test_newegg_blank_serial_does_not_consume_the_next_product(first, second):
    body = f"""
    Newegg Order # DEMO-05
    {first}
    Price: $12.00
    S/N:
    {second}
    Item #: TEST-ADAPTER
    Price: $5.00
    """
    cable, adapter = parse_receipt_text(body).items
    assert cable.serial_number is None
    assert (adapter.name, adapter.sku) == ("Adapter", "TEST-ADAPTER")


@pytest.mark.parametrize("pricing", ["Qty: 2   Unit Price: $12.45", "Qty: 2   Price: $12.45", "Quantity: 2\n$12.45"])
def test_newegg_compact_pricing_with_empty_serial(pricing):
    body = f"Newegg\nOrder #: DEMO-03\nItem: Example Cable\nSKU: TEST-CABLE\nS/N:\n{pricing}\nTotal: $24.90"
    receipt = parse_receipt_text(body)
    assert receipt.order_number == "DEMO-03"
    cable, = receipt.items
    assert cable.quantity == 2
    assert cable.price_usd == 12.45
    assert cable.serial_number is None


@pytest.mark.parametrize("label", ["Price", "Total"])
def test_newegg_empty_serial_before_colonless_amount(label):
    price = "<td>Price: $8.00</td>" if label == "Total" else ""
    total = "<td>Total: $8.00</td>" if label == "Price" else ""
    body = f"""
    <table>
      <tr><td>Newegg Order # DEMO-08</td></tr>
      <tr><td>Item: Cable</td>{price}<td>S/N:</td><td></td>
          <td>{label}</td><td>$8.00</td>{total}</tr>
    </table>
    """
    receipt = parse_receipt_text(body)
    cable, = receipt.items
    assert (receipt.merchant, receipt.order_number, cable.name) == ("Newegg", "DEMO-08", "Cable")
    assert (cable.serial_number, cable.price_usd, receipt.total_usd) == (None, 8.0, 8.0)


def test_newegg_forwarded_order_takes_precedence_over_manufacturer():
    body = "Newegg Order # DEMO-09\nItem: NVIDIA GeForce Example Card\nPrice: $99.00"
    receipt = ReceiptParserRegistry().parse_email(
        "example", "2025-04-01", "Forwarder <sender@example.invalid>", "Fwd: Order", body
    )
    assert receipt.merchant == "Newegg"
    assert receipt.order_number == "DEMO-09"


@pytest.mark.parametrize("prefix", ["", "Item:\n"])
def test_newegg_aspect_ratio_in_product_name(prefix):
    body = f'Newegg Order # DEMO-10\n{prefix}27" 16:9 4K Monitor\nSKU: TEST-SCREEN\nPrice: $89.99'
    monitor, = parse_receipt_text(body).items
    assert monitor.name == '27" 16:9 4K Monitor'


@pytest.mark.parametrize("field", ["Price:$8.00\nQty:2", "Qty:2\nPrice:$8.00"])
def test_newegg_compact_fields_before_sku_are_not_titles(field):
    body = f"Newegg Order # DEMO-12\nItem: Cable\n{field}\nSKU: TEST-CABLE"
    cable, = parse_receipt_text(body).items
    assert (cable.name, cable.quantity, cable.price_usd, cable.sku) == ("Cable", 2, 8.0, "TEST-CABLE")


def test_newegg_split_order_number_and_inline_serial_without_colons():
    body = """
    <table>
      <tr><td>Newegg</td><td>Order Number</td><td>DEMO-11</td></tr>
      <tr><td>Item: Cable</td><td>Serial # SAMPLE-X</td><td>Price: $8.00</td></tr>
    </table>
    """
    receipt = parse_receipt_text(body)
    assert receipt.order_number == "DEMO-11"
    cable, = receipt.items
    assert cable.serial_number == "SAMPLE-X"


def test_newegg_alias_and_unrelated_mail():
    assert normalize_merchant("NEWEGG.com Store") == "Newegg"
    assert parse_receipt_text("Newegg weekly deals", subject="Weekly newsletter") is None


@pytest.mark.parametrize("sender", ["", "Forwarder <example@forward.invalid>"])
def test_newegg_forwarded_subject_can_identify_a_receipt(sender):
    receipt = parse_receipt_text(
        "Order # DEMO-13\nItem: NVIDIA GeForce Example\nPrice:$12.00",
        sender=sender, subject="Fwd: Your Newegg order",
    )
    assert (receipt.merchant, receipt.order_number) == ("Newegg", "DEMO-13")


@pytest.mark.parametrize("sender, merchant", [
    ("NVIDIA Online Store <orders@nvidia.com>", "NVIDIA"),
    ("B&H Photo <orders@example.invalid>", "B&H Photo"),
])
def test_newegg_price_comparison_does_not_override_sender(sender, merchant):
    receipt = parse_receipt_text(
        "Order Number: 123\nItem: Cable\nPrice: $4.00\nPrice matched against Newegg",
        sender=sender,
    )
    assert receipt.merchant == merchant


def test_newegg_hidden_html_is_not_a_merchant_hint():
    receipt = parse_receipt_text("""
        <head><style>.newegg {}</style></head>
        <div>Order # DEMO-14</div><div>Item: Cable</div><div>Price: $4.00</div>
        <!-- Newegg --><a href="/compare/newegg">Compare</a>
    """)
    assert receipt.merchant != "Newegg"


@pytest.mark.parametrize("detail", ["Sold by: Newegg", "Condition: New", "Model: TEST", "In stock"])
def test_newegg_detail_before_sku_preserves_the_product(detail):
    receipt = parse_receipt_text(
        f"Newegg Order # DEMO-15\nItem: Example Monitor\n{detail}\nSKU: TEST-M\nPrice: $75.00"
    )
    item, = receipt.items
    assert (item.name, item.sku, item.price_usd) == ("Example Monitor", "TEST-M", 75.0)


def test_newegg_ends_the_last_product_before_summary_and_recommendations():
    receipt = parse_receipt_text("""
        Newegg Order # DEMO-16
        Item: Cable
        Price:$8.00
        Total Quantity: 5
        Order Total: $8.00
        Have your Serial Number: ready for returns
        Item Number required for returns.
        Recommended for you:
        Item: Protection Plan
        Price: $19.99
    """)
    item, = receipt.items
    assert (item.name, item.quantity, item.serial_number, item.sku) == ("Cable", 1, None, None)


@pytest.mark.parametrize("label", ["Order Total", "Grand Total"])
def test_newegg_prefers_the_order_total_over_item_totals(label):
    receipt = parse_receipt_text(f"""
        Newegg Order # DEMO-17
        Item: Cable
        Qty:2 Price:$8.00
        Total: $16.00
        Item: Adapter
        Price: $10.00
        Subtotal: $26.00    {label}: $28.00
    """)
    assert [item.name for item in receipt.items] == ["Cable", "Adapter"]
    assert receipt.total_usd == 28.00


def test_newegg_does_not_take_a_price_from_footer_text():
    receipt = parse_receipt_text("""
        Newegg Order # DEMO-18
        Item: Cable
        Price: $8.00
        Item: Unpriced adapter
        Shipping: $0.00
        Promo Protection Plan Unit Price: $19.99
    """)
    assert [item.name for item in receipt.items] == ["Cable"]


def test_newegg_split_price_before_sku_preserves_the_next_product():
    receipt = parse_receipt_text("""
        Newegg Order # DEMO-19
        Item: Cable
        Price:
        $5.00
        SKU: TEST-C
        Adapter
        SKU: TEST-A
        Price: $6.00
        Total: $11.00
        Item: Extended Protection Plan
        Price: $2.00
    """)
    assert [(item.name, item.sku) for item in receipt.items] == [("Cable", "TEST-C"), ("Adapter", "TEST-A")]


def test_newegg_accepts_optional_colons_and_padded_cells():
    receipt = parse_receipt_text(
        "Item: Cable\nSKU   :   QTY-4\nSerial #   SERIAL-X\nQty   2   Price   $3.50\nTotal   $7.00",
        sender="Newegg", subject="Order #   DEMO-20",
    )
    item, = receipt.items
    assert (receipt.order_number, receipt.total_usd) == ("DEMO-20", 7.0)
    assert (item.sku, item.serial_number, item.quantity, item.price_usd) == ("QTY-4", "SERIAL-X", 2, 3.5)


@pytest.mark.parametrize("row", ["SKU: TEST-B   Qty: 2\nPrice: $4.00", "SKU: TEST-B\nUnit Price: $4.00   Qty: 2"])
def test_newegg_forwarded_receipt_with_inline_quantity(row):
    receipt = parse_receipt_text(
        f"View in browser\nNewegg Order # DEMO-21\nItem:\nShipping Labels\nShipping Method: Ground\n{row}",
        sender="Forwarder", subject="Fwd: Order confirmation",
    )
    item, = receipt.items
    assert (item.name, item.sku, item.price_usd, item.quantity) == ("Shipping Labels", "TEST-B", 4.00, 2)
