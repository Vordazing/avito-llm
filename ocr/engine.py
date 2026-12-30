import math
import os
from dataclasses import dataclass
from functools import lru_cache

ENGINES = ("rapid",)


@dataclass(frozen=True)
class OcrItem:
    box: tuple
    text: str
    conf: float

    @property
    def cx(self):
        return sum(p[0] for p in self.box) / 4

    @property
    def cy(self):
        return sum(p[1] for p in self.box) / 4

    @property
    def x2(self):
        return max(p[0] for p in self.box)

    @property
    def h(self):
        (_, _), (x1, y1), (x2, y2), _ = self.box
        return max(math.hypot(x2 - x1, y2 - y1), 1.0)

    @property
    def angle(self):
        (x0, y0), (x1, y1) = self.box[0], self.box[1]
        return math.atan2(y1 - y0, x1 - x0)

    def y_at(self, x):
        return self.cy + math.tan(self.angle) * (x - self.cx)

    def scaled(self, k):
        return OcrItem(tuple((x * k, y * k) for x, y in self.box), self.text, self.conf)


def read_text(img, engine="rapid"):
    if engine != "rapid":
        raise ValueError(f"Проект использует только RapidOCR ('rapid'), получено: {engine!r}")
    return _read_rapid(img)


@lru_cache(maxsize=1)
def _rapid():
    from rapidocr_onnxruntime import RapidOCR
    kwargs = {}
    intra_threads = int(os.getenv("OCR_INTRA_OP_THREADS", "-1"))
    inter_threads = int(os.getenv("OCR_INTER_OP_THREADS", "-1"))
    if intra_threads > 0:
        kwargs["intra_op_num_threads"] = intra_threads
    if inter_threads > 0:
        kwargs["inter_op_num_threads"] = inter_threads
    return RapidOCR(**kwargs)


def _read_rapid(img):
    result, _ = _rapid()(img)
    return [OcrItem(tuple((float(x), float(y)) for x, y in box), text, float(conf))
            for box, text, conf in result or []]
