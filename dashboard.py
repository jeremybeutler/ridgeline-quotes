"""Build a one-file HTML dashboard from outputs/*.json and evaluation/results.json.

Run:  python dashboard.py     -> dashboard/index.html (open it in a browser)
Reads only the pipeline's outputs and the evaluation results; no network, no dependencies.
"""
import html
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "dashboard" / "index.html"


def esc(v):
    return html.escape("" if v is None else str(v))


def pct(v):
    return f"{v * 100:.0f}%"


def tile(label, value, sub=""):
    return f'<div class="tile"><div class="val">{esc(value)}</div><div class="lbl">{esc(label)}</div><div class="sub">{esc(sub)}</div></div>'


def conf_bar(c):
    if c is None:
        return '<span class="muted">n/a</span>'
    return f'<div class="bar"><div style="width:{c * 100:.0f}%"></div></div><span class="num">{c:.2f}</span>'


def rfq_section(rfq):
    lines = rfq["lines"]
    n_review = sum(l["needs_review"] for l in lines)
    rows = []
    for l in lines:
        status = '<span class="badge review">Review</span>' if l["needs_review"] else '<span class="badge ok">Auto</span>'
        flags = " ".join(f'<span class="flag">{esc(f)}</span>' for f in l["flags"])
        qty = "" if l["quantity"] is None else f'{l["quantity"]:g}'
        rows.append(
            f'<tr><td>{l["line"]}</td><td>{esc(l["as_written"])}</td><td class="num">{esc(qty)}</td>'
            f'<td>{esc(l["unit"])}</td><td class="pn">{esc(l["ridgeline_part_number"] or "–")}</td>'
            f'<td>{esc(l["match_method"] or "–")}</td><td class="conf">{conf_bar(l["confidence"])}</td>'
            f'<td>{status}</td><td>{flags}<div class="note">{esc(l.get("note"))}</div></td></tr>'
        )
    customer = f'{esc(rfq.get("customer_name") or "unknown")} ({esc(rfq.get("customer_id") or "–")})'
    return (
        f'<section><h3>{esc(rfq["rfq_id"])} <span class="muted">· {customer} · {len(lines)} lines · '
        f'{n_review} to review</span></h3>'
        '<table><thead><tr><th>#</th><th>As written</th><th>Qty</th><th>Unit</th><th>Ridgeline PN</th>'
        '<th>Method</th><th>Confidence</th><th>Status</th><th>Flags and evidence</th></tr></thead>'
        f'<tbody>{"".join(rows)}</tbody></table></section>'
    )


def main():
    res = json.loads((ROOT / "evaluation" / "results.json").read_text(encoding="utf-8"))
    am = res["additional_metrics"]
    rfqs = [json.loads(p.read_text(encoding="utf-8")) for p in sorted((ROOT / "outputs").glob("*.json"))]
    all_lines = [l for r in rfqs for l in r["lines"]]
    auto_all = sum(not l["needs_review"] for l in all_lines)

    tiles = "".join([
        tile("Extraction accuracy", pct(res["extraction_accuracy"]), "qty + unit correct"),
        tile("Match precision", pct(res["match_precision"]), "correct / proposed"),
        tile("Match recall", pct(res["match_recall"]), "correct / expected"),
        tile("Auto-accept precision", pct(am["auto_accept_precision"]),
             f'{am["auto_accepted_lines"]} lines, 95% lower bound {pct(am["auto_accept_precision_wilson_lower_95"])}'),
        tile("Review rate", pct(am["review_rate"]), f'threshold {res["threshold"]:.2f}'),
        tile("Flag recall", pct(am["flag_recall"]), "key traps flagged"),
    ])
    sweep_rows = "".join(
        f'<tr class="{"cur" if abs(s["threshold"] - res["threshold"]) < 1e-9 else ""}"><td>{s["threshold"]:.2f}</td>'
        f'<td class="num">{s["auto_accepted"]}</td><td class="num">{pct(s["auto_accept_precision"])}</td>'
        f'<td class="num">{pct(s["review_rate"])}</td></tr>'
        for s in am["threshold_sweep"]
    )
    per_rfq_rows = "".join(
        f'<tr><td>{esc(k)}</td><td class="num">{v["lines"]}</td><td class="num">{pct(v["extraction_accuracy"])}</td>'
        f'<td class="num">{pct(v["match_precision"])}</td><td class="num">{pct(v["match_recall"])}</td>'
        f'<td>{"yes" if v["customer_correct"] else "no"}</td></tr>'
        for k, v in am["per_rfq"].items()
    )
    page = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>Ridgeline Quote Desk: results</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
:root {{ --fg:#1d2433; --muted:#6b7385; --line:#e3e6ec; --bg:#f6f7f9; --ok:#1f7a4d; --okbg:#e3f4ea;
        --rv:#9a5b00; --rvbg:#fdf0dc; --acc:#2f5bd3; }}
* {{ box-sizing:border-box; }}
body {{ font:14px/1.45 system-ui,-apple-system,Segoe UI,sans-serif; color:var(--fg); background:var(--bg); margin:0; padding:28px; }}
h1 {{ margin:0 0 4px; font-size:22px; }} h2 {{ font-size:16px; margin:28px 0 10px; }}
h3 {{ font-size:15px; margin:0 0 8px; }}
.muted {{ color:var(--muted); font-weight:400; }}
.tiles {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(140px,1fr)); gap:12px; margin-top:18px; }}
.tile {{ background:#fff; border:1px solid var(--line); border-radius:10px; padding:14px 16px; }}
.val {{ font-size:28px; font-weight:650; font-variant-numeric:tabular-nums; }}
.lbl {{ font-weight:600; }} .sub {{ color:var(--muted); font-size:12px; }}
.grid2 {{ display:grid; grid-template-columns:1fr 1fr; gap:16px; }}
@media (max-width:900px) {{ .grid2 {{ grid-template-columns:1fr; }} }}
section, .card {{ background:#fff; border:1px solid var(--line); border-radius:10px; padding:14px 16px; margin-bottom:14px; overflow-x:auto; }}
table {{ border-collapse:collapse; width:100%; }}
th, td {{ text-align:left; padding:6px 8px; border-bottom:1px solid var(--line); vertical-align:top; }}
th {{ font-size:12px; color:var(--muted); font-weight:600; }}
td.num, th.num {{ text-align:right; font-variant-numeric:tabular-nums; }}
td.pn {{ font-family:ui-monospace,Consolas,monospace; }}
tr.cur td {{ background:#eef2fd; font-weight:600; }}
.conf {{ white-space:nowrap; }}
.bar {{ display:inline-block; width:70px; height:8px; background:#edf0f4; border-radius:4px; margin-right:6px; vertical-align:middle; }}
.bar div {{ height:100%; background:var(--acc); border-radius:4px; }}
.badge {{ padding:2px 8px; border-radius:10px; font-size:12px; font-weight:600; }}
.badge.ok {{ color:var(--ok); background:var(--okbg); }} .badge.review {{ color:var(--rv); background:var(--rvbg); }}
.flag {{ display:inline-block; font-size:11px; padding:1px 6px; margin:0 4px 2px 0; border-radius:4px; background:#eef0f4; font-family:ui-monospace,Consolas,monospace; }}
.note {{ color:var(--muted); font-size:12px; max-width:520px; }}
</style></head><body>
<h1>Ridgeline Quote Desk: results</h1>
<div class="muted">Scored on the answer keys for rfq_01 to rfq_03 ({am["lines_scored"]} lines). Across all six RFQs:
{len(all_lines)} lines, {auto_all} pre-filled, {len(all_lines) - auto_all} sent to a specialist. No prices are generated.</div>
<div class="tiles">{tiles}</div>
<div class="grid2">
 <div><h2>Threshold sweep <span class="muted">· needs_review = confidence &lt; T or a blocking flag</span></h2>
  <div class="card"><table><thead><tr><th>T</th><th class="num">Auto-accepted</th><th class="num">Precision</th><th class="num">Review rate</th></tr></thead>
  <tbody>{sweep_rows}</tbody></table></div></div>
 <div><h2>Per keyed RFQ</h2>
  <div class="card"><table><thead><tr><th>RFQ</th><th class="num">Lines</th><th class="num">Extraction</th><th class="num">Precision</th><th class="num">Recall</th><th>Customer</th></tr></thead>
  <tbody>{per_rfq_rows}</tbody></table></div></div>
</div>
<h2>Line items by RFQ</h2>
{"".join(rfq_section(r) for r in rfqs)}
</body></html>
"""
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(page, encoding="utf-8")
    print(f"wrote {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
