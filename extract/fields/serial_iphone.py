from .base import Field
import re

VOWELS = set("AEIOU")
HEX = set("0123456789ABCDEF")
SERIAL_LABEL = re.compile(
    r"(?:\(S\)\s*)?(?:SERIAL\s*(?:NO\.?|NUMBER)|SERIALNO\.?|SERIAL|"
    r"СЕРИЙНЫЙ\s+НОМЕР|СЕРИЙНЫЙНОМЕР|[A-ZА-Я]{4,}\s*(?:HOMEP|NOMEP))", re.I
)
SERIAL_TOKEN = re.compile(r"[A-Z0-9]{10,12}")


class SerialField(Field):
    def is_valid(self, v: str) -> bool:
        if len(v) not in (10, 12) or not v.isascii() or not v.isalnum():
            return False
        if not (any(c.isdigit() for c in v) and any(c.isalpha() for c in v)):
            return False
        if len(v) == 10:
            return not (set(v) & VOWELS)
        if set(v) <= HEX:
            return False
        return not (set(v) & {"O", "I"})

    def candidates(self, raw: str) -> list[tuple[str, float]]:
        out = []
        text = self.to_latin(raw).upper()
        for label in SERIAL_LABEL.finditer(text):
            tail = text[label.end():label.end() + 32]
            token = SERIAL_TOKEN.search(self.alnum(tail))
            if not token:
                continue
            raw_value = token.group(0)
            variants = [(raw_value, 1.0)]
            if len(raw_value) in (11, 13):
                variants.extend(((raw_value[:-1], 0.75), (raw_value[1:], 0.75)))
            for candidate, trim_weight in variants:
                for value, weight in expand_letter_o(candidate):
                    if self.is_valid(value):
                        out.append((value, trim_weight * weight))
        return out


def expand_letter_o(s: str) -> list[tuple[str, float]]:
    if "O" not in s:
        return [(s, 1.0)]
    if s.count("O") > 2:
        return [(s.replace("O", "0"), 0.7)]
    variants = [("", 1.0)]
    for ch in s:
        if ch == "O":
            variants = [(v + "0", w * 0.7) for v, w in variants] + [(v + "Q", w * 0.3) for v, w in variants]
        else:
            variants = [(v + ch, w) for v, w in variants]
    return variants


SERIAL = SerialField(
    key="sn",
    title="Серийный номер (iphone)",
    labels=("серийный номер", "serial number", "serial no", "serial no."),
    row_index=4,
    inline=True,
)
