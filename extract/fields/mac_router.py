import re

from .base import Field

HEX = "[0-9A-FOIL]"  # O, I, L часто путают с 0, 1, 1
RUN_RE = re.compile(rf"(?<![0-9A-Z])(?:{HEX}{{2}}[:;.\-\s])+{HEX}{{2}}(?![0-9A-Z])")
BARE_RE = re.compile(rf"(?<![0-9A-Z]){HEX}{{12}}(?![0-9A-Z])")
MAC_LABEL_RE = re.compile(r"(?<![A-Z])MAC(?:\s+ADDRESS)?\s*[:#=!.|]?", re.I)
OCR_FIX = str.maketrans("OIL", "011")


class MacField(Field):
    def is_valid(self, v: str) -> bool:
        parts = v.split(":")
        if len(parts) != 6 or not all(re.fullmatch(r"[0-9A-F]{2}", p) for p in parts):
            return False
        if int(parts[0], 16) & 1:  # адрес устройства не бывает групповым
            return False
        return len(set(parts)) > 1  # 00:00:... и AA:AA:... не берём

    def candidates(self, raw: str) -> list[tuple[str, float]]:
        text = self.to_latin(raw).upper()
        out = []
        for m in RUN_RE.finditer(text):
            groups = re.split(r"[:;.\-\s]+", m.group(0).translate(OCR_FIX).strip())
            if len(groups) == 6:
                out.append((":".join(groups), 1.0))
        for m in BARE_RE.finditer(text):  # 12 знаков без разделителей
            bare = m.group(0).translate(OCR_FIX)
            if sum(c.isdigit() for c in bare) >= 4 and any(c.isalpha() for c in bare):
                weight = 0.7 if "MAC" in text else 0.25  # без подписи это только догадка
                out.append((":".join(bare[i:i + 2] for i in range(0, 12, 2)), weight))
        label = MAC_LABEL_RE.search(text)
        if label:
            tail = text[label.end():label.end() + 48]
            compact = re.sub(r"[^0-9A-FOIL]", "", tail).translate(OCR_FIX)
            if len(compact) == 12:
                value = ":".join(compact[i:i + 2] for i in range(0, 12, 2))
                out.append((value, 0.25))
        return [(v, w) for v, w in out if self.is_valid(v)]


MAC = MacField(
    key="mac",
    title="MAC-адрес",
    labels=("mac", "mac address"),
    inline=True,
    exact=True,
)
