import copy

import pytest
import yaml

from engine.standards import DEFAULT_PATH, STANDARDS_DIR, StandardsError, load_standards, parse_standards


@pytest.fixture(scope="module")
def raw():
    with open(DEFAULT_PATH, encoding="utf-8") as f:
        return yaml.safe_load(f)


def test_real_file_loads():
    s = load_standards()
    assert (s.type_id, s.type_name) == ("golf_club", "Golf Club")
    assert (s.standard_id, s.standard_name) == ("full_audit", "Full Audit")
    assert [c.id for c in s.categories] == ["cleanliness", "safety", "signage", "operations"]
    assert s.min_pass_pct == 80
    assert s.deadline_hours == {"low": 72, "medium": 48, "high": 24}


def test_every_category_has_items_and_ids_unique():
    s = load_standards()
    assert all(len(c.items) >= 3 for c in s.categories)
    ids = [i.id for i in s.items]
    assert len(ids) == len(set(ids))


def test_critical_items_exist_and_na_hint_present():
    s = load_standards()
    assert {i.id for i in s.items if i.critical} == {"SF-1", "SF-2"}
    assert "driving range" in s.item("OP-4").na_hint.lower()


def test_lookup_helpers():
    s = load_standards()
    assert s.item("CL-1").category_id == "cleanliness"
    assert s.category("safety").name == "Safety"
    with pytest.raises(KeyError):
        s.item("XX-9")


def test_duplicate_item_id_rejected(raw):
    bad = copy.deepcopy(raw)
    bad["categories"][1]["items"][0]["id"] = "CL-1"
    with pytest.raises(StandardsError, match="duplicate item id"):
        parse_standards(bad)


def test_duplicate_category_id_rejected(raw):
    bad = copy.deepcopy(raw)
    bad["categories"][1]["id"] = "cleanliness"
    with pytest.raises(StandardsError, match="duplicate category id"):
        parse_standards(bad)


def test_missing_item_standard_rejected(raw):
    bad = copy.deepcopy(raw)
    del bad["categories"][0]["items"][0]["standard"]
    with pytest.raises(StandardsError, match="missing 'standard'"):
        parse_standards(bad)


@pytest.mark.parametrize("value", [0, -5, 101, "high"])
def test_bad_threshold_rejected(raw, value):
    bad = copy.deepcopy(raw)
    bad["scoring"]["min_pass_pct"] = value
    with pytest.raises(StandardsError, match="min_pass_pct"):
        parse_standards(bad)


def test_missing_deadline_rejected(raw):
    bad = copy.deepcopy(raw)
    del bad["scoring"]["deadline_hours"]["medium"]
    with pytest.raises(StandardsError, match="medium"):
        parse_standards(bad)


def test_empty_categories_rejected(raw):
    bad = copy.deepcopy(raw)
    bad["categories"] = []
    with pytest.raises(StandardsError):
        parse_standards(bad)


def test_category_without_items_rejected(raw):
    bad = copy.deepcopy(raw)
    bad["categories"][0]["items"] = []
    with pytest.raises(StandardsError, match="at least one item"):
        parse_standards(bad)


def test_missing_type_id_rejected(raw):
    bad = copy.deepcopy(raw)
    del bad["type_id"]
    with pytest.raises(StandardsError, match="type_id"):
        parse_standards(bad)


@pytest.mark.parametrize("path", sorted(STANDARDS_DIR.glob("*.yaml")), ids=lambda p: p.stem)
def test_every_shipped_standards_file_is_valid(path):
    s = load_standards(path)
    assert s.standard_id and s.standard_name
    assert all(len(c.items) >= 3 for c in s.categories)
    assert any(i.critical for i in s.items)
    assert any(i.na_hint for i in s.items), "each type should show an N/A example"
    assert "illustrative" in s.brand.lower()


@pytest.mark.parametrize("key", ["standard_id", "standard_name"])
def test_missing_standard_id_or_name_rejected(raw, key):
    bad = copy.deepcopy(raw)
    del bad[key]
    with pytest.raises(StandardsError, match=key):
        parse_standards(bad)
