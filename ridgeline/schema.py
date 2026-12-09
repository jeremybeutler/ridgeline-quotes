"""Two schemas on purpose.

ExtractedRFQ is what Gemini returns: what the customer wrote, nothing more.
OutputLine / OutputRFQ is the deliverable: code fills the part number,
match method, confidence and review fields. The model never sets those.
"""
from typing import List, Literal, Optional

from pydantic import BaseModel, Field


# ---------------------------------------------------------------- extraction (Gemini)

class ExtractedLine(BaseModel):
    as_written: str = Field(description="The request copied verbatim from the source, no rewording.")
    quantity: Optional[float] = Field(None, description="Number requested. Null if missing or vague ('a few'). Never estimate.")
    unit_raw: Optional[str] = Field(None, description="Unit exactly as written (ea, boxes, cases, PAIL, PR). Null if none.")
    ridgeline_pn_written: Optional[str] = Field(None, description="An RL###### number only if it appears in the line.")
    competitor_pn: Optional[str] = Field(None, description="Supplier part number exactly as written (APX-..., NF-..., MRD...).")
    description: Optional[str] = Field(None, description="Item description without quantity or part number.")
    refers_to_line: Optional[int] = Field(None, description="1-based line number this line refers to ('same as above').")
    resolved_description: Optional[str] = Field(None, description="For a reference line, the full description after applying the change.")
    references_external_context: bool = Field(False, description="True for 'same as last order', 'the usual', etc.")
    amended: bool = Field(False, description="True when a later message in the thread changed this line.")
    amendment_note: Optional[str] = Field(None, description="What the amendment changed.")
    issues: List[str] = Field(default_factory=list, description="Anything uncertain noticed about this line.")


class ExtractedRFQ(BaseModel):
    customer_name_hint: Optional[str] = Field(None, description="Customer company name from signature, header or letterhead.")
    sender_email: Optional[str] = Field(None, description="Sender email address from the From line.")
    lines: List[ExtractedLine]
    non_item_rows: List[str] = Field(default_factory=list, description="Delivery notes, terms, signatures: anything that is not an item.")


# ---------------------------------------------------------------- deliverable

MatchMethod = Optional[Literal["ridgeline_part_number", "cross_reference", "description", "llm"]]


class OutputLine(BaseModel):
    line: int
    as_written: str
    quantity: Optional[float]
    unit: Optional[str]
    ridgeline_part_number: Optional[str]
    match_method: MatchMethod
    confidence: Optional[float] = Field(None, ge=0, le=1)
    needs_review: bool
    flags: List[str] = Field(default_factory=list)
    note: Optional[str] = None


class OutputRFQ(BaseModel):
    rfq_id: str
    customer_id: Optional[str]
    customer_name: Optional[str] = None
    lines: List[OutputLine]
    non_item_rows: List[str] = Field(default_factory=list)
