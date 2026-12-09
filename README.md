# Field Audit Intelligence (POC)

An AI-assisted field audit for franchise locations. A field consultant records a visit, the AI
checks the input against the brand standard and asks for missing detail, and the app issues a
standardized compliance assessment, with recent Google reviews shown alongside as context.

**Live demo:** https://field-audit-intelligence.streamlit.app/ · **Written summary:** [PDF](docs/Field-Audit-Intelligence-Summary.pdf) · [Word](docs/Field-Audit-Intelligence-Summary.docx) · **Main prompts:** [PDF](docs/Field-Audit-Intelligence-Prompts.pdf) · [Word](docs/Field-Audit-Intelligence-Prompts.docx) · **Example location:** Wolf Creek Golf Club, 3000 Union Rd SW, Atlanta, GA 30331

## Try it in a minute

1. Open the demo, open the sidebar (» at the top left) and click **Load example visit**, or mark the checklist yourself.
2. Click **Review input**. One note ("Floor looked a little dirty") is vague on purpose, so the app says what to add
   right next to it. Edit each flagged field and click again: vague input can't be kept as it is.
3. Read the draft: findings, corrective actions with deadlines, and Google reviews side by side. Confirm or change
   each severity, then choose the audit status.
4. Click **Generate compliance assessment** and download the PDF (for the franchisee) or the JSON record (for the compliance team).

The demo runs on Groq's free tier, which allows about 3 AI reviews a minute across all visitors. If you see
"try again in a minute", that limit was reached; nothing is lost.

## How it works

| Step | What runs | Calls |
|---|---|---|
| Completeness check | Plain code: every item marked, notes and photo description written | none |
| Review input | LLM reads the notes against the standard, writes findings and actions, flags vague text. A rule also flags any short, hedged Fail comment ("a little dirty") in case the AI misses it | 1 Groq call per changed input |
| Edit flagged fields | Review won't continue while a flagged field is unchanged. The next review only asks about fields you edited; a field that already passed stays accepted (at most 2 rounds) | 1 Groq call per round |
| Google reviews | Places API (New): Place Details for the saved place_id, cached 24h for all visitors | 0–1 Google call |
| Review themes | LLM groups complaints from recent reviews and links them to audit categories | 1 Groq call, cached with the reviews |
| Score, severity of critical items, deadlines, status suggestion | Plain code from the standard's rules | none |
| Severity and status | The consultant confirms or changes each severity (not critical items) and chooses the status | none |
| Issue | Freezes one record. The screen, PDF and JSON are all built from it | none |

**Guardrails.**
- Every AI quote is checked word for word against the consultant's text, and anything unverifiable is dropped.
- The AI cannot add, remove or change a Fail.
- Critical severity and all deadlines come from rules; the consultant confirms every other severity.
- Vague input gets a question and must be edited before the draft; it is never guessed at.
- Consultant text is treated as data: an instruction typed into the notes is ignored.
- Harsh or causal wording is replaced.
- The consultant always chooses the audit status.
- Reviews never change a mark, the score or a deadline.

**Google limit.** The Places API returns at most 5 reviews per place, picked by Google as "most relevant". It
returns no full history and no "newest" sort. The app filters those 5 to the last 3 months, labels the sample
size on screen, and treats reviews as weak evidence next to the in-person audit.

## Design answers: the 8 key questions

1. **Primary user.** The field consultant, during or right after the visit. The form, the feedback and the draft
   are built for them. The franchisee sees only the issued report: short, partner-toned, with no AI internals.
2. **AI decision vs. human judgment.** The AI only drafts: summaries, corrective actions, a suggested severity and
   questions about vague input. Rules set the score, critical severity, deadlines and a suggested status. The
   consultant confirms each severity and chooses the final status. A note that contradicts a Pass mark becomes a
   gentle "worth double-checking" flag, never a finding.
3. **No unsupported violations.** Findings exist only for items the consultant marked Fail; the AI can't add,
   remove or change one. Every quote is checked word for word against the consultant's text. Instructions typed
   into the notes are ignored, and harsh or causal wording is replaced.
4. **Thin input** ("floor looked a little dirty"). The app asks one specific question next to that field
   ("Say where it was and what exactly you saw…"). A plain-code rule catches short, hedged Fail comments every
   time, and the review won't continue until each flagged field is edited. Later reviews only ask about the
   fields that were edited, so a field that already passed is never questioned again.
5. **Hundreds of locations, different standards.** Standards are data: one YAML file per brand standard (items,
   critical flags, deadlines). The prompt is generic and receives the standard, so adding a brand is adding a file.
   Every record stores the standard version and prompt version.
6. **Weight of reviews.** Context only. They never change a mark, the score, a deadline or the status. The
   screen shows the sample size ("Google shared 5 of 382"), labels single mentions "1 review, not a pattern", and
   calls a shared topic "a possible link, not a cause". The franchisee report says the comments come from
   customers on Google, not from the consultant.
7. **Cost and latency.** `openai/gpt-oss-120b` on Groq: about 2–5 s and roughly $0.001 per review (about 1.7k
   tokens in, 0.8k out). A visit makes 1–2 reviews plus one review-themes call; Google is called at most once per
   location per day (cached). At 5,000 locations: about $30 a month for AI and about $225 for Google; the free
   tier's per-minute limit means a paid plan at that scale. A larger model would add cost and wait for little
   gain, because the rules do the deciding.
8. **Audit trail.** Each issued assessment freezes one JSON record: the input as entered, its fingerprint, model
   and prompt version, timestamps, quotes set aside, who set each severity (rule, AI or consultant, with the AI's
   suggestion), the deadline basis, the decision and its note, and a version number that links to the record it
   replaces. Before a franchisee is held to it: sign-in so the record names the consultant, tamper-evident storage,
   and a step for the franchisee to acknowledge or dispute.

## Next steps

- **AI monitoring in production:** log every AI call (model, prompt version, latency, tokens, errors). Track how
  often consultants change the AI's severity, edit after feedback or keep a flagged mark, and alert on spikes in
  quotes set aside, wording replaced or timeouts. Review a sample of issued reports each week, and re-run a fixed
  set of labelled audits before any prompt or model change.
- **Full review history:** connect the franchisor's Google Business Profile account instead of the 5-review sample.
- **Franchisee response:** acknowledge or dispute a finding before any deadline applies.
- **Real photos:** upload photos and check them against the notes.
- **Ready for many brands:** accuracy tests on about 50 past audits per brand; a database, sign-in and user roles.

## Where things are

- `app.py`: the consultant's screen. `assessment_view.py`: the draft, Google section and issued report.
- **Prompts:**
  - `engine/triage.py` (`SYSTEM_PROMPT`, the input review)
  - `engine/review_themes.py` (`SYSTEM_PROMPT`, the review themes)
- `engine/guardrails.py`: checks applied to every AI reply. `engine/scoring.py`: score and status rules.
- `engine/issue.py`: the audit record and the franchisee view. `engine/pdf_report.py`: the PDF.
- `standards/*.yaml`: one file per brand standard. Add a file to add a standard, no code change.
- `data/locations.yaml`: locations. `data/example_visits.yaml`: the example visit.

## Run it locally

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .streamlit/secrets.toml.example .streamlit/secrets.toml   # then paste your keys into it
streamlit run app.py
```

Keys: `GROQ_API_KEY` (free tier at console.groq.com) and `GOOGLE_PLACES_API_KEY` (Places API (New)
enabled). `secrets.toml` is git-ignored. Never commit keys. Without a Google key the app still works and
says reviews are unavailable.

## Tests

```bash
pytest -q
```

All AI and Google calls are faked in tests, so they run offline and cost nothing. The 368 tests cover
vague, empty and placeholder input, the hedge rule, blocked unchanged clicks, later reviews that only ask
about edited fields, consultant severity changes,
AI errors and timeouts, made-up quotes, and few or no reviews.

Live checks (real Groq and Google calls, December 2026): the example visit end to end, a critical food-safety
Fail (severity set by rule, 24-hour deadline), harsh wording in a comment (kept out of the report), an
instruction typed into the notes (ignored), and a note contradicting a Pass mark (gentle flag, not a finding).
