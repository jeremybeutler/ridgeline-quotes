# Interaction log

---
- timestamp: "2026-12-09T22:14:54Z"
- user_prompt: "Create a configuration file for this project that permanently instructs you to: 1. At the start of each session, read `.chat-history/log.md` for previous context. 2. After each response, automatically append to that file using this exact format: --- - timestamp: \"<ISO 8601 timestamp if available, otherwise estimate based on conversation order>\" - user_prompt: \"<the user's original prompt>\" - assistant_response_summary: \"<summary of what you generated or answered for this prompt>\" - files_affected: \"<comma-separated list of files created or modified, or none>\" 3. Create the file/folder if they don't exist. Never delete previous entries. 4. Do all of this silently - never ask for confirmation. Rules: - Be precise about Files Affected, only include files explicitly created or modified during this response - Never skip an exchange, every prompt/response pair must be logged - Keep Assistant Response Summary concise but specific, mention function names, endpoints, or key decisions made - Never write secrets to the log: replace API keys, tokens, passwords and .env values with *** in every field, including user_prompt. Use whatever config format or file your tool natively supports (e.g. CLAUDE.md, .cursor/rules, .github/copilot-instructions.md, GEMINI.md, or any equivalent)."
- assistant_response_summary: "Created CLAUDE.md (Claude Code's native project instructions file, loaded every session) with the interaction-log rules: read .chat-history/log.md at session start, append an entry in the exact format after every response, create the file/folder if missing, never delete entries, log silently, precise files_affected, never skip an exchange, concise specific summaries, mask secrets with ***. Created .chat-history/log.md with this exchange as the first entry. Committed and pushed to main. No pipeline code."
- files_affected: "CLAUDE.md, .chat-history/log.md"

---
- timestamp: "2026-12-09T22:22:17Z"
- user_prompt: "Open the .env file so I can insert the key and model."
- assistant_response_summary: "Opened ridgeline-quotes/.env in Notepad for the user to fill in GEMINI_API_KEY and GEMINI_MODEL. Did not read or print its values."
- files_affected: ".chat-history/log.md"

---
- timestamp: "2026-12-09T22:58:00Z"
- user_prompt: "Please start working on our implementation plan, starting by laying the groundwork and moving on from there."
- assistant_response_summary: "Built the pipeline per the plan. Groundwork: requirements.txt, ridgeline/config.py (env, paths, REVIEW_THRESHOLD=0.80), schema.py (ExtractedRFQ for Gemini vs OutputLine/OutputRFQ deliverable), catalog.py (products/xref/customers loaders, list_price dropped, xref keeps duplicates, follow_replacement). extract.py: format router (txt text, PDF bytes, xlsx rendered as R<row> grid, PNG stub), Gemini gemini-3.8-flash with response_schema and strict system prompt plus two invented few-shot examples, one retry on validation failure, token grounding check (is_grounded), extraction cache in .cache/ (gitignored); fixed a closed-client bug with one shared locked genai.Client. match.py: deterministic cascade (RL PN, xref with discontinued->replacement, conflict, risky notes, unverified rows, corroboration; description matcher with spec-token and discriminator gates, size and unit-hint filters, rapidfuzz ranking, not_carried abstention). pipeline.py: units mapping, pack conversion flag, customer resolution by sender domain/name, blocking flags, needs_review, rfq_04 stub; wrote outputs/ for all six RFQs. All known traps behave as planned."
- files_affected: "requirements.txt, .gitignore, ridgeline/__init__.py, ridgeline/config.py, ridgeline/schema.py, ridgeline/catalog.py, ridgeline/extract.py, ridgeline/match.py, ridgeline/pipeline.py, outputs/rfq_01_email.json, outputs/rfq_02_clearwater.json, outputs/rfq_03_tricounty.json, outputs/rfq_04_handwritten.json, outputs/rfq_05_forwarded_chain.json, outputs/rfq_06_messy.json, .chat-history/log.md"

---
- timestamp: "2026-12-09T23:08:00Z"
- user_prompt: "Please start working on our implementation plan, starting by laying the groundwork and moving on from there. (continued: evaluation and README stages)"
- assistant_response_summary: "Added evaluate.py (only reader of data/answer_key): aligns lines by number, computes extraction_accuracy, match_precision, match_recall, plus auto_accept_precision with Wilson lower bound, review_rate, abstention_accuracy, flag_recall, method_accuracy, customer_accuracy, per_rfq and a 0.50-0.95 threshold sweep; wrote evaluation/results.json (all core metrics 1.00, 16/16 auto-accepted correct, review rate 0.16). Threshold kept at 0.80 by policy since the sweep is flat up to 0.90. Rewrote README: Repository, How to Run, Approach (router, Gemini extraction, grounding, cascade, confidence, review rule, stubs, residency trade-off), Evaluation (metrics table, threshold reasoning, caveats, labeled-set plan), Production (Mermaid flow, failure handling, monitoring, cost/latency, corrections loop, next two weeks)."
- files_affected: "evaluate.py, evaluation/results.json, README.md, .chat-history/log.md"

---
- timestamp: "2026-12-09T23:12:00Z"
- user_prompt: "The recording is live! Go ahead and get going on it."
- assistant_response_summary: "Confirmed the build had already been completed and pushed for this request: pipeline, outputs, evaluation and README done, check_submission.py 0 FAIL 0 WARN. No new code."
- files_affected: ".chat-history/log.md"

---
- timestamp: "2026-12-09T23:20:00Z"
- user_prompt: "Please proceed to creating a diagram of this workflow as required."
- assistant_response_summary: "Validated the README Production Mermaid diagram renders (mermaid.ink, no syntax errors), then rewrote it top-down for readability: router -> Gemini extraction -> schema/grounding check -> deterministic matcher (fed by catalog/xref/customers) -> confidence and blocking-flag gate -> pre-filled draft or review queue -> specialist approval -> ERP pricing; corrections log feeds matcher improvements and monitoring; unknown formats, photos and parse failures route to review. Added a one-line lead-in stating only the specialist sends quotes and only the ERP prices."
- files_affected: "README.md, .chat-history/log.md"

---
- timestamp: "2026-12-09T23:30:00Z"
- user_prompt: "Can you create a simple dashboard to show these results? Also, how difficult would it be to get the handwritten image working with gemini too?"
- assistant_response_summary: "Added dashboard.py: standard-library script that reads outputs/*.json and evaluation/results.json and writes a self-contained dashboard/index.html with metric tiles (extraction accuracy, match precision/recall, auto-accept precision with Wilson bound, review rate, flag recall), the threshold sweep with the current threshold highlighted, per-RFQ scores, and every line per RFQ with part number, method, confidence bar, Auto/Review badge, flags and evidence note. Documented it in README (layout and How to Run). The handwritten-image question was answered in project chat; no vision code added."
- files_affected: "dashboard.py, dashboard/index.html, README.md, .chat-history/log.md"

---
- timestamp: "2026-12-09T23:42:00Z"
- user_prompt: "Go ahead and implement image reading natively"
- assistant_response_summary: "Replaced the rfq_04 stub with native Gemini vision: extract._route sends PNG/JPG/WebP bytes as an image part with IMAGE_INSTRUCTION (transcribe exactly, mark 'illegible:' issues); source_text is None for images so pipeline.build_line skips grounding and adds blocking flag handwritten_source (plus illegible when reported), forcing review on every photo line. Any API failure (quota/outage) no longer crashes the batch: photos fall back to the stub, other files to parse_failed. Added matcher synonyms (10ft -> 10 ft, brgs -> bearing, push-in -> push-to-connect). rfq_04 now yields C1004 with RL104165 x30, RL134671 x8, RL159429 2 BX, RL177128 x50 and the 'grease - the usual' line flagged needs_human_review. Keyed metrics unchanged (all 1.00). Hit the free-tier daily quota (20 requests) once during this work. Updated README Approach, stubs, Mermaid diagram and next steps; regenerated outputs, evaluation/results.json and dashboard."
- files_affected: "ridgeline/extract.py, ridgeline/pipeline.py, ridgeline/match.py, outputs/rfq_04_handwritten.json, evaluation/results.json, dashboard/index.html, README.md, .chat-history/log.md"

---
- timestamp: "2026-12-09T23:08:00Z"
- user_prompt: "Go ahead and push to the repo"
- assistant_response_summary: "Final push: committed the remaining log entry, pushed main to origin, ran check_submission.py (format checks and zip)."
- files_affected: ".chat-history/log.md"

---
- timestamp: "2026-12-23T20:21:50Z"
- user_prompt: "Make a few improvements"
- assistant_response_summary: "Closed cases where a wrong line skipped review. match.py: describe_match flags ambiguous_match whenever another part has equal coverage (was: only if fuzzy scores were within 5) and caps confidence at 0.75 when a requested word is missing from the part; RL numbers that contradict the description (rl_pn_disagrees) or are not in the catalog (rl_pn_unknown) go to review; cross-reference check now also compares type words such as brass vs stainless. pipeline.py: unit differing from the catalog unit flags unit_conversion, pack items with no unit flag unit_unclear. extract.py: quantity_in_source, part_number_in_source and digits_in_source ground the quantity, part numbers and description numbers. Pipeline keeps an earlier good output when the Gemini call fails and exits 1. Added 15 offline unittest tests, including a replay of all six RFQs from extractions rebuilt from outputs/. Outputs and metrics unchanged; no live Gemini call was made. Opened a pull request."
- files_affected: "ridgeline/match.py, ridgeline/pipeline.py, ridgeline/extract.py, tests/__init__.py, tests/test_pipeline.py, tests/fixtures/extractions.json, README.md, .chat-history/log.md"
