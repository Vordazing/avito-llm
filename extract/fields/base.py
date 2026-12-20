import re
from dataclasses import dataclass

CYR2LAT = str.maketrans("АВЕКМНОРСТХУЗБавекмнорстхузб", "ABEKMHOPCTXY36ABEKMHOPCTXY36")


@dataclass(frozen=True)
class Field:
    key: str
    title: str
    labels: tuple[str, ...]
    row_index: int | None = None
    inline: bool = False  # значение стоит в одной строке с подписью (наклейка роутера)
    exact: bool = False   # голоса считать по точному значению, без посимвольного слияния

    def candidates(self, raw: str) -> list[tuple[str, float]]:
        raise NotImplementedError

    def is_valid(self, value: str) -> bool:
        raise NotImplementedError

    def absorbs(self, longer: str, shorter: str) -> bool:
        return False

    @staticmethod
    def to_latin(raw: str) -> str:
        return raw.translate(CYR2LAT).upper()

    @staticmethod
    def alnum(raw: str) -> str:
        return re.sub(r"[^A-Z0-9]", "", raw)


@dataclass(frozen=True)
class Anchor:
    key: str
    labels: tuple[str, ...]
    row_index: int
