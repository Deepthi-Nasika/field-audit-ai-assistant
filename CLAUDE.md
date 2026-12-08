# Field Audit Intelligence: Project Memory

## Project overview
- Type: Proof-of-concept.

## Context
- BroadPeak's franchise portfolio brands run recurring field audits against brand standards.
- Field consultants visit locations and score them on things like cleanliness, safety, signage, and operating procedure adherence.
- Problems in practice:
  - Different consultants interpret ambiguous standards differently.
  - Write-ups take too long to produce.
  - Franchisees don't always get a clear, defensible account of what needs to change and by when.
  - Findings are disconnected from other signals, such as what customers are already saying publicly about the location.

## Scenario
Leadership wants to test whether an AI agent can:
- Sit inside the field audit workflow.
- Help consultants complete audits faster.
- Standardize findings across locations.
- Cross-reference findings against recent public customer sentiment.

It must do all of this without:
- Fabricating findings.
- Overstating certainty.
- Eroding the franchisee's trust in the process.

## Example location
- Use Wolf Creek Golf Club in Atlanta as the example location for this exercise.
- Address: 3000 Union Rd SW, Atlanta, GA 30331.
- Google Maps listing: maps.google.com, Wolf Creek Golf Club, Atlanta.

## Your task
Design and build an AI-assisted field audit experience that takes raw audit input and produces a structured, standardized compliance assessment.

## Core functionality (required)
An LLM-powered system that:
1. Accepts audit input: checklist responses, free-text consultant notes, and/or a written description standing in for a photo.
2. Produces:
   - A structured findings summary.
   - A severity/risk classification per finding.
   - A franchisee-facing corrective action plan with suggested deadlines.
3. Asks clarifying questions when input is ambiguous or incomplete, rather than guessing at a finding.
4. A well-reasoned, novel interaction model

## Integration: Google Maps Reviews 
- Use the Google Maps Places API to pull recent public reviews for the location under audit.
- Surface any negative feedback from the last three months alongside the consultant's findings.
- Purpose: give the consultant, and downstream the franchisee, a fuller picture: not just what the checklist caught, but what customers have already been saying.
- Use Wolf Creek Golf Club as the target location for the POC.

Steps:
1. Look up the location's Place Details, by place_id or by resolving one from a name/address search, and pull its review data.
2. Filter to reviews from roughly the last three months.
3. Identify negative or low-rating reviews specifically.
4. Use the LLM to summarize recurring themes in the negative feedback
5. Connect each theme to relevant audit categories where there is a plausible link. Examples from the assessment:
   - Repeated "dirty" mentions relate to a cleanliness finding.
   - Repeated "slow service" mentions relate to an operations finding.
6. Do not overstate a causal connection that isn't there. Never claim causation.

Constraint (must be designed around and disclosed):
- The Places API only returns a handful of the most recent reviews per location.
- Google does not expose a full review history through the API.
- Factor this constraint into the design. How it is handled in the POC is part of what is evaluated.

## Key questions the design must answer
1. Who is the primary user in the moment: the field consultant during the visit, or the franchisee reading the report afterward? Design accordingly.
2. When should the AI make a determination on its own, and when should it flag a finding for human judgment instead?
3. How do you prevent the system from asserting a violation that the input doesn't actually support?
4. How do you handle ambiguous or thin input, such as a note like "floor looked a little dirty"?
5. How would the prompt structure and system design hold up across hundreds of franchise locations with different brand standards?
6. How much weight should a handful of public reviews carry against a trained consultant's in-person findings, and how do you communicate that weighting honestly?
7. What are the cost and latency tradeoffs of your model choice if every field visit could trigger several LLM calls plus an external API call?
8. What audit trail or explainability would this need before a franchisee could be held to a corrective action plan it produced?

## Guardrails from the assessment
- Do not fabricate findings. If the input does not support a violation, do not assert one.
- Do not overstate certainty.
- Do not treat reviews as proof of a violation. A review is weak evidence compared with an in-person inspection.
- Do not claim a causal link between a review and an audit finding unless the evidence actually supports it.
- Do not guess when input is ambiguous. Ask a question instead.
- Do not use a harsh or accusatory tone. The franchisee is a partner, not a suspect.
- Do not let the AI issue final penalties or decisions. Final judgment stays with humans.
- Do not build a huge system. Scope must fit a 3–5 hour POC.
- Do not ignore the Places API limit, and do not pretend there is full review history.
- Protect the franchisee's trust in the process.

RULES TO FOLLOW:
- Design before code. Build one feature at a time, with approval at each design gate.
- Every feature needs tests, including edge cases: vague input, empty input, and few or no reviews.
