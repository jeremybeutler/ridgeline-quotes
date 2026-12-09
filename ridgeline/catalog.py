"""Load reference data: products, competitor cross-reference, customers.

list_price is deliberately dropped on load: nothing downstream may see or emit a price.
"""
import csv
from collections import defaultdict
from dataclasses import dataclass
from functools import lru_cache
from typing import Dict, List, Optional

from .config import DATA_DIR


@dataclass(frozen=True)
class Product:
    part_number: str
    description: str
    category: str
    unit: str
    status: str
    replaced_by: Optional[str]


@dataclass(frozen=True)
class XrefRow:
    competitor: str
    competitor_part_number: str
    ridgeline_part_number: str
    notes: str
    last_verified: str


@dataclass(frozen=True)
class Customer:
    customer_id: str
    name: str


def norm_pn(pn: str) -> str:
    """Normalize a part number for lookup: upper case, no spaces."""
    return "".join(pn.upper().split())


def _rows(name):
    with open(DATA_DIR / name, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


@lru_cache(maxsize=1)
def products() -> Dict[str, Product]:
    return {
        r["part_number"]: Product(
            part_number=r["part_number"],
            description=r["description"],
            category=r["category"],
            unit=r["unit"],
            status=r["status"],
            replaced_by=r["replaced_by"] or None,
        )
        for r in _rows("products.csv")
    }


@lru_cache(maxsize=1)
def xref() -> Dict[str, List[XrefRow]]:
    """Competitor PN (normalized) -> all rows. A list, because the sheet has duplicates (NF-610338)."""
    out = defaultdict(list)
    for r in _rows("cross_reference.csv"):
        out[norm_pn(r["competitor_part_number"])].append(
            XrefRow(
                competitor=r["competitor"],
                competitor_part_number=r["competitor_part_number"],
                ridgeline_part_number=r["ridgeline_part_number"],
                notes=(r["notes"] or "").strip(),
                last_verified=(r["last_verified"] or "").strip(),
            )
        )
    return dict(out)


@lru_cache(maxsize=1)
def customers() -> Dict[str, Customer]:
    return {r["customer_id"]: Customer(r["customer_id"], r["name"]) for r in _rows("customers.csv")}


def follow_replacement(pn: str, max_hops: int = 5) -> List[str]:
    """Chain from pn through replaced_by until an active part. Returns the chain (first = pn)."""
    chain = [pn]
    cat = products()
    while len(chain) <= max_hops:
        p = cat.get(chain[-1])
        if p is None or p.status == "active" or not p.replaced_by or p.replaced_by in chain:
            break
        chain.append(p.replaced_by)
    return chain
