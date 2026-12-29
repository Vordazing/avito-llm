import logging
import math
import os
import re
from pathlib import Path

import numpy as np

from ocr import image as im
from ocr.engine import OcrItem, read_text
from ocr.labels import label_score

from .fields import ANCHORS, FIELDS
from .voting import FieldResult, choose, choose_exact

log = logging.getLogger(__name__)

SCALES = (1.0, 1.6)
DEFAULT_ENGINES = tuple(os.getenv("OCR_ENGINES", "rapid").split(","))
GOOD_ENOUGH = 0.5
MAX_SIDE = 2400
LABEL_MIN_SCORE = 0.7


def extract_fields(path: str | Path, keys: list[str] | None = None,
                   engines: tuple[str, ...] = DEFAULT_ENGINES,
                   scales: tuple[float, ...] = SCALES,
                   cache: dict | None = None) -> dict[str, FieldResult]:
    """cache хранит прочитанный OCR текст этого же изображения между вызовами."""
    cache = {} if cache is None else cache
    fields = [FIELDS[k] for k in (keys or FIELDS)]
    img = path if isinstance(path, np.ndarray) else im.load(path)
    cands = {f.key: [] for f in fields}
    sources = {f.key: set() for f in fields}

    results = {}
    for engine in engines:
        for scale in dict.fromkeys(min(s, MAX_SIDE / max(img.shape[:2])) for s in scales):
            if (engine, scale) not in cache:
                cache[engine, scale] = [it.scaled(1 / scale)
                                        for it in read_text(im.resize(img, scale), engine)]
            items = cache[engine, scale]
            log.debug("%s x%.2f: %s", engine, scale, [it.text for it in items])
            anchors = find_anchors(items)
            for f in fields:
                found, source = collect(items, anchors, f)
                cands[f.key] += found
                if found:
                    sources[f.key].add(source if engine == engines[0] else f"{engine}:{source}")
                label = anchors.get(f.key)
                if label is not None and f.key in {"sn", "mac", "router_sn"} and not (
                    f.key == "router_sn" and label.h > 0.1 * min(img.shape[:2])
                ):
                    if f.key == "mac":
                        x1 = max(0, int(label.box[0][0] - 0.8 * label.h))
                        y1 = max(0, int(label.cy - 1.7 * label.h))
                        x2 = min(img.shape[1], int(label.x2 + 10 * label.h))
                        y2 = min(img.shape[0], int(label.cy + 1.7 * label.h))
                        crop_scale = 4.0
                    elif f.key == "router_sn":
                        x1 = max(0, int(label.box[0][0] - 0.4 * label.h))
                        y1 = max(0, int(label.cy - 0.8 * label.h))
                        x2 = min(img.shape[1], int(label.x2 + 16 * label.h))
                        y2 = min(img.shape[0], int(label.cy + 4 * label.h))
                        crop_scale = 4.0
                    else:
                        x1 = max(0, int(label.box[0][0] - 0.2 * label.h))
                        y1 = max(0, int(label.cy - 1.2 * label.h))
                        x2 = min(img.shape[1], int(label.x2 + 2.2 * (label.x2 - label.box[0][0])))
                        y2 = min(img.shape[0], int(label.cy + 1.2 * label.h))
                        crop_scale = 3.0
                    if x2 > x1 and y2 > y1:
                        crop_key = (engine, f.key, x1, y1, x2, y2)
                        if crop_key not in cache:
                            patch = im.deskew(img[y1:y2, x1:x2], -math.degrees(label.angle))
                            patch = im.resize(patch, crop_scale)
                            cache[crop_key] = [
                                " ".join(it.text for it in read_text(variant, engine))
                                for variant in im.text_variants(patch)]
                        for variant_index, crop_text in enumerate(cache[crop_key]):
                            if crop_text:
                                weight = 0.9 if variant_index == 0 else 0.65
                                if f.key == "router_sn" and variant_index > 0:
                                    weight = 1.2
                                crop_found = [(v, weight * w) for v, w in f.candidates(crop_text)]
                                cands[f.key] += crop_found
                                if crop_found:
                                    sources[f.key].add("label-crop" if engine == engines[0]
                                                       else f"{engine}:label-crop")
        results = summarize(fields, cands, sources)
        if all(r.confidence >= GOOD_ENOUGH for r in results.values()):
            break
    return results


def summarize(fields, cands, sources):
    results = {}
    for f in fields:
        res = (choose_exact if f.exact else choose)(cands[f.key], f.is_valid, f.absorbs)
        res.source = "+".join(sorted(sources[f.key])) or "-"
        if not f.inline and not any(s.endswith("label") for s in sources[f.key]):
            res.confidence = round(res.confidence * 0.7, 2)
        results[f.key] = res
    return results


def find_anchors(items):
    expanded = list(items)
    for index, first in enumerate(items):
        for second in items[index + 1:]:
            h = max(first.h, second.h)
            if abs(first.cy - second.cy) > 2.2 * h or abs(first.cx - second.cx) > 7 * h:
                continue
            x1 = min(min(p[0] for p in first.box), min(p[0] for p in second.box))
            y1 = min(min(p[1] for p in first.box), min(p[1] for p in second.box))
            x2 = max(max(p[0] for p in first.box), max(p[0] for p in second.box))
            y2 = max(max(p[1] for p in first.box), max(p[1] for p in second.box))
            expanded.append(OcrItem(((x1, y1), (x2, y1), (x2, y2), (x1, y2)),
                                    f"{first.text} {second.text}",
                                    min(first.conf, second.conf)))

    scored = []
    for i, it in enumerate(expanded):
        for a in ANCHORS:
            s = max(label_score(it.text, lab) for lab in a.labels)
            if a.key == "router_sn" and ({"s/n", "s/h"} & set(a.labels)):
                if not re.search(r"(?<![A-Z0-9])S\s?[/ ]\s?[NH](?![A-Z])", it.text.upper()):
                    s = max(label_score(it.text, lab) for lab in a.labels
                            if lab not in {"s/n", "s/h"})
            if s >= LABEL_MIN_SCORE:
                scored.append((s, i, a.key, it))
    found = {}
    for s, i, key, item in sorted(scored, key=lambda row: row[0], reverse=True):
        if key not in found:
            found[key] = item
    return found


def values_right_of(items, label, exclude):
    return [it for it in items
            if id(it) not in exclude
            and it.cx > label.x2 - 0.5 * label.h
            and abs(it.cy - label.y_at(it.cx)) < 0.6 * label.h]


def values_below(items, label, exclude, field):
    """Router labels often put the serial on the next line below its caption."""
    start_x = min(point[0] for point in label.box)
    matches = []
    for it in items:
        if id(it) in exclude:
            continue
        dy = it.cy - label.cy
        if not 0.25 * label.h < dy < 3.5 * label.h:
            continue
        if not start_x - label.h <= it.cx <= label.x2 + 12 * label.h:
            continue
        candidates = [(value, weight * it.conf)
                      for value, weight in field.candidates(f"S/N: {it.text}")]
        if candidates:
            matches.append((dy, candidates))
    if not matches:
        return []
    nearest = min(dy for dy, _ in matches)
    return [candidate for dy, candidates in matches
            if dy <= nearest + 0.4 * label.h for candidate in candidates]


def collect(items, anchors, f):
    label_ids = {id(it) for it in anchors.values()}

    label = anchors.get(f.key)
    if label is not None:
        if f.key == "router_sn":
            ranked = []
            for it in items:
                if id(it) in label_ids:
                    continue
                candidates = list(f.candidates(it.text))
                clean = f.to_latin(it.text.strip())
                if re.fullmatch(r"[A-Z0-9][A-Z0-9/\-]{7,23}", clean):
                    candidates += f.candidates(f"S/N: {clean}")
                for value, weight in candidates:
                    distance = abs(it.cx - label.cx) + 0.25 * abs(it.cy - label.cy)
                    ranked.append((distance, value, weight * it.conf))
            if ranked:
                _, value, weight = min(ranked, key=lambda row: row[0])
                return [(value, weight)], "label-nearest"

        out = []
        for it in values_right_of(items, label, label_ids):
            text = f"S/N: {it.text}" if f.key == "router_sn" else it.text
            out += [(v, w * it.conf) for v, w in f.candidates(text)]
        if out:
            return out, "label"
        if f.key == "router_sn":
            below = values_below(items, label, label_ids, f)
            if below:
                return below, "label-below"

    guess = guess_label(anchors, f.row_index)
    if guess is not None:
        out = []
        for it in values_right_of(items, guess, label_ids):
            text = f"Serial No: {it.text}" if f.key == "sn" else it.text
            out += [(v, 0.6 * w * it.conf) for v, w in f.candidates(text)]
        if out:
            return out, "row-order"

    weight = 1.0 if f.inline else 0.2
    out = []
    for it in items:
        if f.inline or id(it) not in label_ids:
            own = [(v, weight * w * it.conf) for v, w in f.candidates(it.text)]
            out += own
            if f.inline and not own:
                out += with_right_neighbour(items, it, f)
    return out, "scan"


def with_right_neighbour(items, it, f):
    """'MAC' и '38D547C2B298' стоят в одной строке, но OCR отдал их двумя кусками."""
    right = [r for r in values_right_of(items, it, set()) if r is not it]
    if not right:
        return []
    near = min(right, key=lambda r: r.cx)
    conf = min(it.conf, near.conf)
    return [(v, w * conf) for v, w in f.candidates(f"{it.text} {near.text}")]


def guess_label(anchors, row_index):
    if row_index is None:
        return None
    pts = [(a.row_index, anchors[a.key]) for a in ANCHORS
           if a.row_index is not None and a.key in anchors]
    if len(pts) < 2:
        return None
    idx = np.array([p[0] for p in pts], dtype=float)
    xs = np.array([p[1].box[0][0] for p in pts])
    ys = np.array([p[1].box[0][1] for p in pts])
    kx, bx = np.polyfit(idx, xs, 1)
    ky, by = np.polyfit(idx, ys, 1)
    x0, y0 = kx * row_index + bx, ky * row_index + by
    h = float(np.median([p[1].h for p in pts]))
    angle = float(np.median([p[1].angle for p in pts]))
    w = float(np.median([p[1].x2 - p[1].box[0][0] for p in pts]))
    dx, dy = math.cos(angle) * w, math.sin(angle) * w
    box = ((x0, y0), (x0 + dx, y0 + dy), (x0 + dx, y0 + dy + h), (x0, y0 + h))
    return OcrItem(box, "", 1.0)
