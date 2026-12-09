from engine.models import FAIL, MARKS, NA, PASS, AuditInput, ChecklistEntry


def test_marks_are_pass_fail_na():
    assert MARKS == ("Pass", "Fail", "N/A")


def test_default_input_is_empty():
    assert AuditInput().is_empty()


def test_whitespace_only_is_empty():
    a = AuditInput(notes="   \n ", photo_description="\t",
                   checklist={"CL-1": ChecklistEntry(None, "  ")})
    assert a.is_empty()
    assert a.evidence_text() == ""


def test_any_source_makes_it_non_empty():
    assert not AuditInput(notes="x").is_empty()
    assert not AuditInput(photo_description="x").is_empty()
    assert not AuditInput(checklist={"CL-1": ChecklistEntry(PASS)}).is_empty()
    assert not AuditInput(checklist={"CL-1": ChecklistEntry(None, "x")}).is_empty()


def test_unmarked_items_lists_missing_and_unknown_ids():
    a = AuditInput(checklist={"CL-1": ChecklistEntry(PASS), "CL-2": ChecklistEntry(None, "note only")})
    assert a.unmarked_items(["CL-1", "CL-2", "CL-3"]) == ["CL-2", "CL-3"]


def test_unmarked_items_empty_when_all_marked_including_na():
    a = AuditInput(checklist={"A": ChecklistEntry(PASS), "B": ChecklistEntry(FAIL), "C": ChecklistEntry(NA)})
    assert a.unmarked_items(["A", "B", "C"]) == []


def test_tally_counts_each_mark():
    a = AuditInput(checklist={
        "A": ChecklistEntry(PASS), "B": ChecklistEntry(PASS),
        "C": ChecklistEntry(FAIL), "D": ChecklistEntry(NA), "E": ChecklistEntry(None),
    })
    assert a.tally() == {"Pass": 2, "Fail": 1, "N/A": 1}


def test_evidence_text_contains_all_written_sources():
    a = AuditInput(
        checklist={"CL-1": ChecklistEntry(FAIL, "soap empty"), "SG-1": ChecklistEntry(PASS)},
        notes="floor sticky",
        photo_description="photo of tag",
    )
    text = a.evidence_text()
    for piece in ("soap empty", "floor sticky", "photo of tag"):
        assert piece in text


def test_fingerprint_changes_when_anything_changes():
    a = AuditInput(checklist={"A": ChecklistEntry(PASS)}, notes="n", photo_description="p")
    b = AuditInput(checklist={"A": ChecklistEntry(PASS)}, notes="n", photo_description="p")
    assert a.fingerprint() == b.fingerprint()
    b.notes = "n!"
    assert a.fingerprint() != b.fingerprint()
    b.notes = "n"
    b.checklist["A"].response = FAIL
    assert a.fingerprint() != b.fingerprint()
