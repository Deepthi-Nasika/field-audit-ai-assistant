"""Load and validate a brand's standards file (one YAML per brand)."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml

STANDARDS_DIR = Path(__file__).resolve().parent.parent / "standards"
DEFAULT_PATH = STANDARDS_DIR / "golf_club.yaml"
SEVERITIES = ("low", "medium", "high")


class StandardsError(ValueError):
    """The standards file is missing something or is inconsistent."""


@dataclass(frozen=True)
class Item:
    id: str
    title: str
    standard: str
    critical: bool
    category_id: str
    na_hint: str = ""


@dataclass(frozen=True)
class Category:
    id: str
    name: str
    items: tuple[Item, ...]


@dataclass(frozen=True)
class Standards:
    type_id: str
    type_name: str
    standard_id: str
    standard_name: str
    brand: str
    version: str
    min_pass_pct: float
    deadline_hours: dict[str, int]
    categories: tuple[Category, ...]

    @property
    def items(self) -> tuple[Item, ...]:
        return tuple(i for c in self.categories for i in c.items)

    def item(self, item_id: str) -> Item:
        for i in self.items:
            if i.id == item_id:
                return i
        raise KeyError(item_id)

    def category(self, category_id: str) -> Category:
        for c in self.categories:
            if c.id == category_id:
                return c
        raise KeyError(category_id)


def _require(data: dict, key: str, where: str):
    if not isinstance(data, dict) or data.get(key) in (None, ""):
        raise StandardsError(f"{where}: missing '{key}'")
    return data[key]


def parse_standards(raw: dict) -> Standards:
    type_id = _require(raw, "type_id", "standards")
    type_name = _require(raw, "type_name", "standards")
    standard_id = _require(raw, "standard_id", "standards")
    standard_name = _require(raw, "standard_name", "standards")
    brand = _require(raw, "brand", "standards")
    version = str(_require(raw, "version", "standards"))
    scoring = _require(raw, "scoring", "standards")

    min_pass = _require(scoring, "min_pass_pct", "scoring")
    if not isinstance(min_pass, (int, float)) or not 0 < min_pass <= 100:
        raise StandardsError("scoring: min_pass_pct must be a number in (0, 100]")

    hours = _require(scoring, "deadline_hours", "scoring")
    for sev in SEVERITIES:
        if not isinstance(hours.get(sev), int) or hours[sev] <= 0:
            raise StandardsError(f"scoring.deadline_hours: '{sev}' must be a positive integer")

    cats_raw = _require(raw, "categories", "standards")
    if not isinstance(cats_raw, list) or not cats_raw:
        raise StandardsError("standards: 'categories' must be a non-empty list")

    seen_items: set[str] = set()
    seen_cats: set[str] = set()
    categories: list[Category] = []
    for c in cats_raw:
        cid = _require(c, "id", "category")
        if cid in seen_cats:
            raise StandardsError(f"duplicate category id '{cid}'")
        seen_cats.add(cid)
        name = _require(c, "name", f"category {cid}")
        items_raw = _require(c, "items", f"category {cid}")
        if not isinstance(items_raw, list) or not items_raw:
            raise StandardsError(f"category {cid}: needs at least one item")
        items = []
        for it in items_raw:
            iid = _require(it, "id", f"category {cid} item")
            if iid in seen_items:
                raise StandardsError(f"duplicate item id '{iid}'")
            seen_items.add(iid)
            items.append(
                Item(
                    id=iid,
                    title=_require(it, "title", f"item {iid}"),
                    standard=_require(it, "standard", f"item {iid}"),
                    critical=bool(it.get("critical", False)),
                    category_id=cid,
                    na_hint=it.get("na_hint", "") or "",
                )
            )
        categories.append(Category(id=cid, name=name, items=tuple(items)))

    return Standards(
        type_id=type_id,
        type_name=type_name,
        standard_id=standard_id,
        standard_name=standard_name,
        brand=brand,
        version=version,
        min_pass_pct=float(min_pass),
        deadline_hours={s: hours[s] for s in SEVERITIES},
        categories=tuple(categories),
    )


def load_standards(path: Path | str = DEFAULT_PATH) -> Standards:
    with open(path, encoding="utf-8") as f:
        raw = yaml.safe_load(f)
    return parse_standards(raw)
