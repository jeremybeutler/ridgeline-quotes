"""Paths and settings. Secrets come only from the environment (.env), never from code."""
import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

DATA_DIR = Path(os.getenv("DATA_DIR") or ROOT / "data")
RFQ_DIR = DATA_DIR / "rfqs"
OUTPUT_DIR = ROOT / "outputs"

GEMINI_MODEL = os.getenv("GEMINI_MODEL") or "gemini-3.8-flash"

# Review threshold: lines below this confidence go to a person.
# Chosen from the sweep in evaluate.py (lowest T with 100% auto-accept precision, plus one step).
REVIEW_THRESHOLD = 0.80

CATALOG_UNITS = {"EA", "BX", "PK", "CS", "RL", "PR", "FT"}
