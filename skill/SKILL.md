---
name: industrial-knowledge-intelligence
description: Answers engineering questions about an industrial plant from its own documents (work orders, near-miss and inspection reports, permits, procedures, regulations, spreadsheets, emails) with cited evidence. Use when the user asks about equipment history, root cause, failure patterns or regulatory evidence gaps, e.g. "why does PUMP-204 keep failing?" or "what do our records say about OISD-STD-105?".
---

# Industrial Knowledge Intelligence

Turns a folder of plant documents into a searchable knowledge graph and gives you
**cited evidence** to answer questions. Everything runs locally and offline.

> Demo-grade tool. Entity and theme detection use rules tuned to common industrial
> tag styles (`PUMP-204`, `WO-2024-1187`, `OISD-STD-105` ...). Always verify against
> the source documents before any safety-relevant action.

## Step 0: find the skill folder and check the script exists

The skill ships a Python script at `scripts/iki_cli.py`, next to this `SKILL.md`
(together with `requirements-skill.txt`, `backend/` and `data/documents/`).
All paths below are relative to the folder that contains this `SKILL.md`.

1. Look for `scripts/iki_cli.py` in that folder and confirm Python 3.10+ is available.
2. **If the script or the folder is not available in this environment, say so plainly:**
   "The skill's analysis script is not available here, so I cannot run it." Then stop.
   **Do not guess, invent document contents, or fabricate citations.** You may still
   explain what the skill does and what it needs (Python 3.10+, the packages in
   `requirements-skill.txt`, and a folder of plant documents).
3. If a command fails because a package is missing, run the Setup step once and retry.

## Setup (once)

```bash
pip install -r requirements-skill.txt
```

Python 3.10+. Optional: `pip install rapidocr-onnxruntime` to read scanned images.

## Usage

All commands print JSON. Run them with the skill folder as the working directory (or give
the full path to `scripts/iki_cli.py`). Add `--docs <folder>` to use the
user's own documents; without it the bundled **synthetic** sample plant is used.
The index builds automatically and rebuilds when the folder changes.

| Goal | Command |
|---|---|
| Answer a question with sources | `python scripts/iki_cli.py ask "Why is PUMP-204 vibration rising?"` |
| List equipment found | `python scripts/iki_cli.py equipment` |
| Root-cause + health for an asset | `python scripts/iki_cli.py rca PUMP-204` |
| Regulatory evidence gaps | `python scripts/iki_cli.py compliance` |
| Recurring failure patterns | `python scripts/iki_cli.py lessons` |
| List ingested documents | `python scripts/iki_cli.py docs` |

With the user's files: `python scripts/iki_cli.py --docs /path/to/documents ask "..."`

## How to answer from the output

1. Run `ask`. Read `citations` (each has `doc_id`, `snippet`, `highlights`) and `entities`.
2. Write your own answer from those excerpts. **Cite every claim with its `doc_id`.**
3. Check `grounded` and `advisory`. If `grounded` is false, say the evidence is weak.
4. `confidence` is a rough heuristic (source count + match strength), not a probability.
5. For an asset history use `rca <TAG>`; combine it with `ask` for detail.
6. The `live_conditions` in `rca` come from a **simulated** sensor feed. Never present
   them as real plant readings.
7. `compliance` marks a requirement "Covered" if matching wording exists anywhere in the
   documents. It is a screening aid, not a compliance audit.

## Example

> User: "Why is PUMP-204 bearing vibration rising?"

1. `python scripts/iki_cli.py ask "Why is PUMP-204 bearing vibration rising?"`
2. The output cites the work order, inspection report and vibration log that mention it.
3. Reply with a short synthesis, citing each claim, e.g. "NDE bearing vibration rose to
   6.9 mm/s against a 7.1 alarm [insp-INS-2024-0210.txt] and was raised for repair
   [WO-2024-1187.txt]."

## Your own plant's tag formats

Built-in patterns cover tags such as `PUMP-204`, `WO-2024-1187`, `OISD-STD-105`. For other
naming, put an `entity_patterns.json` in the document folder (see
`references/entity_patterns.example.json`): a list of `{"type": ..., "pattern": <regex>}`
with type one of `equipment, personnel, regulatory, location, material, document`.
The index rebuilds automatically when this file changes.

## Supported documents

`.txt .md .pdf .csv .xlsx .eml` (and images via the optional OCR package).

## Limits

- Needs a local Python environment and the bundled script (see Step 0); without them the
  skill cannot run.
- Rule-based extraction: unusual tag formats may be missed.
- Retrieval is keyword (BM25) plus graph links, not semantic search.
- Not a substitute for a qualified engineer or a formal safety/compliance review.
