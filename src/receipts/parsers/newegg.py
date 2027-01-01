import re
from typing import Optional

from .base import BaseReceiptParser, ParsedItem, ParsedReceipt


_HEADER = re.compile(
    r"^(?:fwd?:\s*)?(?:your\s+)?newegg(?:\.com|\.ca)?"
    r"(?:\s+(?:[-–—]\s+)?(?:sales\s+)?(?:order|invoice|receipt|purchase)\b|$)",
    re.IGNORECASE,
)
_ORDER = re.compile(r"\border *(?:#|number\b|no\.)(?: *:)?\s*([\w-]+)", re.IGNORECASE)
_NAME_LABEL = re.compile(r"^(?:item(?: name)?|product(?: name)?|description): *", re.IGNORECASE)
_SKU_LABEL = re.compile(r"^(?:item *(?:#|number\b)|sku(?=[: ]|$))", re.IGNORECASE)
_SKU = re.compile(_SKU_LABEL.pattern + r"(?: *:)? *([\w.-]+)$", re.IGNORECASE | re.MULTILINE)
_FIELD = re.compile(
    r"^(?:sku|item *(?:#|number)|s/n|serial(?: number| #)?|qty|quantity|(?:unit )?price|"
    r"(?:grand |order )?total|subtotal|shipping|tax)(?: *:|(?= |$))",
    re.IGNORECASE,
)
_INLINE_FIELD = re.compile(r" (?=(?:qty|quantity|s/n|serial|unit price)[: ])", re.IGNORECASE)
_METADATA = re.compile(r"^(?:sold by|model|condition|status|color|size) *:", re.IGNORECASE)
_SUMMARY = re.compile(
    r"^(?:(?:sub ?total|shipping(?: & handling)?|(?:sales )?tax|(?:grand|order) total)(?= *:| +[$\d]|$)"
    r"|order summary(?= *:|$)|(?:total quantity|recommended for you)\b)",
    re.IGNORECASE,
)
_AMOUNT = r"(?: *:)?\s*\$?(\d+(?:,\d{3})*\.\d{2})\b"
_ORDER_TOTAL = re.compile(r"\b(?:grand|order) total" + _AMOUNT, re.IGNORECASE)
_TOTAL = re.compile(r"^total" + _AMOUNT, re.IGNORECASE | re.MULTILINE)
_PRICE = re.compile(
    r"^(?:(?:qty|quantity)(?: *:)? *\d+\s+(?:(?:unit )?price|(?=\$))|(?:unit )?price)" + _AMOUNT,
    re.IGNORECASE | re.MULTILINE,
)
_SERIAL = re.compile(
    r"^(?:serial #(?: *:)?|(?:serial(?: number)?|s/n) *:) *([\w.-]+)$", re.IGNORECASE | re.MULTILINE
)
_QTY = re.compile(r"^(?:qty|quantity)(?: *:)? *(\d+)\b", re.IGNORECASE | re.MULTILINE)


def _fields(lines):
    # An empty cell disappears when stripping HTML. Never take the next
    # field label (even "Price" or "Total" without a colon) as its value.
    fields = []
    for line in lines:
        if _FIELD.match(line):
            fields.extend(_INLINE_FIELD.split(line))
        elif fields and _FIELD.fullmatch(fields[-1]) and not _NAME_LABEL.match(line):
            fields[-1] += " " + line
        else:
            fields.append(line)
    return "\n".join(fields)


def _item_starts(lines):
    starts = []
    end = len(lines)
    for i, line in enumerate(lines):
        if starts and _SUMMARY.match(line):
            end = i
            break
        # A bare Total may close one line item. Keep scanning for a later
        # order summary, but do not import recommendations past the final total.
        if starts and re.match(r"^total(?= *:| +[$\d]|$)", line, re.IGNORECASE):
            end = i
        label = _NAME_LABEL.match(line)
        if label and label.end() < len(line):
            starts.append((i, line[label.end():], True))
        elif i and _NAME_LABEL.fullmatch(lines[i - 1]):
            starts.append((i, line, True))
        elif i + 1 < len(lines) and _SKU_LABEL.match(lines[i + 1]) and not _FIELD.match(line):
            if not re.fullmatch(_AMOUNT, line):
                starts.append((i, line, False))

    # A value or note just before SKU can look like an unlabelled product.
    # Only split an existing item when there are prices on both sides.
    starts = [row for row in starts if row[0] < end]
    items = []
    priced = False
    for i, (start, name, explicit) in enumerate(starts):
        stop = starts[i + 1][0] if i + 1 < len(starts) else end
        has_price = bool(_PRICE.search(_fields(lines[start + 1:stop])))
        if explicit or not items or (priced and has_price):
            items.append((start, name))
            priced = has_price
        else:
            priced = priced or has_price
    return items, end


def _items(lines):
    lines = [line for line in lines if not _METADATA.match(line)]
    items, end = _item_starts(lines)
    for i, (start, name) in enumerate(items):
        stop = items[i + 1][0] if i + 1 < len(items) else end
        # A bare Total can end a single product rather than the entire order.
        details = _fields(lines[start + 1:stop])
        total = _TOTAL.search(details)
        if total:
            details = details[:total.start()]
        price = _PRICE.search(details)
        if not price:
            continue
        sku = _SKU.search(details)
        serial = _SERIAL.search(details)
        qty = _QTY.search(details)
        yield ParsedItem(
            name=name,
            price_usd=float(price.group(1).replace(",", "")),
            sku=sku.group(1) if sku else None,
            serial_number=serial.group(1) if serial else None,
            quantity=int(qty.group(1)) if qty else 1,
        )


class NeweggReceiptParser(BaseReceiptParser):
    """Parse Newegg order confirmations from plain text or stripped HTML."""

    @staticmethod
    def matches_header(subject: str, body: str) -> bool:
        # Forwarded mail may have a short preamble before the merchant header.
        header = body.lstrip().split("\n", 4)[:4]
        return any(_HEADER.match(line.strip()) for line in [subject, *header])

    def can_parse(self, sender: str, subject: str, body: str) -> bool:
        return bool(re.search(r"\bnewegg\b", sender, re.IGNORECASE)) or self.matches_header(subject, body)

    def parse(self, message_id: str, date: str, sender: str, subject: str, body: str) -> Optional[ParsedReceipt]:
        lines = [" ".join(line.split()) for line in body.splitlines() if line.strip()]
        fields = _fields(lines)
        order = _ORDER.search(fields) or _ORDER.search(subject)
        if not order:
            return None

        items = list(_items(lines))
        if not items:
            return None

        totals = _ORDER_TOTAL.findall(fields) or _TOTAL.findall(fields)
        return ParsedReceipt(
            merchant="Newegg",
            order_number=order.group(1),
            purchase_date=date[:10],
            total_usd=float(totals[-1].replace(",", "")) if totals else 0.0,
            items=items,
            source_message_id=message_id,
            notes="Parsed via NeweggReceiptParser",
        )
