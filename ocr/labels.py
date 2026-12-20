import re
from difflib import SequenceMatcher

LOOKALIKE = str.maketrans({
    "а": "a", "б": "6", "в": "b", "г": "r", "д": "a", "е": "e", "ё": "e", "ж": "x", "з": "3",
    "и": "u", "й": "u", "к": "k", "л": "n", "м": "m", "н": "h", "о": "o", "п": "n", "р": "p",
    "с": "c", "т": "t", "у": "y", "ф": "o", "х": "x", "ц": "u", "ч": "4", "ш": "w", "щ": "w",
    "ъ": "b", "ы": "bl", "ь": "b", "э": "3", "ю": "o", "я": "r", "0": "o", "1": "l", "i": "u",
})


def skeleton(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower().translate(LOOKALIKE))


def label_score(text: str, label: str) -> float:
    t, lab = skeleton(text), skeleton(label)
    if not t or not lab:
        return 0.0
    if lab in t:
        return 1.0
    n = len(lab)
    windows = [t[s:s + n + 1] for s in range(max(1, len(t) - n + 1))]
    full = max(SequenceMatcher(None, w, lab).ratio() for w in windows)
    first = skeleton(label.split()[0])
    head = SequenceMatcher(None, t, first).ratio() * 0.9 if len(first) >= 5 else 0.0
    return max(full, head)
