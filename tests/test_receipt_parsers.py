"""
Unit tests for Merchant Receipt Parsers: Amazon, Micro Center,
Best Buy, Direct OEM, and Specialty Bike Shops.
"""

import pytest
from src.receipts.parsers.amazon import AmazonReceiptParser
from src.receipts.parsers.costco import CostcoReceiptParser
from src.receipts.parsers.microcenter import MicroCenterReceiptParser
from src.receipts.parsers.bestbuy import BestBuyReceiptParser
from src.receipts.parsers.direct_oem import DirectOEMReceiptParser
from src.receipts.parsers.bike_shops import BikeShopReceiptParser
from src.receipts.parser_registry import parse_receipt_text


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


def test_costco_order_preserves_item_numbers_and_unit_prices():
    receipt = parse_receipt_text("""
    Costco.com Order Confirmation
    Order Number: TEST-90421
    Apple test display
    Item # 0042001
    Quantity: 2
    Original Price: $1,199.00
    Your Price: $1,020.00
    Total: $2,040.00
    Desk lamp
    Item Number: 750003
    Qty: 1
    Unit Price: $35.50
    Subtotal: $2,075.50
    Tax: $100.00
    Order Total: $2,175.50
    """, date="2025-01-07T10:00:00", message_id="synthetic-costco")

    assert receipt.merchant == "Costco"
    assert receipt.order_number == "TEST-90421"
    assert receipt.total_usd == 2175.50
    assert receipt.purchase_date == "2025-01-07"
    assert receipt.source_message_id == "synthetic-costco"
    assert [(i.name, i.sku, i.quantity, i.price_usd) for i in receipt.items] == [
        ("Apple test display", "0042001", 2, 1020.00),
        ("Desk lamp", "750003", 1, 35.50),
    ]


def test_costco_order_with_split_table_cells():
    receipt = parse_receipt_text("""
    <table>
      <tr><td>Folding table</td><td>Item #</td><td>800009</td></tr>
      <tr><td>Qty</td><td>2</td><td>Unit Price</td><td>$45.00</td></tr>
      <tr><td>Total</td><td>$90.00</td></tr>
    </table>
    """, sender="Costco Wholesale", subject="Order # TEST-0042")

    assert receipt.order_number == "TEST-0042"
    assert receipt.total_usd == 90.00
    assert len(receipt.items) == 1
    item = receipt.items[0]
    assert (item.name, item.sku, item.quantity, item.price_usd) == ("Folding table", "800009", 2, 45.00)


def test_costco_html_without_sender():
    receipt = parse_receipt_text("""
    <div>Costco Wholesale</div>
    <div>Thank you for your purchase!</div>
    <div>Order Number: TEST-0008</div>
    <div>Apple test display</div><div>Item # 005204</div>
    <div>Price: $35.00</div><div>Order Total: $35.00</div>
    """)
    assert receipt.order_number == "TEST-0008"
    assert receipt.merchant == "Costco"
    assert receipt.items[0].name == "Apple test display"


def test_costco_parser_stops_at_summary_and_prefers_final_grand_total():
    parser = CostcoReceiptParser()
    body = """
    Order # TEST-0012
    Lamp
    Item # 001230
    Total Quantity: 5
    Shipping Price: $9.99
    Order Total: $39.99
    Grand Total: $49.99
    Total: $9.99
    Qty: 8
    Price: $7.00
    """
    receipt = parser.parse("msg-test", "2025-01-07", "Costco", "", body)
    assert receipt.notes == "Parsed via CostcoReceiptParser"
    assert receipt.total_usd == 49.99
    assert [(i.name, i.quantity, i.price_usd) for i in receipt.items] == [("Lamp", 1, 0.0)]


def test_costco_product_names_can_start_with_summary_words():
    receipt = parse_receipt_text("""
    Costco Order # TEST-503
    Total Gym XLS
    Item # 001230
    Qty: 2  Unit Price: $24.99
    Shipping Labels
    Item # 001231 Qty: 3 Price: $4.99
    """)
    assert [(i.name, i.quantity, i.price_usd) for i in receipt.items] == [
        ("Total Gym XLS", 2, 24.99), ("Shipping Labels", 3, 4.99)
    ]


@pytest.mark.parametrize("number", ["-123", "123-", "TEST--123", "TEST", "123_"])
def test_costco_rejects_incomplete_order_numbers(number):
    body = f"Order #: {number}\nLamp\nItem # 001230"
    assert CostcoReceiptParser().parse("msg-test", "2025-01-07", "Costco", "", body) is None


def test_costco_item_needs_a_product_name():
    body = "Order Number: TEST-55555\nItem # 1234567\nPrice: $20.00\nItem # 7654321"
    assert CostcoReceiptParser().parse("msg-test", "2025-01-07", "Costco", "", body) is None


def test_costco_missing_price_does_not_borrow_from_next_item():
    receipt = parse_receipt_text("""
    Costco Order # TEST-0007
    Lamp shade
    Item # 001234
    Desk lamp
    Item # 001235
    Price: $24.00
    Order Total: $24.00
    """)
    assert [(i.name, i.price_usd) for i in receipt.items] == [("Lamp shade", 0.0), ("Desk lamp", 24.00)]


def test_costco_mention_does_not_change_amazon_order():
    receipt = parse_receipt_text("""
    Amazon Order
    1 of: Costco guidebook
    Order Total: $18.50
    """)
    assert receipt.merchant == "Amazon"
    assert receipt.items[0].name == "Costco guidebook"


def test_costco_reference_does_not_override_an_explicit_sender():
    sender = "Amazon.com"
    body = "Replaces item from Costco order\nOrder Number: TEST-12\nLamp\nItem # 001230"
    parser = CostcoReceiptParser()
    assert parser.can_parse("Costco Wholesale", "", body)
    assert parser.can_parse("", "Costco.com order confirmation", body)
    assert not parser.can_parse(sender, "Costco.com order confirmation", body)
    assert not parser.can_parse(sender, "", body)
    assert not parser.can_parse("", "", body)
    assert parse_receipt_text(body, sender=sender).merchant == "Amazon"


def test_costco_receipt_without_order_number_uses_fallback():
    receipt = parse_receipt_text("""
    Costco Wholesale
    Folding table
    Item # 800009
    Total: $45.00
    """)
    assert receipt.order_number.startswith("GEN-")
    assert receipt.merchant == "Costco"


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
