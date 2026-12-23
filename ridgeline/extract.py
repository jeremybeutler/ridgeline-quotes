"""Stage 1-3: route the file, ask Gemini for line items, validate in code.

Gemini only reads. It returns ExtractedRFQ; it never sees the catalog, never
matches and never prices. Code then checks every line is grounded in the source.
"""
import json
import re
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional

from pydantic import ValidationError

from .catalog import norm_pn
from .config import GEMINI_MODEL, ROOT
from .schema import ExtractedRFQ

CACHE_DIR = ROOT / ".cache" / "extractions"

SYSTEM_PROMPT = """You extract line items from industrial-supply requests for quotation (RFQs).
You extract; you do not match, price, translate or correct anything.

Rules:
1. One line per requested item, in the order it appears. Delivery notes, terms, ship-to,
   signatures and bid headers are NOT items: put them in non_item_rows.
2. as_written: copy the item text verbatim from the source. For a table row, use the
   part-number cell followed by the description cell, separated by one space
   (just the description cell if there is no part number). For free text, copy the whole
   request line as it appears.
3. Copy part numbers exactly as written, including odd ones. RL###### numbers go in
   ridgeline_pn_written; any other supplier number (APX-..., NF-..., MRD...) in competitor_pn.
4. quantity is a number only when it is clearly stated for that item. If it is missing or
   vague ("a few", "some"), quantity is null. Never infer a quantity from a unit hint such as
   "we usually get boxes": write that in issues instead.
5. unit_raw is the unit exactly as written (ea, boxes, cases, PAIL, PR) or null.
6. In a forwarded or replied email chain, output the FINAL requested state after every
   amendment in later messages. Set amended=true and amendment_note on changed lines.
   Lines that later messages leave unchanged are kept as they were.
7. A reference to another line ("same as above but 1/2 in") sets refers_to_line (1-based)
   and resolved_description: the full description after applying the change.
8. A reference to anything outside the document ("same as last order", "the usual",
   "whatever you have") sets references_external_context=true.
9. Never output prices, totals or availability.

Example A (forwarded chain). Original: "- 4 hex keys 5mm". Later reply: "make the hex keys 6".
-> one line: as_written "4 hex keys 5mm", quantity 6, amended true,
   amendment_note "quantity changed from 4 to 6 in a later reply".
Example B (table). Row 1: "XY-100 | 2in gate valve | 5 | EA"; Row 2: " | same but 3in | 2 | EA".
-> line 2: as_written "same but 3in", description "same but 3in", refers_to_line 1,
   resolved_description "3in gate valve", quantity 2, unit_raw "EA".
"""


IMAGE_INSTRUCTION = (
    "This is a photo of a handwritten RFQ. Transcribe each requested item into as_written exactly as "
    "written (keep abbreviations and odd spellings). If a word or number is hard to read, give your best "
    "reading and add an issue starting with 'illegible:' naming it. Never guess a missing quantity. "
    "Put the customer's company name in customer_name_hint if it appears anywhere on the page."
)


@dataclass
class ExtractionResult:
    rfq_id: str
    data: Optional[ExtractedRFQ]
    source_text: Optional[str]          # None for images: nothing to ground against
    status: str = "ok"           # ok | unsupported_format | parse_failed
    note: Optional[str] = None
    errors: List[str] = field(default_factory=list)
    call_failed: bool = False    # Gemini was unreachable (no key, quota, outage): says nothing about the RFQ


# ---------------------------------------------------------------- Gemini client

_CLIENT = None
_LOCK = threading.Lock()


def _client():
    """The only place the provider is configured.
    Production: genai.Client(vertexai=True, project=..., location="us-central1") for US residency."""
    from google import genai
    import os
    global _CLIENT
    with _LOCK:  # one shared client: a temporary or duplicate one gets closed mid-request
        if _CLIENT is None:
            _CLIENT = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
    return _CLIENT


def _call_gemini(parts, extra: str = "") -> ExtractedRFQ:
    from google.genai import types
    cfg = dict(
        system_instruction=SYSTEM_PROMPT + extra,
        response_mime_type="application/json",
        response_schema=ExtractedRFQ,
    )
    try:
        cfg["thinking_config"] = types.ThinkingConfig(thinking_level="low")
        config = types.GenerateContentConfig(**cfg)
    except Exception:
        cfg.pop("thinking_config")
        config = types.GenerateContentConfig(**cfg)
    resp = _client().models.generate_content(model=GEMINI_MODEL, contents=parts, config=config)
    return ExtractedRFQ.model_validate(json.loads(resp.text))


# ---------------------------------------------------------------- format router

def _render_xlsx(path: Path) -> str:
    import openpyxl
    wb = openpyxl.load_workbook(path, data_only=True)
    out = []
    for ws in wb:
        out.append(f"## Sheet: {ws.title}")
        for row in ws.iter_rows():
            vals = ["" if c.value is None else str(c.value) for c in row]
            if any(vals):
                out.append(f"R{row[0].row}: " + " | ".join(vals))
    return "\n".join(out)


def _pdf_text(path: Path) -> str:
    import pdfplumber
    with pdfplumber.open(path) as pdf:
        return "\n".join(p.extract_text() or "" for p in pdf.pages)


def _route(path: Path):
    """Returns (status, gemini_parts, source_text_for_grounding)."""
    from google.genai import types
    ext = path.suffix.lower()
    if ext in (".txt", ".eml"):
        text = path.read_text(encoding="utf-8")
        return "ok", [text], text
    if ext == ".pdf":
        part = types.Part.from_bytes(data=path.read_bytes(), mime_type="application/pdf")
        return "ok", [part, "Extract the RFQ line items from this PDF."], _pdf_text(path)
    if ext in (".xlsx", ".xlsm"):
        text = _render_xlsx(path)
        return "ok", ["Spreadsheet rendered as rows (R<row>: cell | cell | ...):\n\n" + text], text
    if ext in (".png", ".jpg", ".jpeg", ".webp"):
        mime = {".png": "image/png", ".webp": "image/webp"}.get(ext, "image/jpeg")
        part = types.Part.from_bytes(data=path.read_bytes(), mime_type=mime)
        # No text layer to ground against: source None tells the pipeline to force review.
        return "ok", [part, IMAGE_INSTRUCTION], None
    return "unsupported_format", None, ""


# ---------------------------------------------------------------- grounding

_TOKEN = re.compile(r"[a-z0-9]+")


def is_grounded(as_written: str, source: str) -> bool:
    """Every word of as_written must appear in the source. Tolerates whitespace / cell joins,
    catches invented lines."""
    src = set(_TOKEN.findall(source.lower()))
    toks = _TOKEN.findall(as_written.lower())
    return bool(toks) and all(t in src for t in toks)


_NUMBER = re.compile(r"(?<![a-z0-9./])\d[\d,]*(?:\.\d+)?(?!\d|/|-\d)")
_NUMBER_WORDS = {w: i for i, w in enumerate(
    "one two three four five six seven eight nine ten eleven twelve".split(), 1)} | {"dozen": 12}


def quantity_in_source(quantity: float, source: str) -> bool:
    """The quantity must be written somewhere in the source, as a number of its own ("x4", "10ea",
    "1,000", "two"), not as part of a size or part number (the 42 in A42)."""
    text = re.sub(r"\bx(?=\d)", " ", source.lower())             # x4 -> 4
    found = {float(n.replace(",", "")) for n in _NUMBER.findall(text)}
    found |= {float(_NUMBER_WORDS[w]) for w in re.findall(r"[a-z]+", text) if w in _NUMBER_WORDS}
    return quantity in found


def part_number_in_source(pn: str, source: str) -> bool:
    return norm_pn(pn) in norm_pn(source)


def digits_in_source(text: str, source: str) -> bool:
    """Every number in a description the model wrote must be in the source: it is what we match on,
    so a 6205 copied as 6204 would otherwise become a confident wrong part."""
    return set(re.findall(r"\d+", text)) <= set(re.findall(r"\d+", source))


# ---------------------------------------------------------------- entry point

def extract(path: Path, use_cache: bool = True) -> ExtractionResult:
    """use_cache=False forces a fresh Gemini call (the cache only saves time and cost on reruns)."""
    rfq_id = path.stem
    status, parts, source = _route(path)
    if status != "ok":
        return ExtractionResult(rfq_id, None, source, status=status,
                                note=f"Unsupported file type {path.suffix}: routed to a specialist.")
    cache = CACHE_DIR / f"{rfq_id}.json"
    if use_cache and cache.exists():
        return ExtractionResult(rfq_id, ExtractedRFQ.model_validate_json(cache.read_text(encoding="utf-8")), source)
    errors = []
    for attempt in range(2):
        extra = "" if not errors else f"\n\nYour previous answer failed validation: {errors[-1]}. Fix it."
        try:
            data = _call_gemini(parts, extra)
            for ln in data.lines:  # drop list bullets the model copied ("- 20 ea ...")
                ln.as_written = re.sub(r"^\s*[-*•]\s+", "", ln.as_written).strip()
            CACHE_DIR.mkdir(parents=True, exist_ok=True)
            cache.write_text(data.model_dump_json(indent=1), encoding="utf-8")
            return ExtractionResult(rfq_id, data, source)
        except (ValidationError, json.JSONDecodeError, ValueError) as e:
            errors.append(str(e)[:500])
        except Exception as e:  # API down, quota, network: never crash the batch, hand it to a person
            reason = f"{type(e).__name__}: {str(e)[:120]}"
            if source is None:  # a photo we could not read: the RFQ falls back to the documented stub
                return ExtractionResult(rfq_id, None, source, status="stub", errors=[reason], call_failed=True,
                                        note="Handwritten photo: Gemini vision call failed (" + reason.split(".")[0]
                                             + "), so a specialist keys it in. Rerun the pipeline to read it.")
            return ExtractionResult(rfq_id, None, source, status="parse_failed", errors=[reason], call_failed=True,
                                    note=f"Extraction call failed ({reason.split('.')[0]}); whole RFQ goes to review.")
    return ExtractionResult(rfq_id, None, source, status="parse_failed", errors=errors,
                            note="Extraction failed schema validation twice; whole RFQ goes to review.")
