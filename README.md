# Ridgeline Quote Desk

A pipeline that parses messy customer RFQs, matches each line item to a Ridgeline part number using the product catalog and competitor cross-reference, and flags uncertain matches for human review.

## Repository

https://github.com/jeremybeutler/ridgeline-quotes

_TODO: describe the layout once the code is in place._

- `.env.example`: environment variables to copy into `.env`
- `.chat-history/log.md`: AI usage log

## How to Run

_TODO: setup and run commands._

1. Copy `.env.example` to `.env` and fill in `GEMINI_API_KEY`.
2. Place the data pack (`products.csv`, `cross_reference.csv`, `rfqs/`, `answer_key/`) where `DATA_DIR` points.

## Approach

_TODO: parsing, matching, and confidence/flagging strategy._

## Evaluation

_TODO: results against the answer key for rfq_01 to rfq_03._

## Production

_TODO: what it would take to run this for a real quote desk._
