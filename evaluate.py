"""Score outputs/ against data/answer_key/ and write evaluation/results.json.

This is the ONLY file that reads the answer key. The pipeline never imports it.
Run after the pipeline:  python evaluate.py
"""
import json
import math
from pathlib import Path

from ridgeline.config import DATA_DIR, OUTPUT_DIR, REVIEW_THRESHOLD, ROOT
from ridgeline.pipeline import BLOCKING_FLAGS

KEY_DIR = DATA_DIR / "answer_key"
KEY_FLAGS = {"needs_human_review", "discontinued_replaced", "not_carried"}


def wilson_lower(k, n, z=1.96):
    if n == 0:
        return 0.0
    p = k / n
    d = 1 + z * z / n
    return (p + z * z / (2 * n) - z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))) / d


def load_pairs():
    """(rfq_id, key_line, predicted_line or None) aligned by line number."""
    pairs, counts = [], {}
    for key_path in sorted(KEY_DIR.glob("*.json")):
        key = json.loads(key_path.read_text(encoding="utf-8"))
        pred = json.loads((OUTPUT_DIR / key_path.name).read_text(encoding="utf-8"))
        by_line = {l["line"]: l for l in pred["lines"]}
        counts[key["rfq_id"]] = {"expected_lines": len(key["lines"]), "predicted_lines": len(pred["lines"]),
                                 "customer_correct": pred.get("customer_id") == key.get("customer_id")}
        for k in key["lines"]:
            pairs.append((key["rfq_id"], k, by_line.get(k["line"])))
    return pairs, counts


def needs_review_at(p, t):
    return (p.get("confidence") or 0) < t or any(f in BLOCKING_FLAGS for f in p.get("flags", []))


def core(pairs):
    n = len(pairs)
    extracted = sum(1 for _, k, p in pairs if p and p["quantity"] == k["quantity"] and p["unit"] == k["unit"])
    predicted = [(k, p) for _, k, p in pairs if p and p["ridgeline_part_number"]]
    correct = sum(1 for k, p in predicted if p["ridgeline_part_number"] == k["expected_part_number"])
    expected = sum(1 for _, k, _ in pairs if k["expected_part_number"])
    return {
        "extraction_accuracy": round(extracted / n, 4) if n else 0.0,
        "match_precision": round(correct / len(predicted), 4) if predicted else 0.0,
        "match_recall": round(correct / expected, 4) if expected else 0.0,
        "lines": n,
    }


def auto_accept(pairs, t):
    acc = [(k, p) for _, k, p in pairs if p and not needs_review_at(p, t)]
    ok = sum(1 for k, p in acc if p["ridgeline_part_number"] == k["expected_part_number"])
    return {"threshold": t, "auto_accepted": len(acc), "auto_accept_correct": ok,
            "auto_accept_precision": round(ok / len(acc), 4) if acc else 1.0,
            "review_rate": round(1 - len(acc) / len(pairs), 4)}


def main():
    pairs, counts = load_pairs()
    metrics = core(pairs)

    sweep = [auto_accept(pairs, round(0.50 + 0.05 * i, 2)) for i in range(10)]
    print("threshold sweep (needs_review = confidence < T or a blocking flag)")
    print(f"{'T':>5} {'auto':>5} {'correct':>8} {'precision':>10} {'review_rate':>12}")
    for s in sweep:
        print(f"{s['threshold']:>5.2f} {s['auto_accepted']:>5} {s['auto_accept_correct']:>8} "
              f"{s['auto_accept_precision']:>10.2%} {s['review_rate']:>12.2%}")

    current = auto_accept(pairs, REVIEW_THRESHOLD)
    null_expected = [(k, p) for _, k, p in pairs if not k["expected_part_number"]]
    abstained = sum(1 for k, p in null_expected if p and not p["ridgeline_part_number"])
    flag_needed = [(k, p) for _, k, p in pairs if set(k.get("flags", [])) & KEY_FLAGS]
    flag_hit = sum(1 for k, p in flag_needed if p and set(k["flags"]) & KEY_FLAGS <= set(p["flags"]))
    method_ok = sum(1 for _, k, p in pairs if p and p["match_method"] == k["match_method"])
    per_rfq = {}
    for rid in counts:
        sub = [x for x in pairs if x[0] == rid]
        per_rfq[rid] = {**core(sub), **counts[rid]}

    results = {
        "threshold": REVIEW_THRESHOLD,
        "extraction_accuracy": metrics["extraction_accuracy"],
        "match_precision": metrics["match_precision"],
        "match_recall": metrics["match_recall"],
        "additional_metrics": {
            "lines_scored": metrics["lines"],
            "auto_accept_precision": current["auto_accept_precision"],
            "auto_accepted_lines": current["auto_accepted"],
            "auto_accept_precision_wilson_lower_95": round(
                wilson_lower(current["auto_accept_correct"], current["auto_accepted"]), 4),
            "review_rate": current["review_rate"],
            "abstention_accuracy": round(abstained / len(null_expected), 4) if null_expected else 1.0,
            "flag_recall": round(flag_hit / len(flag_needed), 4) if flag_needed else 1.0,
            "method_accuracy": round(method_ok / len(pairs), 4),
            "customer_accuracy": round(sum(c["customer_correct"] for c in counts.values()) / len(counts), 4),
            "per_rfq": per_rfq,
            "threshold_sweep": sweep,
        },
    }
    out = ROOT / "evaluation" / "results.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    print()
    print(json.dumps({k: v for k, v in results.items() if k != "additional_metrics"}, indent=2))
    am = results["additional_metrics"]
    print({k: am[k] for k in am if k not in ("per_rfq", "threshold_sweep")})
    for rid, p, k in ((r, p, k) for r, k, p in pairs):
        if not p or p["ridgeline_part_number"] != k["expected_part_number"] or \
                p["quantity"] != k["quantity"] or p["unit"] != k["unit"]:
            print(f"MISS {rid} line {k['line']}: expected {k['expected_part_number']} {k['quantity']} {k['unit']}, "
                  f"got {p and p['ridgeline_part_number']} {p and p['quantity']} {p and p['unit']}")
    print(f"\nwrote {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
