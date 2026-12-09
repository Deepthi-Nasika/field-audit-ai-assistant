from dataclasses import replace

import pytest

from engine.registry import RegistryError, build_registry, load_registry
from engine.standards import load_standards, STANDARDS_DIR


@pytest.fixture(scope="module")
def reg():
    return load_registry()


def test_wolf_creek_is_the_default_location(reg):
    loc = reg.default_location
    assert loc.name == "Wolf Creek Golf Club"
    assert loc.address == "3000 Union Rd SW, Atlanta, GA 30331"
    assert loc.type_id == "golf_club"
    assert loc.live_reviews is True


def test_golf_club_is_listed_first(reg):
    assert reg.types()[0] == ("golf_club", "Golf Club")
    assert {t for t, _ in reg.types()} == {"golf_club", "quick_service_restaurant", "fitness_studio"}


def test_locations_filter_by_type(reg):
    assert [l.id for l in reg.locations_for("golf_club")] == ["wolf-creek", "sample-golf"]
    assert [l.id for l in reg.locations_for("fitness_studio")] == ["sample-fitness"]
    assert reg.locations_for("unknown") == []


def test_each_location_gets_its_types_standards(reg):
    qsr = reg.standards_for_type(reg.location("sample-qsr").type_id)[0]
    golf = reg.standards_for_type(reg.location("wolf-creek").type_id)[0]
    assert qsr.type_id == "quick_service_restaurant"
    assert golf.type_id == "golf_club"
    assert {i.id for i in qsr.items} != {i.id for i in golf.items}


def test_only_wolf_creek_is_live_for_reviews(reg):
    assert [l.id for l in reg.locations if l.live_reviews] == ["wolf-creek"]


def test_unknown_location_raises(reg):
    with pytest.raises(KeyError):
        reg.location("nope")


def _raw(**over):
    base = {"default_location": "a", "locations": [
        {"id": "a", "name": "A", "franchise_type": "golf_club"}]}
    base.update(over)
    return base


@pytest.fixture(scope="module")
def golf():
    return load_standards(STANDARDS_DIR / "golf_club.yaml")


def test_unknown_franchise_type_rejected(golf):
    raw = _raw(locations=[{"id": "a", "name": "A", "franchise_type": "bowling"}])
    with pytest.raises(RegistryError, match="unknown franchise_type"):
        build_registry([golf], raw)


def test_duplicate_location_id_rejected(golf):
    row = {"id": "a", "name": "A", "franchise_type": "golf_club"}
    with pytest.raises(RegistryError, match="duplicate location id"):
        build_registry([golf], _raw(locations=[row, dict(row)]))


def test_default_must_exist(golf):
    with pytest.raises(RegistryError, match="default_location"):
        build_registry([golf], _raw(default_location="zzz"))


def test_no_locations_or_no_standards_rejected(golf):
    with pytest.raises(RegistryError, match="no locations"):
        build_registry([golf], {"default_location": "a", "locations": []})
    with pytest.raises(RegistryError, match="no standards"):
        build_registry([], _raw())


def test_same_type_and_same_standard_id_rejected(golf):
    with pytest.raises(RegistryError, match="two standards files"):
        build_registry([golf, golf], _raw())


def test_each_type_offers_one_standard_today(reg):
    for type_id, _ in reg.types():
        assert [s.standard_id for s in reg.standards_for_type(type_id)] == ["full_audit"]


def test_standard_lookup(reg):
    assert reg.standard("golf_club", "full_audit").type_name == "Golf Club"
    with pytest.raises(KeyError):
        reg.standard("golf_club", "nope")
    with pytest.raises(KeyError):
        reg.standard("nope", "full_audit")
    assert reg.standards_for_type("nope") == []


def test_one_type_can_offer_several_standards(golf):
    spot = replace(golf, standard_id="spot_check", standard_name="Spot Check")
    r = build_registry([golf, spot], _raw())
    assert [s.standard_name for s in r.standards_for_type("golf_club")] == ["Full Audit", "Spot Check"]
    assert r.types() == [("golf_club", "Golf Club")]  # the type is still listed once


def test_location_missing_name_rejected(golf):
    with pytest.raises(RegistryError, match="missing 'name'"):
        build_registry([golf], _raw(locations=[{"id": "a", "franchise_type": "golf_club"}]))
