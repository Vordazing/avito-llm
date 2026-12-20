import re

from .base import Field

LABEL_RE = re.compile(
    r"(?<![A-ZА-Я0-9])(?:GPON\s*SN|D\s*[-/]\s*SN|S\s?[/ ]\s?[NH](?![A-Z])|"
    r"S[A0O]N(?![A-ZА-Я])|SN(?![A-ZА-Я])|S\.N\.|"
    r"SERIAL(?:\s*(?:NO\.?|NUMBER|NUM\.?))?|С/Н|СЕРИЙНЫЙ\s+НОМЕР)\s*[:#№=.]?\s*(?:NO\.?\s*)?"
)
TOKEN_RE = re.compile(r"[A-Z0-9][A-Z0-9/\-]{7,23}")


class RouterSerialField(Field):
    """Серийный номер с наклейки роутера: подпись S/N и значение в одной строке."""

    def is_valid(self, v: str) -> bool:
        plain = v.replace("/", "").replace("-", "")
        return (8 <= len(plain) <= 20 and v.isascii() and plain.isalnum()
                and any(c.isdigit() for c in plain))

    def candidates(self, raw: str) -> list[tuple[str, float]]:
        text = raw.upper()
        out = []
        for m in LABEL_RE.finditer(text):
            tail = re.sub(r"[-–—]\s*[:：]\s*", "-", text[m.end():])
            token = TOKEN_RE.match(self.to_latin(tail))
            if token:
                value = token.group(0).rstrip("/-")
                if self.is_valid(value):
                    out.append((value, 1.0))
        return out


ROUTER_SERIAL = RouterSerialField(
    key="router_sn",
    title="Серийный номер (роутер)",
    labels=("s/n", "s/h", "serial number", "серийный номер", "gpon sn", "d-sn"),
    inline=True,
)
