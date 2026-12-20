"""Run selected OCR fields across all photos of a saved Avito listing."""

from pathlib import Path
import os
import time

import cv2

from ocr import image as im
from .pipeline import extract_fields
from .voting import FieldResult

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp"}
LOW_CONFIDENCE = 0.5


def scan_listing(folder: str | Path, keys: list[str], engines: tuple[str, ...],
                 min_confidence: float = LOW_CONFIDENCE) -> dict[str, FieldResult]:
    """Return the strongest result for each requested field in one listing."""
    folder = Path(folder)
    photos = sorted(p for p in folder.iterdir()
                    if p.is_file() and p.suffix.lower() in IMAGE_EXTS)
    best: dict[str, FieldResult] = {}
    for photo in photos:
        try:
            image = im.load(photo)
        except Exception:
            continue

        orientations = [image]
        if "router_sn" in keys:
            orientations.extend((
                cv2.rotate(image, cv2.ROTATE_90_CLOCKWISE),
                cv2.rotate(image, cv2.ROTATE_180),
                cv2.rotate(image, cv2.ROTATE_90_COUNTERCLOCKWISE),
            ))

        for oriented in orientations:
            try:
                results = extract_fields(oriented, keys, engines)
            except Exception:
                continue
            for key, result in results.items():
                if key == "router_sn" and result.confidence < min_confidence:
                    continue
                if result.value and (key not in best or result.confidence > best[key].confidence):
                    best[key] = result
            if "router_sn" not in keys or (
                "router_sn" in best and best["router_sn"].confidence >= 0.85
            ):
                break

        if all(key in best and best[key].confidence >= min_confidence for key in keys) and (
            "router_sn" not in keys or best["router_sn"].confidence >= 0.85
        ):
            break
    return best


def init_ocr_worker() -> None:
    """Keep multiple OCR worker processes from each taking every CPU thread."""
    os.environ["OCR_INTRA_OP_THREADS"] = "2"
    os.environ["OCR_INTER_OP_THREADS"] = "1"


def scan_listing_task(task):
    folder, keys, engines = task
    path = Path(folder)
    started = time.perf_counter()
    result = scan_listing(path, keys, engines)
    return path.name, result, time.perf_counter() - started
