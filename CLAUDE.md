# Field Audit Intelligence: Project Memory

## Mission
A proof-of-concept AI assistant for BroadPeak franchise field audits. It helps a field consultant turn raw audit input into a standardized, evidence-backed compliance assessment, adds customer sentiment from public Google reviews as separate context, and drafts a constructive corrective action plan for the franchisee. The consultant approves everything before the franchisee sees it.

## Example location
Wolf Creek Golf Club, 3000 Union Rd SW, Atlanta, GA 30331.

## Assessment requirements (source of truth)
Input
- Checklist responses, free-text consultant notes, and a written description standing in for a photo.

Output (for every run)
1. Structured findings summary tied to audit categories: cleanliness, safety, signage, operating procedure adherence.
2. Severity/risk rating per finding.
3. Franchisee-facing corrective action plan with suggested deadlines.
4. Clarifying questions when input is vague or incomplete.

Google Places reviews
- Resolve the location and pull its reviews through the Places API (New).
- Keep reviews from roughly the last 3 months. Focus on negative or low-rating reviews.
- Summarize recurring themes with the LLM. Link a theme to an audit category only where the link is plausible. Never claim causation. (Example: reviews with "dirty" comes under Cleanliness audit category, "slow-service" comes under operational procedure category)
- The API returns only a handful of recent reviews. Design around the limitations of it and state it in the UI and README.

Note: the Places API only returns a handful of the most recent reviews per location
(Google does not expose a full review history through the API), so factor that constraint
into your design.

Key questions the design must answer
1. Who is the primary user in the moment (the consultant during the visit) and who reads the report afterward (the franchisee)?
2. When does the AI make a determination, and when does it flag for human judgment?
3. How does the system avoid asserting a violation the input doesn't support?
4. How does it handle thin input such as "floor looked a little dirty"?
5. Will the prompts and config hold across hundreds of locations with different brand standards?
6. How much weight do a few public reviews get against a trained consultant's findings, and how is that weighting shown?
7. What are the cost and latency trade-offs of the model choice and the number of calls per visit?
8. What audit trail is needed before a franchisee can be held to a plan the AI produced?

## Guardrails (non-negotiable)
- Evidence-first: every finding cites its source (checklist item, note, description, or review).
- No fabrication: if the input doesn't support a finding, don't create one. Ask.
- Ask, don't assume: vague input produces a clarifying question, never a guessed finding.
- Confidence: every finding has high, medium, or low confidence, plus a "needs human verification" flag when evidence is weak.
- Reviews are context, not evidence. Label them "customer sentiment," keep them separate from "audit findings," and never let them alone set a severity.
- Hedged language: "appears to," "consistent with," "needs verification." No absolute claims.
- No final decisions: the AI never issues penalties, scores that bind, or final determinations. A human approves before anything goes to the franchisee.
- Tone: constructive and respectful. The franchisee is a partner, not a suspect.
- Config-driven standards: brand and location standards live in versioned config files, not hard-coded in prompts.
- Audit trail per run: input, prompt version, model name and version, config version, output, and the human decision.
- Secrets: API keys only from environment variables. Never commit or log them.
- Provider-agnostic LLM: an OpenAI-compatible interface configured by environment variables, defaulting to a local open-source model.

## Working agreements
- Design before code. Build one feature at a time. Get approval at each design gate.
- Every feature needs tests, including edge cases: vague input, empty input, and few or no reviews.
- Keep decisions and their reasons in the design document, not only in chat.
- Don't add features outside the requirements above without asking.

## Definition of done (for the whole POC)
- A working link that runs the full flow on the Wolf Creek sample audits.
- Tests pass, including the edge cases.
- The README covers setup, the Places limit, assumptions, and deployment.
- The design document answers all eight key questions.
- The two-page summary is ready.
