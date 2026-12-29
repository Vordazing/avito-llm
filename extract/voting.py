from collections import Counter
from dataclasses import dataclass, field

MIN_SUPPORT = 1.5


@dataclass
class FieldResult:
    value: str | None
    confidence: float
    top: list[tuple[str, float]] = field(default_factory=list)
    source: str = ""
    photo_path: str | None = None

    def __str__(self):
        return self.value or "—"


def choose(cands, is_valid=lambda v: True, absorbs=lambda a, b: False) -> FieldResult:
    if not cands:
        return FieldResult(None, 0.0)
    votes = Counter()
    for v, w in cands:
        votes[v] += w
    for short in list(votes):
        longer = [v for v in votes if v != short and absorbs(v, short)]
        if longer:
            target = max(longer, key=votes.get)
            if votes[target] >= votes[short]:
                votes[target] += votes.pop(short)
    total = sum(votes.values())
    best, best_w = votes.most_common(1)[0]

    near = {v: w for v, w in votes.items()
            if len(v) == len(best) and sum(a != b for a, b in zip(v, best)) <= 2}
    chars, agree = [], []
    for i in range(len(best)):
        cnt = Counter()
        for v, w in near.items():
            cnt[v[i]] += w
        ch, w = cnt.most_common(1)[0]
        if cnt[best[i]] >= w * 0.8:
            ch, w = best[i], cnt[best[i]]
        chars.append(ch)
        agree.append(w / sum(cnt.values()))
    refined = "".join(chars)
    value = refined if is_valid(refined) else best

    near_w = sum(near.values())
    confidence = min(agree) * (near_w / total) * min(1.0, near_w / MIN_SUPPORT)
    top = [(v, round(w, 2)) for v, w in votes.most_common(5)]
    return FieldResult(value, round(confidence, 2), top)


def choose_exact(cands, is_valid=lambda v: True, absorbs=lambda a, b: False) -> FieldResult:
    """Для значений вроде MAC: соседние адреса (LAN/WAN) нельзя склеивать посимвольно."""
    votes = Counter()
    for v, w in cands:
        if is_valid(v):
            votes[v] += w
    if not votes:
        return FieldResult(None, 0.0)
    best, best_w = votes.most_common(1)[0]
    top = [(v, round(w, 2)) for v, w in votes.most_common(5)]
    return FieldResult(best, round(min(1.0, best_w / MIN_SUPPORT), 2), top)
