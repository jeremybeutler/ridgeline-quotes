# Ridgeline Quote Desk

A pipeline that reads messy customer RFQs (email, PDF, Excel, forwarded chains, phone emails), matches each line item to a Ridgeline part number using the product catalog and the competitor cross-reference, and flags every uncertain line for a specialist. It drafts; a person approves. It never sees or writes a price.

## Repository

https://github.com/jeremybeutler/ridgeline-quotes

- `ridgeline/extract.py`: format router, Gemini extraction into a validated schema, grounding check
- `ridgeline/match.py`: deterministic matching cascade and confidence (no LLM)
- `ridgeline/pipeline.py`: units, customer, flags, review decision, writes `outputs/<rfq>.json`
- `ridgeline/schema.py`, `catalog.py`, `config.py`: schemas, reference-data loaders, settings
- `dashboard.py`: builds `dashboard/index.html` (metrics, threshold sweep, every line with confidence, status, flags and evidence)
- `evaluate.py`: the only code that reads `data/answer_key/`; writes `evaluation/results.json`
- `tests/`: offline tests, no Gemini key needed
- `outputs/`: one JSON per RFQ; `evaluation/results.json`: metrics
- `.env.example`: environment variable names; `.chat-history/log.md`: AI usage log

## How to Run

Python 3.10+.

```bash
pip install -r requirements.txt
cp .env.example .env            # then set GEMINI_API_KEY (GEMINI_MODEL defaults to gemini-3.8-flash)
python -m ridgeline.pipeline    # all RFQs in data/rfqs -> outputs/
python -m ridgeline.pipeline --fresh   # ignore the extraction cache in .cache/
python evaluate.py              # scores rfq_01..03 -> evaluation/results.json
python -m unittest              # offline tests: matching, units, review rules (no key needed)
python dashboard.py             # one-file HTML results view -> dashboard/index.html
python check_submission.py
```

If a Gemini call fails (no key, quota, outage), the pipeline keeps that RFQ's earlier output, says so, and exits with status 1.

## Approach

**The model reads, code decides, and the system abstains instead of guessing.**

### 1. Format router (code)
Emails go to Gemini as text, PDFs as the PDF itself, Excel as a row-numbered text grid (`R5: NF-220418 | 3/4 brass ball valve FP | 15 | EA |`). Photos (`rfq_04`, a handwritten list) go to Gemini as the image itself, with the same prompt and schema plus an instruction to transcribe exactly and mark hard-to-read words as `illegible`. There is no text layer to ground against and no labeled handwriting to measure vision on, so every photo line gets the blocking flag `handwritten_source` and goes to a person, with the proposed part pre-filled. If the vision call fails (quota, outage) and there is no earlier output to keep, the RFQ falls back to a one-line `stub` with the reason in `note`. Unknown file types fail loudly as `unsupported_format`.

### 2. Extraction (Gemini 3.8 Flash)
One call per RFQ with a Pydantic `response_schema` (`ExtractedRFQ`). The model only transcribes: `as_written`, quantity (null when missing or vague, never estimated), raw unit, RL / competitor numbers, description, "same as above" references, outside references ("same as last order"), thread amendments, and non-item rows. The system prompt tells it to output the final state of a forwarded chain and never to price anything; two few-shot examples use invented items so the evaluation stays honest. Code then validates: schema (one retry with the error, then the RFQ is marked `parse_failed` and goes to review), and a **grounding check** that every word of `as_written` is in the source, along with every part number and every number in the description we match on (`not_in_source` otherwise). The quantity must be written there as a number of its own (`quantity_not_in_source`), so 200 read from "20 ea" is caught. The check is against the whole document, so a quantity swapped between two lines would still pass. The deliverable schema is separate, so the model never fills a part number, confidence or review field.

### 3. Matching cascade (deterministic, no LLM)
1. **Ridgeline number** written in the line: exact catalog lookup (0.98). Discontinued parts follow `replaced_by`. A number whose catalog part contradicts the written description is flagged `rl_pn_disagrees`; a number not in the catalog is flagged `rl_pn_unknown` and the remaining steps suggest a part.
2. **Cross-reference**, not trusted blindly: a discontinued target follows its replacement and is flagged `discontinued_replaced` (APX-HF-JIC08-90: RL150432 -> RL120374); duplicate rows (NF-610338) become `xref_conflict`; notes like "close sub", "pkg qty differs", "check thickness" drop confidence to 0.75 unless the RFQ description corroborates the target (0.90); a never-verified row loses 0.05; a target whose specs or type words (brass vs stainless) disagree with the RFQ description is capped at 0.50 and flagged `xref_disagrees` (the guard for bad rows like APX-PO-7965).
3. **Description**: every **spec token** in the request (6204, 2RS, A42, 1/2-13, 150, 10 micron, 214) must appear in the catalog description, and type words (brass vs 316 stainless, 2RS vs ZZ, cellulose vs glass fiber, disposable vs cut-resistant) must agree. That single rule separates the near-twins. Survivors are ranked with rapidfuzz; a unit hint ("boxes") prefers the product sold in that unit. No survivor means `not_carried` (chlorine test kit, forklift tires), never the nearest neighbour. Confidence is 0.60 + 0.30 x word coverage, capped at 0.92, at most 0.75 when the request has no numbers, at most 0.75 when a requested word is missing from the part ("1/2 brass check valve" is not a ball valve), and at most 0.60 when another part covers the request equally well (`ambiguous_match`): "#40 roller chain" fits both the chain and its connecting link, and text similarity alone does not get to choose.
4. **Outside context** ("same grease as last order") is not matched: `needs_human_review`, with the plausible candidate in `note`.

### 4. Review decision
`needs_review = confidence < 0.80 OR any blocking flag` (substitution, conflict, not carried, missing quantity, unit conversion, ambiguity, part-number mismatch, ungrounded line or quantity, handwritten source, stub). `note` holds the evidence trail for the reviewer. Units map to the catalog set (boxes -> BX, PAIL -> EA); a missing unit takes the catalog unit, except for items sold in packs. There, a quantity that is clearly pieces (rfq_06: "300" bolts sold in boxes of 100) keeps EA and flags `unit_conversion` with "3 BX?" in the note, and a smaller one ("50 bolts": 50 pieces or 50 boxes?) flags `unit_unclear`. A stated unit that differs from the catalog's also flags `unit_conversion`. Customers resolve from the sender's email domain, then the company name.

### Stubs and trade-offs
- **Photo RFQ** is read by Gemini vision, but every line is forced to review until vision accuracy is measured on real labeled photos. rfq_04 reads as 6205-2RS x30, A48 belts x8, #40 chain 2 boxes, 3/8 push-to-connect elbows x50, and "grease - the usual" left for a person.
- **Order history** is not in the data, so "same as last order" / "the usual" is always flagged.
- **Review screen**: the JSON draft stands in for it.
- **Data residency**: this demo calls Gemini through an AI Studio key, which does not pin a region. Production calls the same model on Vertex AI in a US region; it is a one-line change in `extract._client()`.

## Evaluation

`python evaluate.py` scores `outputs/` for rfq_01 to rfq_03 against the answer key (19 lines: 17 expect a part, 2 expect null). Lines are aligned by line number.

| Metric | Value | Definition |
|---|---|---|
| extraction_accuracy | 1.00 | quantity and unit both correct |
| match_precision | 1.00 | correct parts / parts we proposed (a part on a null-expected line counts against us) |
| match_recall | 1.00 | correct parts / expected parts (17) |
| auto_accept_precision | 1.00 (16/16) | correct parts among lines with `needs_review: false`; **the business number** |
| review_rate | 0.16 | 3 of 19 lines go to a person (grease, discontinued substitution, chlorine kit) |
| abstention_accuracy, flag_recall, method_accuracy, customer_accuracy | 1.00 | refused to guess on both null lines; the key's flags present; cascade picked the key's method; customer right |

### Threshold choice: 0.80
The sweep in `results.json` shows 100% auto-accept precision at every threshold from 0.50 to 0.90 on this set: every line under 0.90 is already held by a blocking flag, so the keyed data cannot separate thresholds below 0.90. I set **0.80 by policy**: it auto-accepts exact numbers (0.98), clean cross-references (0.90 to 0.95) and fully specified description matches (0.90), and holds uncorroborated risky xref rows and number-free description matches (0.75), which this key does not exercise. The asymmetry drives it: a wrong bearing shipped costs a return, a re-ship and trust; a review costs about 30 seconds.

### Caveats
16/16 correct still has a 95% Wilson lower bound of 0.81. Three RFQs prove the traps are handled, not that the threshold is calibrated. rfq_05 and rfq_06 have no key; I checked them by hand (5 HP motor RL110322 x2, gaskets x40, food-grade grease RL184696; RL142504 with a unit-conversion flag, disposable gloves RL153354, NF-778812 `xref_missing`).

The key does not exercise look-alike parts, pack sizes or misread numbers, so `tests/` covers those with invented lines. The tests also replay all six RFQs through matching and review and compare them with `outputs/`. The replay starts from extractions rebuilt from those outputs, so it says nothing about how well Gemini reads.

### Growing the labeled set
Back-label from history: pair past RFQs with the quotes specialists actually sent (the approved quote is the label), about 300 RFQs from the last 6 months, stratified by format, customer and competitor. Two specialists double-label 50 to measure agreement. Every reviewer correction in production becomes a labeled line and every failure a regression case. Split by time and keep a frozen holdout; recalibrate the threshold per match method once there are a few hundred RFQs.

## Production

Only the specialist approval step can send a quote, and only the ERP supplies prices. Corrections flow back into matching and the threshold, not into the model.

```mermaid
flowchart TD
    A["RFQ arrives<br/>email, PDF, Excel, photo"] --> B["Format router"]
    B --> C["Gemini on Vertex AI, US region<br/>extract line items to schema"]
    C --> D{"Schema valid<br/>and grounded?"}
    D -->|yes| E["Deterministic matcher<br/>RL number, then xref, then description"]
    R[("Catalog, cross-reference,<br/>customers")] --> E
    E --> F{"Confidence at or above threshold<br/>and no blocking flag?"}
    F -->|yes| G["Draft line, pre-filled"]
    F -->|no| Q["Review queue<br/>line flagged with evidence"]
    B -->|unknown format| Q
    C -->|photo lines: forced review| Q
    D -->|no, after 1 retry| Q
    G --> H["Specialist reviews and approves quote"]
    Q --> H
    H --> I["ERP adds prices and sends quote"]
    H --> J[("Corrections log")]
    J -->|"new xref rows, synonyms,<br/>labels, threshold recalibration"| E
    J --> K["Monitoring and alerts<br/>override rate, review rate, failures, cost"]
```

### When extraction fails or a new format arrives
A schema failure gets one retry with the error; then the whole RFQ goes to the review queue with the original attached, and the specialist works it the way they do today. Nothing is dropped. An unknown file type is marked `unsupported_format`. There are no layout templates to break (the RPA bot's failure mode); the grounding check catches invented lines, and a rising validation-failure rate per sender is the early warning that a format changed.

### Monitoring and alerts
- Override rate on auto-accepted lines (a reviewer changed a line we did not flag): alert above 2% in a week, the threshold is too loose.
- Review rate: alert on a 10-point jump from the weekly baseline.
- Parse failures above 5% of RFQs a day; model errors or 429s; p95 latency over 30 s.
- Unmatched competitor numbers ranked by frequency: the weekly to-do list for the cross-reference owner.
- Cost per day, and the pinned model version (rerun the eval before any model change).

### Cost and latency
One Gemini call per RFQ, about 4k input and 1.5k output tokens: roughly $0.02 per RFQ at list price, $0.05 with a long PDF or a retry. At about 400 RFQs a week that is $10 to $20 a week against roughly 75 minutes of specialist time per RFQ today. Gemini takes 3 to 15 s, matching under 100 ms; it runs when the email arrives, so the draft is ready before anyone opens it.

### How corrections improve it
Every review edit is stored as (original line, corrected line, reviewer, reason). A corrected competitor number becomes a proposed cross-reference row that a data owner approves; repeated description misses become synonyms; repeated extraction misses become few-shot examples, checked against the eval before release. Corrections join the labeled set and the threshold is recalibrated monthly per match method. The model is never fine-tuned on the fly.

### With two more weeks
Measure photo extraction on a labeled set of real photos, then lift forced review for photos where it earns it; customer order history so "same as last order" resolves to a suggestion; an optional LLM re-ranker that only chooses among the top catalog candidates on low-confidence lines; a cross-reference cleanup (NF-610338 duplicate, APX-PO-7965, 12 never-verified rows); unit-of-measure conversion rules.
