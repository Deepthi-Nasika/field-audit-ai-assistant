"""The draft compliance assessment, and the AI plumbing shared with the review step."""
from __future__ import annotations

import html
import threading
import time
from datetime import datetime, timezone

import pandas as pd
import streamlit as st

from engine import llm, places, review_themes, triage
from engine.guardrails import Finding, with_consultant_severity
from engine.llm import GroqError
from engine.models import AuditInput
from engine.registry import Location
from engine.report import DECISIONS, ActionItem, Report, build_report
from engine.review import VISIT_TZ, Outcome, ReviewState, retry, review
from engine.scoring import APPROVED, CONDITIONAL, REJECTED, score
from engine.issue import file_stem, franchisee_report, to_json_bytes
from engine.pdf_report import build_pdf
from engine.places import PlacesError, in_window
from engine.review_themes import CustomerFeedback, sample_line, weight_label
from engine.standards import Standards

SESSION_CALL_CAP = 12     # AI calls one visitor can make in a session
SHARED_TTL_S = 24 * 3600  # Google reviews and their themes are reused by every visitor for a day
APP_DAILY_CAP = 300      # AI calls all visitors together can make per day (protects the free tier)
NO_RETRY = ("no_key", "session_cap", "app_cap", "auth", "model")
NOT_SENT = ("no_key", "quota", "session_cap", "app_cap")   # errors raised before anything reached Groq

STATUS_COLOR = {APPROVED: "green", CONDITIONAL: "orange", REJECTED: "red"}
SEVERITY_COLOR = {"critical": "red", "high": "red", "medium": "orange", "low": "gray"}
GAP_LABEL = "Detail not recorded, needs follow-up"


@st.cache_resource
def _app_usage() -> dict:
    """Shared by every visitor of this app process: today's date and AI calls made so far."""
    return {"day": "", "calls": 0, "lock": threading.Lock()}


def _today() -> str:
    return datetime.now(VISIT_TZ).date().isoformat()


def app_calls_today() -> int:
    u = _app_usage()
    return u["calls"] if u["day"] == _today() else 0


def _start_ai_call() -> GroqError | None:
    """Check both caps and reserve one call. Returns the reason if the call must not be made."""
    if st.session_state.get("llm_calls", 0) >= SESSION_CALL_CAP:
        return GroqError("session_cap", f"You've used the {SESSION_CALL_CAP} AI reviews available in this session. "
                                        "Scoring still works, and you can refresh the page to start a new session.")
    u = _app_usage()
    with u["lock"]:
        if u["day"] != _today():
            u["day"], u["calls"] = _today(), 0
        if u["calls"] >= APP_DAILY_CAP:
            return GroqError("app_cap", f"The demo has used its {APP_DAILY_CAP} AI calls for today (shared by "
                                        "all visitors). Scoring still works, and the limit resets at midnight ET.")
        u["calls"] += 1
    return None


def _end_ai_call(error: GroqError | None = None) -> None:
    """Count the call for this session, or give the shared reservation back if nothing reached Groq."""
    if error is not None and error.kind in NOT_SENT:
        u = _app_usage()
        with u["lock"]:
            u["calls"] = max(0, u["calls"] - 1)
        return
    st.session_state["llm_calls"] = st.session_state.get("llm_calls", 0) + 1


def fetch(audit: AuditInput, standards: Standards) -> Outcome:
    """One AI review, within the session and app-wide caps. Never raises."""
    if blocked := _start_ai_call():
        return Outcome(error=blocked)
    try:
        with st.spinner("Reviewing your input against the standards…"):
            run = triage.run_triage(audit, standards)
        _end_ai_call()
        return Outcome(run=run)
    except GroqError as e:
        _end_ai_call(e)
        return Outcome(error=e)


def render_sidebar() -> None:
    with st.sidebar:
        st.markdown("**AI usage**")
        st.caption(f"Model: {llm.MODEL}")
        st.caption(f"This session: {st.session_state.get('llm_calls', 0)} of {SESSION_CALL_CAP} AI reviews")
        st.caption(f"Whole demo today: {app_calls_today()} of {APP_DAILY_CAP} AI calls")
        st.caption(f"Allowance: {llm.GUARD.quota.summary()}")
        st.markdown("**Google reviews**")
        st.caption(f"Google calls this session: {st.session_state.get('google_calls', 0)} "
                   "(reviews are saved for 24 hours, so most visits make none)")


def _severity_label(f: Finding) -> str:
    if f.severity is None:
        return ":gray[severity not rated]"
    return f":{SEVERITY_COLOR[f.severity]}[{f.severity}]"


def _due(a: ActionItem) -> str:
    if a.due_at is None:
        return "Deadline to be set by the consultant (severity not rated)"
    return f"Due within {a.finding.deadline_hours} hours: by {a.due_at:%a %d %b %Y, %I:%M %p} ET"


def _render_header(r: Report) -> None:
    st.subheader("Draft compliance assessment")
    st.caption("Draft for your review. Nothing is shared with the franchisee until you generate it.")
    st.markdown(
        f"**{r.location.name}** · {r.location.address}  \n"
        f"{r.standards.type_name} · {r.standards.standard_name} · {r.standards.brand} · version {r.standards.version}  \n"
        f"Visit: {r.visit_at:%a %d %b %Y, %I:%M %p} ET"
    )


def _render_score(r: Report) -> None:
    sc = r.score
    st.markdown("#### 2. Score")
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Score", "Not scorable" if sc.pct is None else f"{sc.pct:.1f}%")
    c2.metric("Pass", sc.passed)
    c3.metric("Fail", sc.failed)
    c4.metric("N/A", sc.na)
    st.caption(f"Score = Pass ÷ (Pass + Fail). N/A is left out. Minimum to pass: {sc.min_pass_pct:g}%.")
    st.dataframe(
        pd.DataFrame([{"Category": c.name, "Pass": c.passed, "Fail": c.failed, "N/A": c.na,
                       "Score": "n/a" if c.pct is None else f"{c.pct:.0f}%"} for c in sc.categories]),
        hide_index=True, width="stretch",
    )


def _render_decision(r: Report, sc_key: str) -> None:
    sc = r.score
    st.markdown("#### 3. Audit status")
    if sc.suggested_status:
        st.markdown(f"Scoring rules suggest: :{STATUS_COLOR[sc.suggested_status]}[**{sc.suggested_status}**]")
    else:
        st.markdown("Scoring rules suggest: **none** (nothing to score)")
    for reason in sc.reasons:
        st.caption(reason)
    st.radio("Your decision *", DECISIONS, index=None, key=f"decision_{sc_key}", horizontal=True)
    st.caption("The final decision is yours. The AI does not choose it.")
    st.text_area("Quick notes on your decision (optional)", key=f"decnote_{sc_key}", height=80,
                 placeholder="For example, a re-visit date or what you discussed with the manager on site.")
    if r.differs_from_rules:
        st.caption(f":orange[Your decision differs from the rules' suggestion ({sc.suggested_status}). "
                   "A quick note on why helps the franchisee and the audit record.]")


SEVERITY_CHOICES = ("low", "medium", "high")


def _severity_picker(f: Finding, sc_key: str, deadlines: dict) -> None:
    """The consultant confirms or changes the severity. Critical items keep the standard's rule."""
    if f.severity_source == "rule":
        st.caption("Severity: **critical**, set by the standard's rule for this item (can't be changed here).")
        return
    ai = f.suggested_severity if f.severity_source == "consultant" else f.severity
    st.selectbox(
        "Severity (your call)", SEVERITY_CHOICES, key=f"sev_{sc_key}_{f.item_id}",
        index=SEVERITY_CHOICES.index(ai) if ai in SEVERITY_CHOICES else None,
        placeholder="Choose a severity", format_func=lambda s: f"{s} ({deadlines[s]} h to fix)",
        help="The deadline follows the standard's timeline for the severity you choose.")
    st.caption(f"AI suggested: {ai}." if ai else "The AI didn't suggest a severity: please choose one.")


def _render_actions(r: Report, sc_key: str, standards: Standards) -> None:
    st.markdown("#### 4. Corrective action plan")
    if not r.actions:
        st.write("No items were marked Fail, so no corrective actions are needed.")
        return
    st.caption("One action per item marked Fail, most urgent first. Quotes are the consultant's own words. "
               "You confirm or change each severity; critical items keep the standard's rule, and every "
               "deadline follows the standard's timeline.")
    for n, a in enumerate(r.actions, 1):
        f = a.finding
        by = {"rule": "set by rule", "ai": "suggested by AI", "consultant": "set by you"}.get(f.severity_source, "")
        with st.container(border=True):
            st.markdown(f"**{n}. {f.item_title}** · {a.category} · {_severity_label(f)}" + (f" ({by})" if by else ""))
            _severity_picker(f, sc_key, standards.deadline_hours)
            st.markdown(f"**{_due(a)}**")
            st.markdown(f"*What was found:* {f.summary}")
            for q in f.evidence:
                st.markdown(f"> {q}")
            if f.needs_detail:
                st.caption(f":orange[{GAP_LABEL}]")
            st.markdown(f"*What to fix:* {f.what_to_fix}")
            st.markdown("*Steps:*\n" + "\n".join(f"{i}. {s}" for i, s in enumerate(f.steps, 1)))
            st.markdown(f"*Done when:* {f.done_when}")
            if f.action_source != "ai":
                st.caption("Action wording taken from the standard.")


def _render_flags(r: Report) -> None:
    if not r.flags:
        return
    st.markdown("#### Worth a second look")
    st.caption("Places where the written notes may not match a mark. Nothing here changes a mark or the score.")
    for fl in r.flags:
        st.markdown(f"**{fl.item_title}** (marked {fl.mark}): \"{fl.quote}\"")
        st.caption(fl.note)


def _render_observations(r: Report) -> None:
    st.markdown("#### 6. Consultant observations")
    st.markdown("**Notes from the visit**")
    st.write(r.notes)
    st.markdown("**Photo description**")
    st.write(r.photo_description)


def _render_trail(r: Report, state: ReviewState, audit: AuditInput, standards: Standards) -> None:
    t = r.ai
    if t.model:
        note = f"AI review: {t.model} · prompt {t.prompt_version} · {t.reviewed_at}."
        if t.dropped_quotes:
            note += (f" {t.dropped_quotes} quote(s) the AI offered were set aside because "
                     "they don't appear in the consultant's text.")
        if t.tone_replaced:
            note += f" {t.tone_replaced} AI wording(s) were replaced with neutral text."
        st.caption(note)
        return
    st.caption(f"AI review unavailable: {t.error} The score, status and deadlines don't depend on it.")
    e = state.outcome.error if state.outcome else None
    if e and e.kind not in NO_RETRY and st.button("Try the AI review again"):
        retry(state)
        review(state, audit, standards, fetch)
        st.rerun()


@st.cache_resource
def _shared() -> dict:
    """Process-wide store: every visitor shares one Google fetch and one theme call per day."""
    return {}


def _fresh(key):
    hit = _shared().get(key)
    return hit[1] if hit and time.time() - hit[0] < SHARED_TTL_S else None


def _store(key, value):
    _shared()[key] = (time.time(), value)
    return value


def _google_place(loc: Location):
    key = ("place", loc.id)
    cached = _fresh(key)
    if cached:
        return cached
    ss = st.session_state
    with st.spinner("Checking recent Google reviews…"):
        place_id = loc.place_id
        if not place_id:
            ss["google_calls"] = ss.get("google_calls", 0) + 1
            place_id = places.find_place_id(f"{loc.name}, {loc.address}")
        ss["google_calls"] = ss.get("google_calls", 0) + 1
        found = places.fetch_reviews(place_id, fetched_at=datetime.now(timezone.utc).isoformat(timespec="seconds"))
    return _store(key, found)


def load_customer_feedback(loc: Location, standards: Standards, visit_at: datetime) -> CustomerFeedback:
    """Google reviews for this location, filtered to the 3 months before the visit, plus AI themes."""
    if not loc.live_reviews:
        return CustomerFeedback("demo", "Live Google reviews are shown for real locations only. This is a demo entry.")
    try:
        place = _google_place(loc)
    except PlacesError as e:
        return CustomerFeedback("unavailable", e.message)

    recent, older, undated = in_window(place.reviews, visit_at)
    base = dict(status="ok", place=place, recent=tuple(recent), older=older, undated=undated)
    readable = [rv for rv in recent if rv.text]
    if not readable:
        return CustomerFeedback(**base, message="None of the reviews Google shared are from the last 3 months.")

    key = ("themes", place.place_id, tuple((rv.ref, rv.text) for rv in readable),
           standards.type_id, standards.standard_id, standards.version, review_themes.PROMPT_VERSION)
    run = _fresh(key)
    if run is None:
        if blocked := _start_ai_call():
            return CustomerFeedback(**base, themes_error=f"{blocked.message.split(' Scoring')[0]} "
                                                         "Review themes weren't read.")
        try:
            with st.spinner("Reading the reviews for recurring themes…"):
                run = review_themes.run_themes(readable, standards)
            _end_ai_call()
            _store(key, run)
        except GroqError as e:
            _end_ai_call(e)
            return CustomerFeedback(**base, themes_error=e.message)
    return CustomerFeedback(**base, themes=tuple(run.result.themes), themes_run=run)


def _render_theme(t) -> None:
    badge = (f":orange[Recurring: {t.review_count} reviews]" if t.recurring
             else ":gray[1 review, not a pattern]")
    st.markdown(f"{t.summary} {badge}")
    for m in t.mentions:
        rv = m.review
        who = f"[{rv.author}]({rv.review_uri})" if rv.review_uri else rv.author
        st.markdown(f'> "{m.quote}"  \n> {weight_label(rv)} · {rv.relative_time or "date not shown"} · {who}')


def _render_customers(r: Report) -> None:
    cf = r.customers
    st.markdown("#### 5. What customers are saying (Google reviews)")
    if cf is None or cf.status != "ok":
        st.write(cf.message if cf else "Google reviews weren't checked.")
        return
    p = cf.place
    rating = f"{p.rating:.1f}★ overall from {p.rating_count} reviews. " if p.rating and p.rating_count else ""
    st.markdown(f"{rating}{sample_line(cf)}")
    st.caption(review_themes.WEIGHT_NOTE)

    if cf.themes_error:
        st.caption(f"Review themes unavailable: {cf.themes_error} The reviews are listed below.")
    elif not cf.recent:
        st.write(cf.message)
    elif not cf.themes:
        st.write("No complaints or critical remarks in the recent reviews Google shared.")
    else:
        by_cat: dict[str, list[ActionItem]] = {}
        for a in r.actions:
            by_cat.setdefault(a.finding.category_id, []).append(a)
        rows = [c for c in r.standards.categories if cf.themes_for(c.id)]
        head_l, head_r = st.columns(2)
        head_l.caption("IN-PERSON AUDIT (strong evidence)")
        head_r.caption("CUSTOMERS ON GOOGLE (weak evidence, a small sample)")
        for c in rows:
            st.markdown(f"**{c.name}**")
            left, right = st.columns(2)
            found = by_cat.get(c.id, [])
            with left:
                if found:
                    for a in found:
                        st.markdown(f"Fail: {a.finding.item_title} · {_severity_label(a.finding)}")
                else:
                    st.markdown(":gray[No Fail marked in this category.]")
            with right:
                for t in cf.themes_for(c.id):
                    _render_theme(t)
            st.caption("Possible link: customers raised the same topic as this finding. It is not a cause or proof."
                       if found else "Customers raised this, but no Fail was marked here. Worth a look on the next visit.")
        other = cf.themes_for(None)
        if other:
            st.markdown("**Other customer comments** (no matching audit category)")
            for t in other:
                _render_theme(t)

    with st.expander(f"The {len(p.reviews)} reviews Google shared"):
        for rv in p.reviews:
            stars = f"{rv.rating}★" if rv.rating is not None else "no rating"
            date = rv.published.strftime("%d %b %Y") if rv.published else "date not shown"
            recent = "last 3 months" if rv in cf.recent else "older, not used"
            who = f"[{rv.author}]({rv.author_uri})" if rv.author_uri else rv.author
            link = f" · [view on Google Maps]({rv.review_uri})" if rv.review_uri else ""
            st.markdown(f"**{stars}** · {date} ({recent}) · {who}{link}")
            st.caption(rv.text[:400] + ("…" if len(rv.text) > 400 else ""))
        st.caption(f"Reviews and ratings from [Google Maps]({p.maps_uri})." if p.maps_uri else "Reviews from Google Maps.")
    if cf.themes_run:
        st.caption(f"Review themes: {cf.themes_run.model} · prompt {cf.themes_run.prompt_version}.")


def render_draft(audit: AuditInput, location: Location, standards: Standards,
                 state: ReviewState, sc_key: str) -> Report:
    """The draft uses the review's stored AI result: it never makes another AI call."""
    ss = st.session_state
    outcome = state.outcome or Outcome()
    customers = load_customer_feedback(location, standards, state.passed_at)
    choices = {k[len(f"sev_{sc_key}_"):]: v for k, v in ss.items()
               if isinstance(k, str) and k.startswith(f"sev_{sc_key}_")}
    result = with_consultant_severity(outcome.result(audit, standards), choices, standards)
    report = build_report(
        audit, location, standards, score(audit, standards), result,
        state.passed_at, ss.get(f"decision_{sc_key}"), ss.get(f"decnote_{sc_key}", ""),
        outcome.run, outcome.error, customers)
    _render_header(report)
    st.markdown("#### 1. Summary")
    st.write(report.summary)
    _render_score(report)
    _render_decision(report, sc_key)
    _render_actions(report, sc_key, standards)
    _render_flags(report)
    _render_customers(report)
    _render_observations(report)
    _render_trail(report, state, audit, standards)
    return report


# ---- the issued assessment ------------------------------------------------------

@st.cache_data(show_spinner=False)
def _pdf_bytes(record_json: bytes) -> bytes:
    import json
    return build_pdf(json.loads(record_json))


RISK_CSS = {"Critical": "#b0202d", "High": "#c45a00", "Medium": "#a67800", "Low": "#5a626c",
            "None": "#197346", "To be confirmed": "#6e7680"}
STATUS_BOX = {APPROVED: st.success, CONDITIONAL: st.warning, REJECTED: st.error}


def _cell(lines) -> str:
    return "<br>".join(html.escape(str(x)) for x in lines)


def _category_table(v: dict) -> str:
    """An HTML table, so long notes wrap and the risk column can be coloured."""
    head = ["Audit category", "Pass", "Fail", "N/A", "Score", "Risk", "Consultant notes"]
    if v["show_customers"]:
        head.append("What customers are saying")
    th = "".join(f'<th style="text-align:left;padding:6px 8px;color:#1f3a60;background:#eef3f9">{h}</th>'
                 for h in head)
    rows = []
    for c in v["categories"]:
        cells = [f"<b>{html.escape(c['category'])}</b>", c["passed"], c["failed"], c["na"], c["score"],
                 f'<b style="color:{RISK_CSS.get(c["risk"], "inherit")}">{html.escape(c["risk"])}</b>',
                 _cell(c["consultant_notes"])]
        if v["show_customers"]:
            cells.append(_cell(c["customers"]))
        rows.append("<tr>" + "".join(f'<td style="vertical-align:top;padding:6px 8px;'
                                     f'border-top:1px solid #dbe3ee">{x}</td>' for x in cells) + "</tr>")
    return (f'<table style="width:100%;border-collapse:collapse;font-size:0.85rem">'
            f"<tr>{th}</tr>{''.join(rows)}</table>")


def render_issued(r: dict) -> bool:
    """The franchisee's assessment, drawn from the same view as the PDF. Returns True if 'Reopen' was clicked."""
    v = franchisee_report(r)
    st.subheader("Compliance assessment")
    st.caption(f"Issued {r['issued_text']} · Record {r['record_id']} · version {r['version']}"
               + (f" (replaces {r['supersedes']})" if r.get("supersedes") else ""))

    data = to_json_bytes(r)
    stem = file_stem(r)
    c1, c2, c3 = st.columns(3)
    c1.download_button("Download PDF", _pdf_bytes(data), f"{stem}.pdf", "application/pdf", type="primary",
                       help="The report for the franchisee.")
    c2.download_button("Download audit record (JSON)", data, f"{stem}.json", "application/json",
                       help="The full record for the compliance team: AI trail, internal checks and a "
                            "SHA-256 of the content. Not for the franchisee.")
    reopen = c3.button("Reopen to edit")

    with st.container(border=True):
        st.markdown(f"**{v['location']}**  \n:gray[Standard: {v['standard']}]  \n"
                    f":gray[Visit: {v['visit']} · Issued: {v['issued']}]")
        box = STATUS_BOX.get(v["status"], st.info)
        box(f"**Audit status: {v['status']}**  \nScore: {v['score']}"
            + (f"  \n*Consultant's note:* {v['decision_note']}" if v["decision_note"] else ""))
        st.markdown("**Contents**  \n" + "  \n".join(
            f"{n}. [{t}](#section-{n})" for n, t in enumerate(v["sections"], 1)))

        sec = iter(enumerate(v["sections"], 1))

        def heading():
            n, t = next(sec)
            st.subheader(f"{n}. {t}", anchor=f"section-{n}", divider="blue")

        heading()   # 1. Summary
        st.write(v["summary"])
        if v["summary_actions"]:
            st.markdown(("**Action**" if len(v["summary_actions"]) == 1 else "**Actions**") + "\n"
                        + "\n".join(f"- {line}" for line in v["summary_actions"]))

        heading()   # 2. Severity/risk per category
        st.markdown(_category_table(v), unsafe_allow_html=True)
        if v["reviews_note"]:
            st.caption(v["reviews_note"] + (f" Source: [Google Maps]({v['maps_uri']})." if v["maps_uri"] else ""))

        heading()   # 3. Consultant observations
        st.markdown("**Notes from the visit**")
        st.write(v["observations"]["notes"])
        st.markdown("**Photo description**")
        st.write(v["observations"]["photo_description"])

        heading()   # 4. Corrective action plan
        if not v["actions"]:
            st.write("No items were marked Fail, so no corrective actions are needed.")
        for a in v["actions"]:
            with st.container(border=True):
                st.markdown(f"**{a['number']}. {a['problem']}** · :gray[{a['category']}]")
                sev = f'<b style="color:{RISK_CSS.get(a["severity"], "inherit")}">{html.escape(a["severity"])}</b>'
                steps = "".join(f"<li>{html.escape(x)}</li>" for x in a["steps"])
                fields = [("Problem", html.escape(a["detail"])), ("Severity", sev),
                          ("What to do", html.escape(a["what_to_do"])), ("By when", f"<b>{html.escape(a['by_when'])}</b>"),
                          ("Steps", f'<ol style="margin:0;padding-left:1.2rem">{steps}</ol>')]
                st.markdown('<div style="display:grid;grid-template-columns:6.5rem 1fr;gap:6px 12px">' + "".join(
                    f'<div style="color:#6e7680;font-weight:600">{k}</div><div>{val}</div>' for k, val in fields)
                    + "</div>", unsafe_allow_html=True)

        heading()   # 5. How this report was made
        st.write(v["how_made"])
        st.caption(v["questions"])
    return reopen
