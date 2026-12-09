---
title: "Field Audit Intelligence: POC Summary"
---

**Live demo:** <https://field-audit-intelligence.streamlit.app/> · **Code and prompts:** <https://github.com/Deepthi-Nasika/field-audit-ai-assistant> · **Test location:** Wolf Creek Golf Club, Atlanta

## 1. Approach and workflow

**Problem.** Consultants interpret standards differently, write-ups are slow, and franchisees don't always get a clear, defensible list of what to fix and by when.

**Users.** The design centers on the **field consultant during or right after the visit**: the app catches vague input while the consultant can still check it. The **franchisee** gets the issued report afterwards.

| Step | What happens | Calls |
|-------------|------------------------------------------------------------|-----------|
| 1. Capture | Checklist (Pass / Fail / N/A + comment), visit notes, photo description. A completeness check blocks empty or placeholder text. | none (code) |
| 2. Review input | The AI drafts findings and actions from the consultant's words, says what is missing next to a vague field, and flags notes that contradict a Pass. At most 2 rounds; clicking again unchanged keeps the note as "to be confirmed". | 1 LLM call |
| 3. Rules | Score = Pass ÷ (Pass + Fail), 80% minimum. A Fail on a critical item gives Rejected. Critical severity and deadlines (24 / 48 / 72 h) come from the standard, not the AI. | none (code) |
| 4. Customer context | Google reviews; the AI groups complaints into themes per audit category, shown beside the findings as weak evidence. Cached per location per day. | 1 Places + 1 LLM call |
| 5. Decide and issue | The consultant chooses the status (an override needs a note). Generating freezes one record: a franchisee PDF and a JSON audit record. Reopening creates a new version. | none |

**Guardrails.** AI quotes are checked word for word against the consultant's text (unverifiable text is dropped); the AI can't add, remove or change a Fail; harsh and causal wording is replaced; with no evidence, actions come from the standard.

**Result.** A standardized report in minutes, tested live on Wolf Creek; 353 automated tests cover vague, empty and placeholder input, AI errors, and few or no reviews.

## 2. Google Places API caveat

- **What the API gives.** Place Details returns **at most 5 reviews**, picked by Google as "most relevant". There is no newest sort and no full history. For Wolf Creek, Google shared 5 of 382 reviews; 4 were from the last 3 months and none was rated 2★ or below. The complaints sat inside 4★ reviews, so the app reads critical remarks at any rating and labels them, e.g. "1 review, not a pattern".
- **How the POC handles it.** The sample size and the limit are shown on screen and in the report. Reviews never change a mark, the score, a deadline or the status, and a shared topic is worded as a possible link, never a cause.
- **Terms.** Google allows storing a place ID indefinitely but restricts caching other Places content such as reviews. The POC's 24-hour review cache and the review quotes kept in the JSON record are fine for a demo but need revisiting for production.
- **Production path.** Use the **Google Business Profile API**. The franchisor owns its verified locations, so it can read and store the full review history with dates. This needs Google's API approval.

## 3. Quick answers to the key questions

1. **Primary user?** The consultant, in the moment: fix weak input before leaving the site. The franchisee reads a partner-toned report with no AI internals.
2. **AI decides vs human?** The AI drafts wording, suggests non-critical severity, and flags vagueness or contradictions. Rules set the score, critical severity and deadlines. People set the marks and the final status, and the AI never issues a penalty.
3. **No unsupported violations?** Findings exist only for items the consultant marked Fail. Every quote is verified against the input, and anything unverifiable is dropped. With no evidence, the report says "to be confirmed" rather than inventing detail.
4. **Thin input** ("floor looked a little dirty")? A free check blocks empty or placeholder text. The AI then names the missing detail (where, what, how much) next to the field. If the consultant keeps the note, it is marked for follow-up instead of guessed at.
5. **Hundreds of locations and brands?** Each brand standard is a YAML file (items, critical flags, threshold, deadlines). The versioned prompt is generic and receives the standard. Adding a brand means adding a file. At scale, add per-brand evaluation sets.
6. **Weight of a few reviews?** Low. They sit in a separate "What customers are saying" column labelled public, not from the consultant, with the sample size shown. They never change the outcome.
7. **Cost and latency?** About 5 s and about $0.001 per AI review. Free checks run before any call, and themes are cached per location per day (§4).
8. **Audit trail?** Each issue freezes one record: inputs, model and prompt version, verified quotes, what came from the AI vs rules, the consultant's decision and override note, version history and a SHA-256 hash. Before holding a franchisee to it, add an acknowledgement and dispute step.

## 4. Cost and latency

Measured on the live services, using the example visit:

| Call | When | Latency | Tokens (in / out) | Cost per call |
|----------------------|----------------|--------|------------------|------------------|
| Completeness check | every click | < 0.1 s | none | $0 |
| Review input (Groq, `gpt-oss-120b`) | ≤ 2 per visit | 4.8 s | 1.7k / 0.8k | ≈ $0.001 |
| Place Details (Google) | 1 per location per day | 0.3 s | none | $0.025 (1,000 free per month) |
| Review themes (Groq) | 1 per location per day | 0.9 s | ≈ 1k / 0.35k (estimated) | ≈ $0.0006 |

- **Per visit:** under $0.03 at most, mostly the Google call.
- **At 500 locations a month:** about $1–2 for the LLM, and the Google calls stay inside the free tier.
- **Model choice:** Groq's `gpt-oss-120b` gives reliable JSON in about 5 s at low cost; a smaller model could handle the themes call.
- **Price basis:** Groq $0.15–0.33 per 1M input and $0.60–0.71 per 1M output tokens (published figures vary; the higher ones are used); Google Place Details Enterprise + Atmosphere $25 per 1,000 after 1,000 free a month.

## 5. Next steps and improvements

- **Sharper feedback:** ask only for details that change the finding or action (today it sometimes asks for extras, like a restock time); mark a kept vague comment "to be confirmed".
- **Production reviews:** the Business Profile API and the franchisor's own review store, replacing Places sampling.
- **Trust loop:** franchisee acknowledgement and dispute, re-visit tracking, and real photo upload with vision checks.
- **Quality:** about 50 labelled audits per brand to measure feedback precision and finding accuracy; track override rates.
- **Platform:** a database, sign-in and roles, and an admin screen for brand standards.
