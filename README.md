# Field Audit Intelligence (POC)

An AI-assisted field audit for franchise locations. A field consultant records a visit, the AI
checks the input against the brand standard and asks for missing detail, and the app issues a
standardized compliance assessment, with recent Google reviews shown alongside as context.

**Live demo:** https://field-audit-intelligence.streamlit.app/ · **Written summary:** [PDF](docs/Field-Audit-Intelligence-Summary.pdf) · [Word](docs/Field-Audit-Intelligence-Summary.docx) · **Main prompts:** [PDF](docs/Field-Audit-Intelligence-Prompts.pdf) · [Word](docs/Field-Audit-Intelligence-Prompts.docx) · **Example location:** Wolf Creek Golf Club, 3000 Union Rd SW, Atlanta, GA 30331

## Try it in a minute

1. Open the demo and click **Load example visit** (in "How to use this demo"), or mark the checklist yourself.
2. Click **Review input**. One note is vague on purpose, so the AI says what to add right next to it.
   Edit it, or click again unchanged to keep it and mark the gap for follow-up.
3. Read the draft: findings, corrective actions with deadlines, and Google reviews side by side. Choose the audit status.
4. Click **Generate compliance assessment** and download the PDF (for the franchisee) or the JSON record (for the compliance team).

## How it works

| Step | What runs | Calls |
|---|---|---|
| Completeness check | Plain code: every item marked, every Fail described | none |
| Review input | LLM reads the notes against the standard, writes findings and actions, flags vague text | 1 Groq call |
| Google reviews | Places API (New): Place Details for the saved place_id, cached 24h for all visitors | 0–1 Google call |
| Review themes | LLM groups complaints from recent reviews and links them to audit categories | 1 Groq call, cached with the reviews |
| Score, severity of critical items, deadlines, status suggestion | Plain code from the standard's rules | none |
| Issue | Freezes one record. The screen, PDF and JSON are all built from it | none |

**Guardrails.**
- Every AI quote is checked word for word against the consultant's text, and anything unverifiable is dropped.
- The AI cannot add, remove or change a Fail.
- Critical severity and all deadlines come from rules.
- Harsh or causal wording is replaced.
- The consultant always chooses the audit status.
- Reviews never change a mark, the score or a deadline.

**Google limit.** The Places API returns at most 5 reviews per place, picked by Google as "most relevant". It
returns no full history and no "newest" sort. The app filters those 5 to the last 3 months, labels the sample
size on screen, and treats reviews as weak evidence next to the in-person audit.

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

All AI and Google calls are faked in tests, so they run offline and cost nothing. The suite covers
vague, empty and placeholder input, AI errors, and few or no reviews.
