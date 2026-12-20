import math
import os
from dataclasses import dataclass
from functools import lru_cache

ENGINES = ("rapid", "tesseract", "easyocr")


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


def rect(x1, y1, x2, y2):
    return (x1, y1), (x2, y1), (x2, y2), (x1, y2)


def read_text(img, engine="rapid"):
    if engine == "rapid":
        return _read_rapid(img)
    if engine == "tesseract":
        return _read_tesseract(img)
    if engine == "easyocr":
        return _read_easyocr(img)
    raise ValueError(f"Неизвестный OCR-движок {engine}. Есть: {ENGINES}")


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


@lru_cache(maxsize=1)
def _easyocr():
    import easyocr
    return easyocr.Reader(["ru", "en"], gpu=False, verbose=False)


def _read_easyocr(img):
    return [OcrItem(tuple((float(x), float(y)) for x, y in box), text, float(conf))
            for box, text, conf in _easyocr().readtext(img)]


def _read_tesseract(img):
    import pytesseract
    if os.getenv("TESSERACT_CMD"):
        pytesseract.pytesseract.tesseract_cmd = os.getenv("TESSERACT_CMD")
    data = pytesseract.image_to_data(img, lang="rus+eng", config="--psm 11",
                                     output_type=pytesseract.Output.DICT)
    words = []
    for i, text in enumerate(data["text"]):
        conf = float(data["conf"][i])
        if text.strip() and conf > 0:
            x, y, w, h = data["left"][i], data["top"][i], data["width"][i], data["height"][i]
            words.append([x, y, x + w, y + h, text.strip(), conf / 100])
    return _merge_words(words)


def _merge_words(words):
    words.sort(key=lambda w: (w[1] + w[3]) / 2)
    lines = []
    for w in words:
        cy, h = (w[1] + w[3]) / 2, w[3] - w[1]
        for line in lines:
            last = line[-1]
            if abs((last[1] + last[3]) / 2 - cy) < 0.5 * max(h, last[3] - last[1]):
                line.append(w)
                break
        else:
            lines.append([w])

    items = []
    for line in lines:
        line.sort(key=lambda w: w[0])
        group = [line[0]]
        for w in line[1:]:
            prev = group[-1]
            if w[0] - prev[2] < 1.2 * (prev[3] - prev[1]):
                group.append(w)
            else:
                items.append(_join(group))
                group = [w]
        items.append(_join(group))
    return items


def _join(group):
    x1, y1 = min(w[0] for w in group), min(w[1] for w in group)
    x2, y2 = max(w[2] for w in group), max(w[3] for w in group)
    text = " ".join(w[4] for w in group)
    conf = sum(w[5] for w in group) / len(group)
    return OcrItem(rect(float(x1), float(y1), float(x2), float(y2)), text, conf)
