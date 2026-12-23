"""Stage 4: deterministic matching. No LLM here: same input, same answer, explainable evidence.

Cascade (first step with evidence wins; every step may end in "no match"):
  1. Ridgeline part number written in the line
  2. Competitor cross-reference (discontinued -> replacement, duplicates -> conflict,
     risky notes, corroboration against the RFQ description)
  3. Description match: every spec token (6204, 2RS, A42, 1/2-13, 150 ...) must agree,
     material/type words must agree, then rank by fuzzy similarity.
Confidence comes from this evidence, never from the model.
"""
import re
from dataclasses import dataclass, field
from typing import List, Optional

from rapidfuzz import fuzz

from . import catalog
from .catalog import norm_pn

RL_PN = re.compile(r"\bRL\d{6}\b", re.I)
RISKY_XREF_NOTES = ("close sub", "pkg qty differs", "check thickness")


@dataclass
class Match:
    part_number: Optional[str] = None
    method: Optional[str] = None      # ridgeline_part_number | cross_reference | description | None
    confidence: float = 0.0
    flags: List[str] = field(default_factory=list)
    evidence: List[str] = field(default_factory=list)


# ---------------------------------------------------------------- text normalization

_SYNONYMS = [
    (r"(\d)\s*(\"|''|”)", r"\1 in "),             # 2"  -> 2 in
    (r"(\d)\s+(\d+/\d+)", r"\1-\2"),               # 1 1/2 -> 1-1/2
    (r"\bgr(?:ade)?\.?\s*(\d)\b", r"grade \1"),    # gr5, gr 8, grade 8
    (r"(\d+)\s*#", r"\1 lb"),                      # 150# -> 150 lb
    (r"(\d)\s*hp\b", r"\1 hp"),                    # 5HP -> 5 hp
    (r"\baw\s*(\d+)", r"aw \1"),                   # AW46 -> aw 46
    (r"\bhyd\b\.?", "hydraulic"),
    (r"\bfp\b", "full port"),
    (r"\bss\b", "316 stainless"),
    (r"\bsealed\b", "2rs"),
    (r"\bshielded\b", "zz"),
    (r"\bgal\b", "gallon"),
    (r"\bbolts?\b", "screw"),
    (r"(\d)\s*ft\b", r"\1 ft"),                    # 10ft -> 10 ft
    (r"\bbrgs?\b", "bearing"),
    (r"\bpush[- ]in\b", "push-to-connect"),
    (r"\blarge\b", "l"), (r"\bmedium\b", "m"), (r"\bsmall\b", "s"),
]
_TOKEN = re.compile(r"[a-z0-9]+(?:[-/.x][a-z0-9]+)*")
_STOP = {"in", "x", "and", "with", "of", "for", "the", "a", "qty", "ea", "each", "per", "deg"}
# A word from one of these in the request must also be in the catalog description.
_DISCRIMINATORS = {"brass", "stainless", "cellulose", "glass", "disposable", "cut", "food",
                   "lithium", "2rs", "zz", "steel", "nitrile", "tee", "straight", "elbow"}
_SIZES = {"s", "m", "l", "xl"}


def normalize(text: str) -> str:
    t = text.lower()
    for pat, rep in _SYNONYMS:
        t = re.sub(pat, rep, t)
    return t


def _singular(tok: str) -> str:
    """bearings -> bearing, v-belts -> v-belt, o-rings -> o-ring."""
    head, sep, last = tok.rpartition("-")
    if len(last) > 3 and last.isalpha() and last.endswith("s") and not last.endswith("ss"):
        last = last[:-1]
    return head + sep + last


def tokens(text: str) -> List[str]:
    return [_singular(t) for t in _TOKEN.findall(normalize(text))]


def token_set(text: str) -> set:
    """Tokens plus the parts of compound tokens (6204-2rs -> 6204, 2rs; 3/8-16 -> 3/8, 16).
    Fractions like 1-1/2 stay whole so '1' never matches '1-1/2'."""
    out = set()
    for t in tokens(text):
        out.add(t)
        m = re.fullmatch(r"(\d+/\d+)-(\d+)", t)          # thread spec 3/8-16
        if m:
            out.update(m.groups())
        elif "/" not in t and "-" in t:                 # 6204-2rs, as568-214, buna-n, 3-phase
            out.update(p for p in t.split("-") if p)
    return out


def spec_tokens(text: str) -> set:
    return {t for t in tokens(text) if any(c.isdigit() for c in t)}


def _content(text: str) -> set:
    return {t for t in tokens(text) if t not in _STOP}


# ---------------------------------------------------------------- description matcher

def describe_match(query: str, unit_hint: Optional[str] = None) -> Match:
    q_spec = spec_tokens(query)
    q_content = _content(query)
    q_disc = q_content & _DISCRIMINATORS
    q_size = q_content & _SIZES
    if not q_content:
        return Match(flags=["not_carried"], evidence=["empty description"])

    survivors = []
    for p in catalog.products().values():
        if p.status != "active":
            continue
        c_set = token_set(p.description)
        if not q_spec <= c_set or not q_disc <= c_set:
            continue                                   # a conflicting spec rules it out
        m = re.search(r"size (\w+)", p.description.lower())
        if m and q_size and m.group(1) not in q_size:
            continue
        coverage = len(q_content & c_set) / len(q_content)
        if coverage < 0.5:
            continue
        score = 0.6 * fuzz.token_set_ratio(normalize(query), normalize(p.description)) \
            + 0.4 * fuzz.token_sort_ratio(normalize(query), normalize(p.description))
        survivors.append((score, coverage, p))

    if unit_hint and any(s[2].unit == unit_hint for s in survivors):
        survivors = [s for s in survivors if s[2].unit == unit_hint]   # "boxes" -> the boxed product
    if not survivors:
        return Match(flags=["not_carried"], evidence=[f"no catalog item agrees with every spec in '{query}'"])
    survivors.sort(key=lambda s: (s[1], s[0]), reverse=True)
    _, coverage, best = survivors[0]

    conf = min(0.92, 0.60 + 0.30 * coverage)
    if not q_spec:
        conf = min(conf, 0.75)                         # no numbers to pin it down: weaker evidence
    if coverage < 1:
        conf = min(conf, 0.75)                         # "1/2 brass check valve" is not a ball valve
    ev = [f"description '{query}' -> {best.part_number} ({best.description}); "
          f"specs {sorted(q_spec) or 'none'} all agree, coverage {coverage:.2f}"]
    unmatched = sorted(q_content - token_set(best.description))
    if unmatched:
        ev.append(f"not in the catalog description: {', '.join(unmatched)}")
    flags = []
    if len(survivors) > 1:
        # Equal coverage means the request fits both parts. The fuzzy score only orders them (it favours
        # shorter descriptions: "#40 roller chain" ranks the connecting link first), so it cannot decide.
        _, c2, second = survivors[1]
        if c2 == coverage:
            flags.append("ambiguous_match")
            conf = min(conf, 0.60)
            ev.append(f"close alternative {second.part_number} ({second.description})")
    return Match(best.part_number, "description", round(conf, 2), flags, ev)


# ---------------------------------------------------------------- cascade steps

def _resolve_active(pn: str, m: Match) -> str:
    chain = catalog.follow_replacement(pn)
    if len(chain) > 1:
        m.flags.append("discontinued_replaced")
        m.evidence.append(" -> ".join(chain) + f" ({chain[0]} discontinued, replaced by {chain[-1]})")
    return chain[-1]


def _corroborates(description: Optional[str], pn: str) -> Optional[bool]:
    """Does the RFQ description agree with the target's catalog description? None if nothing to compare.
    Numbers can confirm or contradict; a type word (brass, stainless, 2RS) can only contradict."""
    if not description:
        return None
    target = token_set(catalog.products()[pn].description)
    q_spec = spec_tokens(description)
    if not q_spec <= target or not _content(description) & _DISCRIMINATORS <= target:
        return False
    return True if q_spec else None


def _item_text(description: Optional[str]) -> Optional[str]:
    """The description without any RL number, or None if no real word is left ("RL159429 x 3")."""
    text = RL_PN.sub(" ", description or "").strip()
    return text if re.search(r"[a-z]{3,}", text, re.I) else None


def match_line(ridgeline_pn: Optional[str], competitor_pn: Optional[str], description: Optional[str],
               as_written: str, unit_hint: Optional[str] = None) -> Match:
    cat = catalog.products()

    # 1. Ridgeline part number
    found = RL_PN.search(as_written)
    rl = norm_pn(ridgeline_pn or (found.group(0) if found else ""))
    if rl in cat:
        m = Match(method="ridgeline_part_number", confidence=0.98, evidence=[f"Ridgeline PN {rl} in catalog"])
        m.part_number = _resolve_active(rl, m)
        if "discontinued_replaced" in m.flags:
            m.confidence = 0.85
        if _corroborates(_item_text(description), m.part_number) is False:
            m.confidence = 0.50
            m.flags.append("rl_pn_disagrees")
            m.evidence.append(f"RFQ says '{description}' but {m.part_number} is '{cat[m.part_number].description}'")
        return m
    if rl:      # a typo or a misread: the other evidence may still find the part, but a person confirms it
        m = match_line_without_rl(competitor_pn, _item_text(description), unit_hint)
        m.flags.insert(0, "rl_pn_unknown")
        m.evidence.insert(0, f"Ridgeline PN {rl} is not in the catalog")
        return m
    return match_line_without_rl(competitor_pn, description, unit_hint)


def match_line_without_rl(competitor_pn: Optional[str], description: Optional[str],
                          unit_hint: Optional[str] = None) -> Match:
    """Steps 2 and 3 of the cascade."""
    cat = catalog.products()

    # 2. Cross-reference
    if competitor_pn:
        rows = catalog.xref().get(norm_pn(competitor_pn), [])
        targets = sorted({r.ridgeline_part_number for r in rows})
        if len(targets) > 1:
            return Match(None, None, 0.40, ["xref_conflict"],
                         [f"xref {competitor_pn} maps to {', '.join(targets)}: conflicting rows, needs a person"])
        if targets:
            row = rows[0]
            m = Match(method="cross_reference", confidence=0.95,
                      evidence=[f"xref {row.competitor} {row.competitor_part_number} -> {row.ridgeline_part_number}"])
            m.part_number = _resolve_active(row.ridgeline_part_number, m)
            agrees = _corroborates(description, m.part_number)
            if "discontinued_replaced" in m.flags:
                m.confidence = 0.85
            elif row.notes and row.notes.lower() in RISKY_XREF_NOTES:
                m.confidence = 0.90 if agrees else 0.75
                m.evidence.append(f"xref note '{row.notes}'" + ("; RFQ description agrees" if agrees else ""))
            if not row.last_verified:
                m.confidence -= 0.05
                m.evidence.append("xref row never verified")
            if agrees is False:
                m.confidence = min(m.confidence, 0.50)
                m.flags.append("xref_disagrees")
                asked = spec_tokens(description) | (_content(description) & _DISCRIMINATORS)
                m.evidence.append(f"RFQ specs {sorted(asked)} not all in "
                                  f"{m.part_number} '{cat[m.part_number].description}'")
            m.confidence = round(max(0.0, min(1.0, m.confidence)), 2)
            return m
        if not description:
            return Match(flags=["xref_missing"],
                         evidence=[f"{competitor_pn} not in cross-reference and no description to match on"])

    # 3. Description
    if description:
        m = describe_match(description, unit_hint)
        if competitor_pn:
            m.evidence.insert(0, f"{competitor_pn} not in cross-reference; matched on description")
        return m
    return Match(flags=["not_carried"], evidence=["nothing to match on"])
