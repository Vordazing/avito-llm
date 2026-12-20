import re

from .base import Field

VERSION_RE = re.compile(r"(?<!\d)(\d{2})\.(\d)(?:\.(\d{1,2}))?(?!\d)")
MIN_MAJOR, MAX_MAJOR = 12, 35
CHEVRON_LIKE = set("79")


class IosVersionField(Field):
    def is_valid(self, v: str) -> bool:
        m = VERSION_RE.fullmatch(v)
        return bool(m) and MIN_MAJOR <= int(m.group(1)) <= MAX_MAJOR

    def absorbs(self, longer: str, shorter: str) -> bool:
        return longer.startswith(shorter + ".")

    def parse(self, s: str, weight: float) -> list[tuple[str, float]]:
        out = []
        for m in VERSION_RE.finditer(s):
            v = m.group(0)
            if not self.is_valid(v):
                continue
            if m.group(3) and len(m.group(3)) == 2:
                out += [(v[:-1], weight), (v, 0.35 * weight)]
            else:
                out.append((v, weight))
        return out

    def candidates(self, raw: str) -> list[tuple[str, float]]:
        if re.search(r"[ГG][БB6]|TB|ТБ|%", raw.upper()):
            return []
        s = raw.upper().replace("O", "0").replace("О", "0").replace("I", "1")
        s = re.sub(r"[,:;\s]+", ".", s)
        s = re.sub(r"[^0-9.]", "", s).strip(".")
        out = self.parse(s, 1.0)
        if not out and s[-1:].isdigit():
            chevron = s[-1] in CHEVRON_LIKE
            out = self.parse(s[:-1], 0.8 if chevron else 0.4)
            out += self.parse(s[:-1] + "." + s[-1], 0.4 if chevron else 0.8)
        if not out:
            digits = re.sub(r"\D", "", s)
            for d, w in ((digits, 0.5), (digits[:-1], 0.25)):
                if 3 <= len(d) <= 4:
                    v = d[:2] + "." + ".".join(d[2:])
                    if self.is_valid(v):
                        out.append((v, w))
        return out


IOS_VERSION = IosVersionField(
    key="ios",
    title="Версия iOS (iphone)",
    labels=("версия ios", "ios version"),
    row_index=1,
)
