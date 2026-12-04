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

## Step 0: pick the mode, and tell the user which one you are using

Use the first mode that works. Never present one mode's output as another's.

**A. Full analysis** — the skill's files are on disk as a folder (`scripts/iki_cli.py`,
`backend/`, `requirements-skill.txt` next to this `SKILL.md`) and Python 3.10+ is
available. Follow *Setup* and *Usage* below. If a package is missing, run Setup once
and retry.

**B. Lite search** — you only receive files as text, or the full folder cannot be run.
Load the single file `scripts/iki_lite.py`, copy it exactly (do not edit or shorten it)
into a short-lived temporary file, run it, and remove it afterwards. It needs only the
Python standard library:

```bash
python <temp>/iki_lite.py --docs <folder> ask "why does TK-101 keep leaking?"
python <temp>/iki_lite.py --docs <folder> timeline TK-101
python <temp>/iki_lite.py --docs <folder> tags
```

Lite mode is keyword search with cited passages and a dated timeline. It has **no**
knowledge graph, health score, compliance check, failure patterns or confidence score,
so do not report any of those.

**C. Reading only** — neither script can run. Say so plainly: "The analysis script did
not run; this answer comes from reading the documents directly." Then answer only from
documents you actually opened, citing each file name, with no scores.

In every mode: **Do not guess, invent document contents, or fabricate citations.** If
you cannot open any documents, say so and stop.

## Testing with your own plant documents

1. Put copies of the documents in one folder, for example `C:\PlantDocs`: work orders,
   inspection and incident reports, permits, procedures, spreadsheets, emails
   (`.txt .md .pdf .csv .xlsx .eml`).
2. Ask the agent, for example: *"Use this skill on C:\PlantDocs and tell me why TK-101
   keeps leaking. Cite the files."* There is no upload screen; the agent passes the
   folder to the script with `--docs`.
3. Check each cited file before acting on the answer.

Before using real documents: the scripts search on your computer, but whatever the agent
reads is sent to the AI provider. Get your organisation's approval first, and leave out
personal or confidential material you are not allowed to share.

`.pdf` needs the `pypdf` package. Scanned images need the optional OCR package and full
mode. In lite mode, skipped files are listed in the output: tell the user about them.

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
   If `health_label` is **Unknown**, say the health cannot be assessed (it is not "healthy")
   and read the files in `documents_not_scored`. A score is a screening heuristic from
   recognised records, never a condition assessment of the equipment.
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

- Full analysis needs the skill's folder and a local Python environment (see Step 0).
  Some agents receive the files as text only; they use lite search or reading only.
- Rule-based extraction: unusual tag formats may be missed.
- Retrieval is keyword (BM25) plus graph links, not semantic search.
- Not a substitute for a qualified engineer or a formal safety/compliance review.
