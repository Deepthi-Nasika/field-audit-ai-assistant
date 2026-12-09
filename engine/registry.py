"""Franchise types, field locations, and which standards each location is scored on."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml

from engine.standards import STANDARDS_DIR, Standards, load_standards

LOCATIONS_PATH = Path(__file__).resolve().parent.parent / "data" / "locations.yaml"


class RegistryError(ValueError):
    """The locations file or the standards folder is inconsistent."""


@dataclass(frozen=True)
class Location:
    id: str
    name: str
    address: str
    type_id: str
    live_reviews: bool
    place_id: str | None = None


@dataclass(frozen=True)
class Registry:
    standards: tuple[Standards, ...]
    locations: tuple[Location, ...]
    default_location_id: str

    def types(self) -> list[tuple[str, str]]:
        """(type_id, type_name) pairs, in the order types first appear in the locations file."""
        order: list[str] = []
        for loc in self.locations:
            if loc.type_id not in order:
                order.append(loc.type_id)
        names = {st.type_id: st.type_name for st in self.standards}
        return [(t, names[t]) for t in order]

    def standards_for_type(self, type_id: str) -> list[Standards]:
        """Every scoring standard offered for a franchise type, in file order."""
        return [st for st in self.standards if st.type_id == type_id]

    def standard(self, type_id: str, standard_id: str) -> Standards:
        for st in self.standards:
            if st.type_id == type_id and st.standard_id == standard_id:
                return st
        raise KeyError((type_id, standard_id))

    def locations_for(self, type_id: str) -> list[Location]:
        return [loc for loc in self.locations if loc.type_id == type_id]

    def location(self, location_id: str) -> Location:
        for loc in self.locations:
            if loc.id == location_id:
                return loc
        raise KeyError(location_id)

    @property
    def default_location(self) -> Location:
        return self.location(self.default_location_id)


def build_registry(standards: list[Standards], raw_locations: dict) -> Registry:
    seen_std: set[tuple[str, str]] = set()
    for s in standards:
        key = (s.type_id, s.standard_id)
        if key in seen_std:
            raise RegistryError(
                f"two standards files use type_id '{s.type_id}' and standard_id '{s.standard_id}'"
            )
        seen_std.add(key)
    if not standards:
        raise RegistryError("no standards files found")
    type_ids = {s.type_id for s in standards}

    locs_raw = (raw_locations or {}).get("locations") or []
    if not locs_raw:
        raise RegistryError("locations file has no locations")

    seen: set[str] = set()
    locations: list[Location] = []
    for row in locs_raw:
        for key in ("id", "name", "franchise_type"):
            if not row.get(key):
                raise RegistryError(f"location is missing '{key}': {row}")
        if row["id"] in seen:
            raise RegistryError(f"duplicate location id '{row['id']}'")
        seen.add(row["id"])
        if row["franchise_type"] not in type_ids:
            raise RegistryError(
                f"location '{row['id']}' uses unknown franchise_type '{row['franchise_type']}'"
            )
        locations.append(
            Location(
                id=row["id"],
                name=row["name"],
                address=row.get("address", "") or "",
                type_id=row["franchise_type"],
                live_reviews=bool(row.get("live_reviews", False)),
                place_id=(str(row["place_id"]).strip() or None) if row.get("place_id") else None,
            )
        )

    default_id = raw_locations.get("default_location")
    if default_id not in seen:
        raise RegistryError(f"default_location '{default_id}' is not in the locations list")

    return Registry(tuple(standards), tuple(locations), default_id)


def load_registry(
    standards_dir: Path | str = STANDARDS_DIR, locations_path: Path | str = LOCATIONS_PATH
) -> Registry:
    files = sorted(Path(standards_dir).glob("*.yaml"))
    standards = [load_standards(f) for f in files]
    with open(locations_path, encoding="utf-8") as f:
        raw = yaml.safe_load(f)
    return build_registry(standards, raw)
