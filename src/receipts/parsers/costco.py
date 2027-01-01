import re
from typing import Optional

from .base import BaseReceiptParser, ParsedItem, ParsedReceipt


_HEADER = re.compile(r"^\s*(?:Your )?Costco(?:\.com| Wholesale)?(?:\s+Order\b|[ \t]*(?:\r?\n|$))", re.I)
_ORDER = re.compile(
    r"\bOrder\s*(?:#|Number|No\.?)(?:\s*:)?\s*"
    r"(?=[A-Z0-9-]*\d)([A-Z0-9]+(?:-[A-Z0-9]+)*)(?![\w-])",
    re.I,
)
_ITEM = re.compile(r"^([^\n]+)\nItem\s*(?:#|Number|No\.?)(?:\s*:)?\s*(\d+)\b", re.I | re.M)
_SUMMARY_LABEL = r"Subtotal|Shipping|(?:Sales )?Tax|(?:(?:Order|Grand) )?Total"
_SUMMARY = re.compile(rf"^(?:{_SUMMARY_LABEL})\b", re.I | re.M)
_LABEL = re.compile(
    r"^(?:(?:Order|Item)\s*(?:#|Number\b|No\b)|"
    rf"(?:Qty\.?|Quantity|(?:(?:Unit|Your|Original|List) )?Price|{_SUMMARY_LABEL})\s*(?:[:$\d]|$))",
    re.I,
)
# Fields can start a line or follow another numeric field, but not "Original" or "List".
_FIELD_START = r"(?:^|(?<=\d)[ \t]+)"
_QUANTITY = re.compile(_FIELD_START + r"(?:Qty\.?|Quantity)(?:\s*:)?\s*(\d+)\b", re.I | re.M)
_AMOUNT = r"(?:\s*:)?\s*\$?(\d[\d,]*\.\d{2})\b"
_PRICE = re.compile(_FIELD_START + r"(?:(?:Unit|Your) )?Price" + _AMOUNT, re.I | re.M)
_ORDER_TOTAL = re.compile(r"^(?:Order|Grand) Total" + _AMOUNT, re.I | re.M)
_TOTAL = re.compile(r"^Total" + _AMOUNT, re.I | re.M)


class CostcoReceiptParser(BaseReceiptParser):
    """Parse Costco order confirmations with item numbers below product names."""

    @staticmethod
    def matches_header(subject: str, body: str) -> bool:
        return bool(_HEADER.match(subject) or _HEADER.match(body))

    def can_parse(self, sender: str, subject: str, body: str) -> bool:
        if sender.strip():
            return bool(re.search(r"\bcostco\b", sender, re.I))
        return self.matches_header(subject, body)

    def parse(self, message_id: str, date: str, sender: str, subject: str, body: str) -> Optional[ParsedReceipt]:
        text = "\n".join(line.strip() for line in body.splitlines() if line.strip())
        order = _ORDER.search(text) or _ORDER.search(subject)
        if not order:
            return None

        # Keep each product's fields together even when HTML cells become separate lines.
        products = list(_ITEM.finditer(text))
        items = []
        for index, product in enumerate(products):
            name = product.group(1)
            if _LABEL.match(name) or _HEADER.match(name) or name == order.group(1):
                continue
            end = products[index + 1].start() if index + 1 < len(products) else len(text)
            summary = _SUMMARY.search(text, product.end(), end)
            if summary:
                end = summary.start()
            details = text[product.end():end].strip()
            quantity = _QUANTITY.search(details)
            price = _PRICE.search(details)
            items.append(ParsedItem(
                name=name,
                sku=product.group(2),
                quantity=int(quantity.group(1)) if quantity else 1,
                price_usd=float(price.group(1).replace(",", "")) if price else 0.0,
            ))

        if not items:
            return None

        totals = _ORDER_TOTAL.findall(text) or _TOTAL.findall(text)
        return ParsedReceipt(
            merchant="Costco",
            order_number=order.group(1),
            purchase_date=date[:10],
            total_usd=float(totals[-1].replace(",", "")) if totals else 0.0,
            items=items,
            source_message_id=message_id,
            notes="Parsed via CostcoReceiptParser",
        )
