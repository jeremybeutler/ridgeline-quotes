"""End to end: extract -> validate -> match -> confidence/review -> outputs/<rfq>.json.

Never reads data/answer_key/. Never emits a price.
Run:  python -m ridgeline.pipeline            (all RFQs in data/rfqs)
      python -m ridgeline.pipeline --fresh    (ignore the extraction cache)
"""
import argparse
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Optional

from rapidfuzz import fuzz

from . import catalog
from .config import CATALOG_UNITS, OUTPUT_DIR, REVIEW_THRESHOLD, RFQ_DIR
from .extract import (ExtractionResult, digits_in_source, extract, is_grounded, part_number_in_source,
                      quantity_in_source)
from .match import Match, match_line
from .schema import ExtractedLine, OutputLine, OutputRFQ

# Any of these forces a person to look, whatever the confidence.
BLOCKING_FLAGS = {
    "needs_human_review", "discontinued_replaced", "xref_conflict", "xref_disagrees", "not_carried",
    "xref_missing", "quantity_missing", "unit_unclear", "unit_conversion", "not_in_source",
    "parse_failed", "stub", "ambiguous_match", "unsupported_format", "handwritten_source",
    "rl_pn_unknown", "rl_pn_disagrees", "quantity_not_in_source",
}

UNIT_MAP = {
    "ea": "EA", "each": "EA", "pc": "EA", "pcs": "EA", "piece": "EA", "pieces": "EA",
    "pail": "EA", "pails": "EA",                      # catalog sells oil per 5 gal pail
    "bx": "BX", "box": "BX", "boxes": "BX",
    "pk": "PK", "pack": "PK", "packs": "PK", "pkg": "PK",
    "cs": "CS", "case": "CS", "cases": "CS",
    "rl": "RL", "roll": "RL", "rolls": "RL",
    "pr": "PR", "pair": "PR", "pairs": "PR",
    "ft": "FT", "feet": "FT", "foot": "FT",
}


PACK = re.compile(r"(box|pack|case) of (\d+)")


def map_unit(raw: Optional[str]):
    """Returns (catalog_unit or None, recognised?)."""
    if not raw:
        return None, True
    key = raw.strip().lower().rstrip(".")
    if key.upper() in CATALOG_UNITS:
        return key.upper(), True
    return UNIT_MAP.get(key), key in UNIT_MAP


# ---------------------------------------------------------------- customer

def resolve_customer(sender_email: Optional[str], name_hint: Optional[str]):
    custs = catalog.customers().values()
    compact = lambda s: re.sub(r"[^a-z0-9]", "", s.lower())
    if sender_email and "@" in sender_email:
        label = sender_email.split("@", 1)[1].split(".")[0]
        best = max(custs, key=lambda c: fuzz.partial_ratio(label, compact(c.name)))
        if fuzz.partial_ratio(label, compact(best.name)) >= 85:
            return best.customer_id, best.name
    if name_hint:
        best = max(custs, key=lambda c: fuzz.WRatio(name_hint, c.name))
        if fuzz.WRatio(name_hint, best.name) >= 85:
            return best.customer_id, best.name
    return None, None


# ---------------------------------------------------------------- one line

def build_line(n: int, ex: ExtractedLine, lines, source: Optional[str]) -> OutputLine:
    flags, notes = [], []
    description = ex.resolved_description or ex.description
    if ex.refers_to_line and ex.resolved_description:
        notes.append(f"refers to line {ex.refers_to_line}, read as '{ex.resolved_description}'")
    unit, unit_ok = map_unit(ex.unit_raw)

    # Skip rule: the item is defined by something outside this document.
    if ex.references_external_context and not (ex.ridgeline_pn_written or ex.competitor_pn):
        m = Match(flags=["needs_human_review"],
                  evidence=["refers to context outside this RFQ (e.g. a previous order); not guessed"])
        from .match import describe_match
        cands = describe_match(re.sub(r"(?i)same|as last order|the usual", "", description or ex.as_written), None)
        if cands.part_number:
            m.evidence.append(f"plausible candidate {cands.part_number}; confirm against order history")
    else:
        desc_for_match = description
        if ex.references_external_context:          # e.g. "NF-778812 (whatever you have thats equivalent)"
            notes.append("customer accepts an equivalent")
            desc_for_match = None                   # that text is not a product description
        m = match_line(ex.ridgeline_pn_written, ex.competitor_pn, desc_for_match, ex.as_written, unit)

    flags += m.flags
    notes += m.evidence

    # Units and quantities
    product = catalog.products().get(m.part_number) if m.part_number else None
    if not unit_ok:
        flags.append("unit_unclear")
        notes.append(f"unit '{ex.unit_raw}' not recognised")
    if unit is None and product is not None:
        pack = PACK.search(product.description.lower())
        if pack and ex.quantity and ex.quantity >= int(pack.group(2)) and product.unit in ("BX", "PK", "CS"):
            unit = "EA"
            flags.append("unit_conversion")
            n_packs = ex.quantity / int(pack.group(2))
            notes.append(f"{ex.quantity:g} pieces requested; catalog sells {product.unit} ({pack.group(0)}): "
                         f"{n_packs:g} {product.unit}? A person confirms the conversion")
        else:
            unit = product.unit
            if pack and ex.quantity:
                flags.append("unit_unclear")           # "50 bolts": 50 pieces or 50 boxes of 100?
                notes.append(f"no unit given and the catalog sells {product.unit} ({pack.group(0)}): "
                             f"{ex.quantity:g} {product.unit} or {ex.quantity:g} pieces?")
    elif unit and product is not None and unit != product.unit:
        flags.append("unit_conversion")                # the quantity is not in the unit we would quote
        notes.append(f"requested in {unit}, catalog sells {product.unit}; a person converts the quantity")
    if ex.quantity is None:
        flags.append("quantity_missing")
    if ex.amended:
        flags.append("amended_in_thread")
        if ex.amendment_note:
            notes.append(ex.amendment_note)
    if source is None:
        # Read from a photo: no text layer to check against, and vision is not yet measured on
        # labeled handwriting, so every line goes to a person.
        flags.append("handwritten_source")
        notes.append("read by Gemini from a handwritten photo; check quantity and item against the image")
        if any(i.lower().startswith("illegible") for i in ex.issues):
            flags.append("illegible")
    else:
        invented = [] if is_grounded(ex.as_written, source) else ["line text"]
        invented += [pn for pn in (ex.ridgeline_pn_written, ex.competitor_pn)
                     if pn and not part_number_in_source(pn, source)]
        if description and not digits_in_source(description, source):
            invented.append(f"a number in '{description}'")
        if invented:
            flags.append("not_in_source")
            notes.append(f"not found in the RFQ: {', '.join(invented)}")
        if ex.quantity is not None and not quantity_in_source(ex.quantity, source):
            flags.append("quantity_not_in_source")
            notes.append(f"quantity {ex.quantity:g} is not written in the RFQ")
    notes += ex.issues

    confidence = m.confidence if m.part_number else 0.0
    needs_review = confidence < REVIEW_THRESHOLD or any(f in BLOCKING_FLAGS for f in flags)
    return OutputLine(
        line=n, as_written=ex.as_written, quantity=ex.quantity, unit=unit,
        ridgeline_part_number=m.part_number, match_method=m.method if m.part_number else None,
        confidence=confidence, needs_review=needs_review,
        flags=list(dict.fromkeys(flags)), note="; ".join(notes) or None,
    )


# ---------------------------------------------------------------- one RFQ

def stub_rfq(res: ExtractionResult, flag: str) -> OutputRFQ:
    line = OutputLine(line=1, as_written=f"[{res.rfq_id}: not extracted]", quantity=None, unit=None,
                      ridgeline_part_number=None, match_method=None, confidence=None,
                      needs_review=True, flags=[flag], note=res.note)
    return OutputRFQ(rfq_id=res.rfq_id, customer_id=None, lines=[line])


def process(path: Path, use_cache: bool = True) -> OutputRFQ:
    return to_output(extract(path, use_cache=use_cache))


def to_output(res: ExtractionResult) -> OutputRFQ:
    if res.status in ("stub", "unsupported_format"):
        return stub_rfq(res, res.status)
    if res.status == "parse_failed":
        return stub_rfq(res, "parse_failed")
    data = res.data
    cid, cname = resolve_customer(data.sender_email, data.customer_name_hint)
    lines = [build_line(i, ex, data.lines, res.source_text) for i, ex in enumerate(data.lines, 1)]
    return OutputRFQ(rfq_id=res.rfq_id, customer_id=cid, customer_name=cname,
                     lines=lines, non_item_rows=data.non_item_rows)


def write(rfq: OutputRFQ, out_dir: Path = OUTPUT_DIR) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{rfq.rfq_id}.json"
    path.write_text(json.dumps(rfq.model_dump(), indent=2) + "\n", encoding="utf-8")
    return path


def has_real_output(rfq_id: str, out_dir: Path) -> bool:
    """True if an earlier run already read this RFQ (its file is more than a placeholder)."""
    try:
        lines = json.loads((out_dir / f"{rfq_id}.json").read_text(encoding="utf-8"))["lines"]
        return any(not set(l["flags"]) & {"stub", "parse_failed", "unsupported_format"} for l in lines)
    except (OSError, ValueError, KeyError, TypeError):
        return False


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("files", nargs="*", type=Path, help="RFQ files (default: every file in data/rfqs)")
    ap.add_argument("--fresh", action="store_true", help="ignore the extraction cache")
    args = ap.parse_args(argv)
    files = args.files or sorted(p for p in RFQ_DIR.iterdir() if p.is_file())
    failed = []
    with ThreadPoolExecutor(max_workers=6) as pool:
        for res in pool.map(lambda p: extract(p, use_cache=not args.fresh), files):
            if res.call_failed:
                failed.append(res.rfq_id)
                if has_real_output(res.rfq_id, OUTPUT_DIR):
                    print(f"{res.rfq_id:<24} KEPT the earlier output: Gemini call failed ({res.errors[-1]})")
                    continue
            rfq = to_output(res)
            path = write(rfq)
            review = sum(l.needs_review for l in rfq.lines)
            print(f"{rfq.rfq_id:<24} customer={rfq.customer_id or '-':<6} lines={len(rfq.lines)} "
                  f"review={review}  -> {path.relative_to(OUTPUT_DIR.parent)}")
            for l in rfq.lines:
                print(f"   {l.line}. {l.as_written[:48]:<48} {str(l.ridgeline_part_number or '-'):<9} "
                      f"{str(l.match_method or '-'):<22} {l.confidence!s:<5} "
                      f"{'REVIEW' if l.needs_review else 'ok':<6} {','.join(l.flags)}")
    if failed:
        print(f"\nGemini call failed for {len(failed)} RFQ(s): {', '.join(failed)}. "
              "Check GEMINI_API_KEY and quota, then rerun.", file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
