import re
from typing import Optional

from .base import BaseReceiptParser, ParsedItem, ParsedReceipt


_ORDER = re.compile(r"\bOrder\s*(?:#|Number|No\.?)\s*:?\s*([A-Z0-9-]*\d[A-Z0-9-]*)\b", re.I)
_ITEM = re.compile(r"^([^\n]+)\nItem\s*(?:#|Number|No\.?)\s*:?\s*(\d+)\b", re.I | re.M)
_QUANTITY = re.compile(r"\b(?:Qty\.?|Quantity)\s*:?\s*(\d+)\b", re.I)
_AMOUNT = r"\s*:?\s*\$?(\d[\d,]*\.\d{2})\b"
_PRICE = re.compile(r"\b(?:Unit )?Price" + _AMOUNT, re.I)
_TOTAL = re.compile(r"^(?:Order |Grand )?Total" + _AMOUNT, re.I | re.M)


class CostcoReceiptParser(BaseReceiptParser):
    """Parse Costco order confirmations with item numbers below product names."""

    def can_parse(self, sender: str, subject: str, body: str) -> bool:
        return bool(
            re.search(r"\bcostco\b", sender, re.I)
            or re.search(r"\bcostco(?:\.com| wholesale)?\s+order\b", subject + "\n" + body, re.I)
        )

    def parse(self, message_id: str, date: str, sender: str, subject: str, body: str) -> Optional[ParsedReceipt]:
        text = "\n".join(line.strip() for line in body.splitlines() if line.strip())
        order = _ORDER.search(text) or _ORDER.search(subject)
        if not order:
            return None

        # Keep each product's fields together even when HTML cells become separate lines.
        products = list(_ITEM.finditer(text))
        if not products:
            return None
        items = []
        for index, product in enumerate(products):
            end = products[index + 1].start() if index + 1 < len(products) else len(text)
            details = text[product.end():end]
            quantity = _QUANTITY.search(details)
            price = _PRICE.search(details)
            items.append(ParsedItem(
                name=product.group(1),
                sku=product.group(2),
                quantity=int(quantity.group(1)) if quantity else 1,
                price_usd=float(price.group(1).replace(",", "")) if price else 0.0,
            ))

        total = _TOTAL.search(text)
        return ParsedReceipt(
            merchant="Costco",
            order_number=order.group(1),
            purchase_date=date[:10],
            total_usd=float(total.group(1).replace(",", "")) if total else 0.0,
            items=items,
            source_message_id=message_id,
        )
