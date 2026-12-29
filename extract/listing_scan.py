"""Run selected OCR fields across all photos of a saved Avito listing."""

from pathlib import Path
import os
import time

import cv2

from ocr import image as im
from .pipeline import SCALES, extract_fields
from .voting import FieldResult

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp"}
LOW_CONFIDENCE = 0.5


def scan_listing(folder: str | Path | list[str], keys: list[str], engines: tuple[str, ...],
                 min_confidence: float = LOW_CONFIDENCE) -> dict[str, FieldResult]:
    """Return the strongest result for each requested field in one listing."""
    if isinstance(folder, (list, tuple)):
        photos = sorted(Path(path) for path in folder if Path(path).is_file()
                        and Path(path).suffix.lower() in IMAGE_EXTS)
    else:
        folder = Path(folder)
        photos = sorted(p for p in folder.iterdir()
                        if p.is_file() and p.suffix.lower() in IMAGE_EXTS)
    best: dict[str, FieldResult] = {}
    caches: dict[tuple, dict] = {}

    def needed(key: str) -> float:
        return 0.85 if key == "router_sn" else min_confidence

    def missing() -> list[str]:
        return [k for k in keys if k not in best or best[k].confidence < needed(k)]

    stages = [((None,), SCALES[:1]), ((None,), SCALES)]
    if "router_sn" in keys:
        turns = (cv2.ROTATE_90_CLOCKWISE, cv2.ROTATE_180, cv2.ROTATE_90_COUNTERCLOCKWISE)
        stages.append((turns, SCALES))

    for turns, scales in stages:
        for photo in photos:
            try:
                image = im.load(photo)
            except Exception:
                continue
            for turn in turns:
                wanted = missing()
                if turns[0] is not None:
                    wanted = [k for k in wanted if k == "router_sn"]
                if not wanted:
                    return best
                try:
                    oriented = image if turn is None else cv2.rotate(image, turn)
                    results = extract_fields(oriented, wanted, engines, scales=scales,
                                             cache=caches.setdefault((photo, turn), {}))
                except Exception:
                    continue
                for key, result in results.items():
                    if key == "router_sn" and result.confidence < min_confidence:
                        continue
                    if result.value and (key not in best or result.confidence > best[key].confidence):
                        result.photo_path = str(photo)
                        best[key] = result
    return best


def init_ocr_worker() -> None:
    """Keep multiple OCR worker processes from each taking every CPU thread."""
    os.environ["OCR_INTRA_OP_THREADS"] = "2"
    os.environ["OCR_INTER_OP_THREADS"] = "1"


def scan_listing_task(task):
    folder, keys, engines = task
    paths = [Path(item) for item in folder] if isinstance(folder, (list, tuple)) else None
    path = Path(paths[0]).parent if paths else Path(folder)
    started = time.perf_counter()
    result = scan_listing(paths or path, keys, engines)
    return path.name, result, time.perf_counter() - started
