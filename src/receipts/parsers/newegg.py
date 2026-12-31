import re
from typing import Optional

from .base import BaseReceiptParser, ParsedItem, ParsedReceipt


_ORDER = re.compile(r"\border *(?:#|number\b|no\.) *:?\s*([\w-]+)", re.IGNORECASE)
_NAME_LABEL = re.compile(r"^(?:item(?: name)?|product(?: name)?|description): *", re.IGNORECASE)
_SKU_LABEL = re.compile(r"^(?:item *(?:#|number\b)|sku(?=[: ]|$))", re.IGNORECASE)
_SKU = re.compile(_SKU_LABEL.pattern + r" *:? *([\w.-]+)", re.IGNORECASE | re.MULTILINE)
_FIELD = re.compile(
    r"^(?:sku|item *(?:#|number)|s/n|serial(?: number| #)?|qty|quantity|(?:unit )?price|"
    r"(?:grand |order )?total|subtotal|shipping|tax)(?: *:|(?= |$))",
    re.IGNORECASE,
)
_AMOUNT = r"\$?(\d+(?:,\d{3})*\.\d{2})\b"
_TOTAL = re.compile(r"^(?:grand |order )?total *:?\s*" + _AMOUNT, re.IGNORECASE | re.MULTILINE)
_PRICE = re.compile(
    r"(?:^price *:?\s*|\bunit price *:?\s*|^(?:qty|quantity) *:? *\d+\s+(?:price *:?\s*|(?=\$)))"
    + _AMOUNT,
    re.IGNORECASE | re.MULTILINE,
)


def _fields(lines):
    # An empty cell disappears when stripping HTML. Never take the next
    # field label (even "Price" or "Total" without a colon) as its value.
    fields = []
    for line in lines:
        if fields and _FIELD.fullmatch(fields[-1]) and not (_FIELD.match(line) or _NAME_LABEL.match(line)):
            fields[-1] += " " + line
        else:
            fields.append(line)
    return "\n".join(fields)


def _item_starts(lines):
    starts = []
    for i, line in enumerate(lines):
        label = _NAME_LABEL.match(line)
        if label and label.end() < len(line):
            starts.append((i, line[label.end():]))
        elif i and _NAME_LABEL.fullmatch(lines[i - 1]):
            starts.append((i, line))
        elif i + 1 < len(lines) and _SKU_LABEL.match(lines[i + 1]) and not _FIELD.match(line):
            starts.append((i, line))

    # A value just before SKU can look like an unlabelled product. When
    # it follows a split field, only start a new item for two priced rows.
    items = []
    for i, (start, name) in enumerate(starts):
        end = starts[i + 1][0] if i + 1 < len(starts) else len(lines)
        if items and _FIELD.fullmatch(lines[start - 1]) and not _NAME_LABEL.match(lines[start]):
            previous = _fields(lines[items[-1][0] + 1:start])
            following = _fields(lines[start + 1:end])
            if not (_PRICE.search(previous) and _PRICE.search(following)):
                continue
        items.append((start, name))

    return items


def _items(lines):
    items = _item_starts(lines)
    for i, (start, name) in enumerate(items):
        end = items[i + 1][0] if i + 1 < len(items) else len(lines)
        details = _fields(lines[start + 1:end])
        price = _PRICE.search(details)
        if not price:
            continue
        sku = _SKU.search(details)
        serial = re.search(r"\b(?:serial # *:?|(?:serial(?: number)?|s/n) *:) *([\w.-]+)", details, re.IGNORECASE)
        qty = re.search(r"\b(?:qty|quantity) *:? *(\d+)", details, re.IGNORECASE)
        yield ParsedItem(
            name=name,
            price_usd=float(price.group(1).replace(",", "")),
            sku=sku.group(1) if sku else None,
            serial_number=serial.group(1) if serial else None,
            quantity=int(qty.group(1)) if qty else 1,
        )


class NeweggReceiptParser(BaseReceiptParser):
    """Parse Newegg order confirmations from plain text or stripped HTML."""

    def can_parse(self, sender: str, subject: str, body: str) -> bool:
        return bool(re.search(r"\bnewegg\b", sender + "\n" + body, re.IGNORECASE))

    def parse(self, message_id: str, date: str, sender: str, subject: str, body: str) -> Optional[ParsedReceipt]:
        lines = [line.strip() for line in body.splitlines() if line.strip()]
        fields = _fields(lines)
        order = _ORDER.search(fields) or _ORDER.search(subject)
        if not order:
            return None

        items = list(_items(lines))
        if not items:
            return None

        total = _TOTAL.search(fields)
        return ParsedReceipt(
            merchant="Newegg",
            order_number=order.group(1),
            purchase_date=date[:10],
            total_usd=float(total.group(1).replace(",", "")) if total else 0.0,
            items=items,
            source_message_id=message_id,
            notes="Parsed via NeweggReceiptParser",
        )
