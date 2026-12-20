import re

from .base import Field

MODEL_RE = re.compile(r"[MNFP][A-Z0-9]{3}\d[A-Z]{1,2}/A")
SLASH_LIKE = "/I1JL|\\("
DIGIT_FIX = str.maketrans("OQDIZSB", "0001258")
THREE_LIKE = set("SB58E")


class ModelNumberField(Field):
    def is_valid(self, v: str) -> bool:
        return bool(MODEL_RE.fullmatch(v))

    def candidates(self, raw: str) -> list[tuple[str, float]]:
        s = re.sub(r"[^A-Z0-9/|\\(]", "", self.to_latin(raw))
        out = []
        for m in re.finditer(r"[MNFP][A-Z0-9]{4,6}[" + re.escape(SLASH_LIKE) + r"]?A", s):
            body = m.group(0)[:-1]
            options = [(body[:-1], 1.0), (body, 0.6)] if body[-1] in SLASH_LIKE else [(body, 0.6)]
            for b, w in options:
                if len(b) < 6:
                    continue
                digit = b[4]
                if digit in THREE_LIKE:
                    variants = [(b[:4] + "3" + b[5:], w), (b[:4] + digit.translate(DIGIT_FIX) + b[5:], 0.3 * w)]
                else:
                    variants = [(b[:4] + digit.translate(DIGIT_FIX) + b[5:], w)]
                for v, vw in variants:
                    v = f"{v}/A"
                    if self.is_valid(v):
                        out.append((v, vw))
        return out


MODEL_NUMBER = ModelNumberField(
    key="model",
    title="Номер модели (iphone)",
    labels=("номер модели", "model number"),
    row_index=3,
)
