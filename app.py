"""Field Audit Intelligence: consultant-facing audit input screen (POC)."""
from __future__ import annotations

import html
from datetime import datetime

import streamlit as st

from assessment_view import fetch, render_draft, render_issued, render_sidebar
from engine.examples import Example, load_example
from engine.issue import build_record
from engine.guardrails import Feedback, Flag, TriageResult
from engine.input_check import ITEM, NOTES, PHOTO, Gap, precheck, summarize
from engine.models import FAIL, MARKS, AuditInput, ChecklistEntry
from engine.registry import Location, Registry, load_registry
from engine.review import (FEEDBACK, MAX_FEEDBACK_ROUNDS, PASSED, VISIT_TZ, ReviewState, review,
                           visible_feedback)
from engine.standards import Standards


# A few soft colours: navy headings, a clear item title, and quiet grey for reference text.
CSS = """<style>
h1, h2, h3 { color: #1f3a60 !important; }
.item-title { font-weight: 600; color: #1f3a60; font-size: 1.02rem; margin-bottom: -0.4rem; }
[data-testid="stExpander"] summary p { font-weight: 600; color: #1f3a60; }
[data-testid="stCaptionContainer"] { color: #6e7680; }
</style>"""


@st.cache_resource
def get_registry() -> Registry:
    return load_registry()


def _on_type_change(registry: Registry) -> None:
    """Picking a franchise type jumps to that type's first location and first standard."""
    type_id = st.session_state["type_id"]
    st.session_state["location_id"] = registry.locations_for(type_id)[0].id
    st.session_state["standard_id"] = registry.standards_for_type(type_id)[0].standard_id


def _scope(loc: Location, standards: Standards) -> str:
    """Widget keys are scoped to location + standard so drafts never mix."""
    return f"{loc.id}_{standards.standard_id}"


def _widget_keys(loc: Location, standards: Standards) -> list[str]:
    sc = _scope(loc, standards)
    keys = [f"notes_{sc}", f"photo_{sc}", f"decision_{sc}", f"decnote_{sc}"]
    for item in standards.items:
        keys += [f"mark_{sc}_{item.id}", f"cmt_{sc}_{item.id}"]
    return keys


def _restore_draft(loc: Location, standards: Standards) -> None:
    """Streamlit forgets widgets that are off-screen, so bring this location's draft back."""
    draft = st.session_state.get("drafts", {}).get(_scope(loc, standards), {})
    for key in _widget_keys(loc, standards):
        if key not in st.session_state and key in draft:
            st.session_state[key] = draft[key]


def _save_draft(loc: Location, standards: Standards) -> None:
    """Merge, not replace: a widget that isn't on screen this run keeps its saved value."""
    ss = st.session_state
    draft = ss.setdefault("drafts", {}).setdefault(_scope(loc, standards), {})
    draft.update({k: ss[k] for k in _widget_keys(loc, standards) if k in ss})


def build_input(loc: Location, standards: Standards) -> AuditInput:
    ss = st.session_state
    sc = _scope(loc, standards)
    return AuditInput(
        checklist={
            item.id: ChecklistEntry(
                ss.get(f"mark_{sc}_{item.id}"), ss.get(f"cmt_{sc}_{item.id}", "")
            )
            for item in standards.items
        },
        notes=ss.get(f"notes_{sc}", ""),
        photo_description=ss.get(f"photo_{sc}", ""),
    )


def _feedback_box(fb: Feedback) -> None:
    lead = f'*"{fb.quote}"*  \n' if fb.quote else "Nothing is written for this Fail yet.  \n"
    st.warning(lead + fb.suggestion, icon="✏️")      # amber: something to add


def _flag_box(fl: Flag) -> None:
    st.info(f'Your text says "{fl.quote}". {fl.note}', icon="🔍")   # blue: worth a second look


def _gap_note(gap: Gap | None) -> None:
    if gap:
        st.caption(f":red[{gap.message}]")


def render_checklist(loc: Location, standards: Standards, gaps: list[Gap],
                     result: TriageResult | None, locked: bool = False) -> None:
    """Sections start collapsed. A section opens by itself when one of its items needs attention."""
    sc = _scope(loc, standards)
    unmarked = {g.item_id for g in gaps if g.field == ITEM}

    def attention(item_id: str) -> bool:
        return item_id in unmarked or bool(result and (result.feedback_for(ITEM, item_id) or result.flag_for(item_id)))

    for cat in standards.categories:
        with st.expander(cat.name, expanded=any(attention(i.id) for i in cat.items)):
            for item in cat.items:
                st.markdown(f'<div class="item-title">{html.escape(item.title)}</div>', unsafe_allow_html=True)
                st.caption(f"Standard: *{item.standard}*" + (f" *({item.na_hint})*" if item.na_hint else ""))
                st.radio(
                    f"Mark for {item.title}",
                    MARKS,
                    index=None,
                    key=f"mark_{sc}_{item.id}",
                    horizontal=True,
                    label_visibility="collapsed",
                    disabled=locked,
                )
                if item.id in unmarked:
                    st.caption(":red[Needs a mark.]")
                st.text_input(
                    "Comment",
                    key=f"cmt_{sc}_{item.id}",
                    placeholder="What did you see? Where, and when?",
                    disabled=locked,
                )
                if result:
                    if fb := result.feedback_for(ITEM, item.id):
                        _feedback_box(fb)
                    if fl := result.flag_for(item.id):
                        _flag_box(fl)
                st.divider()


def _load_example(loc: Location, standards: Standards, ex: Example) -> None:
    """Fill the form with the example visit and start this location's review from scratch."""
    ss = st.session_state
    sc = _scope(loc, standards)
    for item_id, mark in ex.marks.items():
        ss[f"mark_{sc}_{item_id}"] = mark
        ss[f"cmt_{sc}_{item_id}"] = ex.comments.get(item_id, "")
    ss[f"notes_{sc}"], ss[f"photo_{sc}"] = ex.notes, ex.photo
    for key in (f"decision_{sc}", f"decnote_{sc}", *[k for k in ss if str(k).startswith(f"sev_{sc}_")]):
        ss.pop(key, None)
    ss.setdefault("drafts", {}).pop(sc, None)
    ss.setdefault("issued", {}).pop(sc, None)
    ss.setdefault("reviews", {})[sc] = ReviewState()


GUIDE = """1. **Pick the location** (Wolf Creek Golf Club is a real place with live Google reviews), or load the example visit.
2. **Mark every checklist item** and write what you saw for each Fail, plus the visit notes and photo description.
3. **Click Review input.** The AI reads your notes against the brand standard. If a note is vague, it says what to add,
   right next to that field. Edit each of those fields, then click Review input again: later reviews only check
   what you changed.
4. **Read the draft:** findings, corrective actions with deadlines, and what customers say on Google, side by side.
   Then choose the audit status yourself.
5. **Click Generate compliance assessment** to download the PDF for the franchisee and the JSON record for the
   compliance team."""


def render_guide(loc: Location, standards: Standards, audit: AuditInput, locked: bool) -> None:
    with st.expander("How to use this demo", expanded=False, icon="💡"):
        st.markdown(GUIDE)
        st.caption("The AI never decides the audit status, adds or removes a finding, or sets a deadline. "
                   "Those come from your marks and the standard's rules.")
        ex = load_example(standards)
        if ex:
            st.button("Load example visit", on_click=_load_example, args=(loc, standards, ex), disabled=locked,
                      help="Reopen the assessment to edit first." if locked else
                           "Fills the form with a sample visit, one note left vague on purpose. Replaces what is there.")


def _review_state(sc: str) -> ReviewState:
    return st.session_state.setdefault("reviews", {}).setdefault(sc, ReviewState())


def main() -> None:
    st.set_page_config(page_title="Field Audit Intelligence", page_icon="✅", layout="centered")
    registry = get_registry()
    ss = st.session_state

    if "type_id" not in ss:
        ss["type_id"] = registry.default_location.type_id
        ss["location_id"] = registry.default_location.id
        ss["standard_id"] = registry.standards_for_type(ss["type_id"])[0].standard_id

    st.markdown(CSS, unsafe_allow_html=True)
    st.title("Field Audit Intelligence")
    st.caption("Record the visit, review it with the AI assistant, then issue the compliance assessment. "
               "New here? Open the sidebar (» at the top left) for how to use this demo and an example visit.")

    types = registry.types()
    col_type, col_std = st.columns(2)
    with col_type:
        st.selectbox(
            "Franchise type",
            [t for t, _ in types],
            format_func=dict(types).get,
            key="type_id",
            on_change=_on_type_change,
            args=(registry,),
        )
    available = registry.standards_for_type(ss["type_id"])
    if ss.get("standard_id") not in [a.standard_id for a in available]:
        ss["standard_id"] = available[0].standard_id
    with col_std:
        st.selectbox(
            "Scoring standard",
            [a.standard_id for a in available],
            format_func={a.standard_id: a.standard_name for a in available}.get,
            key="standard_id",
        )
    options = registry.locations_for(ss["type_id"])
    st.selectbox(
        "Field location",
        [o.id for o in options],
        format_func=lambda i: registry.location(i).name,
        key="location_id",
    )
    loc = registry.location(ss["location_id"])
    standards = registry.standard(ss["type_id"], ss["standard_id"])
    sc = _scope(loc, standards)
    _restore_draft(loc, standards)
    st.markdown(f"**{loc.name}** · {loc.address}")
    st.caption(f"Scoring against: {standards.brand} · {standards.version}")
    st.caption(":red[*] Required")

    audit = build_input(loc, standards)
    fp = audit.fingerprint()
    state = _review_state(sc)
    status = state.status(fp)
    gaps = precheck(audit, standards)
    shown_gaps = gaps if state.clicked else []
    result = (visible_feedback(state, state.outcome.result(audit, standards), audit)
              if status == FEEDBACK else None)
    issued = ss.setdefault("issued", {}).get(sc)
    locked = bool(issued and issued["fp"] == fp and status == PASSED)

    def field_gap(name: str) -> Gap | None:
        return next((g for g in shown_gaps if g.field == name), None)

    with st.sidebar:
        render_guide(loc, standards, audit, locked)
    st.subheader("1. Checklist :red[*]")
    st.markdown("Mark every item Pass, Fail or N/A.\n"
                "- :green[**Pass**] means it meets all standards for the item.\n"
                "- :red[**Fail**] means it does not.\n"
                "- :gray[**N/A**] means it doesn't apply to this location.")
    st.caption("The grey *Standard* line under each item is the brand's wording, for reference.")
    if locked:
        st.info("This assessment has been issued, so the form is locked. Reopen it below to make "
                "changes; re-issuing creates a new version.", icon="🔒")
    render_checklist(loc, standards, shown_gaps, result, locked)

    st.subheader("2. Notes :red[*]")
    st.text_area(
        "Notes from the visit *",
        key=f"notes_{sc}",
        height=140,
        disabled=locked,
        placeholder="What you saw, where, and when. Specifics help the review.",
    )
    _gap_note(field_gap(NOTES))
    if result and (fb := result.feedback_for(NOTES)):
        _feedback_box(fb)

    st.text_area(
        "Photo description (stands in for a photo) *",
        key=f"photo_{sc}",
        height=100,
        disabled=locked,
        placeholder="Describe what a photo would show.",
    )
    _gap_note(field_gap(PHOTO))
    if result and (fb := result.feedback_for(PHOTO)):
        _feedback_box(fb)

    st.divider()
    left = summarize(gaps, len(standards.items))
    if st.button("Review input", type="primary", disabled=locked,
                 help=f"Still needed: {left}" if left else None):
        review(state, audit, standards, fetch)
        st.rerun()

    if shown_gaps:
        st.caption(f":red[Before the review can run: {summarize(shown_gaps, len(standards.items))}]")
    elif status == FEEDBACK:
        if state.blocked and result and result.feedback:
            st.warning("Edit each field marked ✏️ before continuing. Vague input can't be kept as it is, "
                       "because the franchisee needs to know exactly what to fix.")
        elif result and result.needs_attention:
            st.warning(
                f"A few details would make this clearer for the franchisee (review {state.rounds} of "
                f"{MAX_FEEDBACK_ROUNDS}). Each field shows what to add. Edit those fields and click "
                "Review input again."
                + (" A note on a Pass or N/A mark is only a prompt to double-check: you can keep the mark."
                   if result.flags else "")
            )
        else:
            st.caption("All the suggested fields have been edited. Click Review input to check them.")
        if state.outcome and state.outcome.error:
            st.caption(f"AI review unavailable: {state.outcome.error.message} "
                       "These suggestions come from the built-in checks only.")
    elif status == PASSED and locked:
        st.divider()
        if render_issued(issued["record"]):      # True when "Reopen to edit" was clicked
            ss["issued"].pop(sc, None)
            st.rerun()
    elif status == PASSED:
        st.divider()
        report = render_draft(audit, loc, standards, state, sc)
        st.divider()
        if st.button("Generate compliance assessment", type="primary", disabled=report.decision is None,
                     help="Choose your decision in section 3 first." if report.decision is None else None):
            history = ss.setdefault("issued_history", {}).setdefault(sc, [])
            record = build_record(report, audit, version=len(history) + 1, issued_at=datetime.now(VISIT_TZ),
                                  supersedes=history[-1]["record_id"] if history else None)
            history.append(record)
            ss["issued"][sc] = {"fp": fp, "record": record}
            st.rerun()

    render_sidebar()   # last, so it reflects any AI call made during this run
    _save_draft(loc, standards)


main()
