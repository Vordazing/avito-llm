import re

from .base import Field


class ImeiField(Field):
    def is_valid(self, value: str) -> bool:
        return len(value) in (15, 16) and value.isdigit() and luhn(value[:15])

    def candidates(self, raw: str) -> list[tuple[str, float]]:
        text = self.to_latin(raw).upper()
        out = []
        # Restrict candidate extraction to text near IMEI/MEID labels where possible.
        for match in re.finditer(r"IMEI(?:\s*/\s*MEID)?|MEID", text):
            tail = text[match.end():match.end() + 50]
            digits = re.sub(r"\D", "", tail)
            for length in (15, 16):
                candidate = digits[:length]
                if self.is_valid(candidate):
                    out.append((candidate, 1.0 if length == 15 else 0.9))
        # OCR often returns the digits in a separate text box from the label.
        digits = re.sub(r"\D", "", text)
        for length in (15, 16):
            for start in range(max(0, len(digits) - length + 1)):
                candidate = digits[start:start + length]
                if self.is_valid(candidate):
                    out.append((candidate, 0.45))
        return list(dict.fromkeys(out))


def luhn(value: str) -> bool:
    total = 0
    for index, char in enumerate(reversed(value)):
        digit = int(char)
        if index % 2:
            digit *= 2
            if digit > 9:
                digit -= 9
        total += digit
    return total % 10 == 0


IMEI = ImeiField(
    key="imei",
    title="IMEI (iphone)",
    labels=("imei", "imei/meid"),
    inline=True,
    exact=True,
)
