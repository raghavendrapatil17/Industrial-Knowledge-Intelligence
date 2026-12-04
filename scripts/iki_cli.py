"""
Command-line entry point used by the agent skill (see skill/SKILL.md).

Fully offline: no server, no API key, no network. Every command prints JSON so an AI
agent can read it and write the final answer itself.

    python scripts/iki_cli.py [--docs DIR] [--storage DIR] <command> [args]

Commands
    index                 (re)build the index + knowledge graph for the document folder
    ask "question"        retrieve cited evidence for a question
    equipment             list equipment tags found in the documents
    rca TAG               root-cause / health report for one equipment tag
    compliance            regulatory evidence-gap report
    lessons               recurring failure patterns across documents
    docs                  list ingested documents
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _cache_root() -> Path:
    """Per-user cache directory for built indexes."""
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    return Path(base) / "industrial-knowledge-intelligence"


def _fingerprint(folder: Path, supported: set[str]) -> str:
    h = hashlib.sha256()
    for p in sorted(folder.iterdir()):
        # the custom entity-pattern file also changes what the index contains
        if p.is_file() and (p.suffix.lower() in supported or p.name == "entity_patterns.json"):
            st = p.stat()
            h.update(f"{p.name}:{st.st_size}:{int(st.st_mtime)}".encode())
    return h.hexdigest()


def _ensure_index(force: bool = False) -> dict:
    """Build the index if missing or if the document folder changed. Returns build info."""
    from backend import config
    from backend.ingestion import ingest_dir, SUPPORTED_EXT
    from backend.graph import build_graph, save_graph, full_graph_json

    if not config.DATA_DIR.is_dir():
        raise SystemExit(f"Document folder not found: {config.DATA_DIR}")

    stamp = config.STORAGE_DIR / "fingerprint.txt"
    fp = _fingerprint(config.DATA_DIR, SUPPORTED_EXT)
    fresh = (config.INDEX_PATH.exists() and config.GRAPH_PATH.exists()
             and stamp.exists() and stamp.read_text() == fp)
    if fresh and not force:
        return {"rebuilt": False}

    chunks = ingest_dir()
    if not chunks:
        raise SystemExit(f"No supported documents found in {config.DATA_DIR}")
    config.INDEX_PATH.write_text(
        json.dumps({"chunks": [c.dict() for c in chunks]}, ensure_ascii=False), encoding="utf-8")
    G = build_graph([c.dict() for c in chunks])
    save_graph(G)
    stamp.write_text(fp)
    stats = full_graph_json(G)["stats"]
    return {"rebuilt": True, "documents": len({c.doc_id for c in chunks}),
            "chunks": len(chunks), "graph_nodes": stats["nodes"], "graph_edges": stats["edges"]}


def _engine():
    from backend.rag import KnowledgeEngine
    return KnowledgeEngine()


def _out(obj) -> None:
    print(json.dumps(obj, indent=2, ensure_ascii=False))


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):   # Windows consoles default to cp1252
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--docs", help="folder of documents (default: bundled sample documents)")
    ap.add_argument("--storage", help="where to keep the built index (default: a per-user cache folder)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("index")
    a = sub.add_parser("ask"); a.add_argument("question"); a.add_argument("--top-k", type=int, default=6)
    sub.add_parser("equipment")
    r = sub.add_parser("rca"); r.add_argument("tag")
    sub.add_parser("compliance")
    sub.add_parser("lessons")
    sub.add_parser("docs")
    args = ap.parse_args(argv)

    missing = []
    for mod, pkg in (("rank_bm25", "rank-bm25"), ("networkx", "networkx"), ("numpy", "numpy")):
        try:
            __import__(mod)
        except ImportError:
            missing.append(pkg)
    if missing:
        print(json.dumps({"error": "missing dependencies: " + ", ".join(missing),
                          "fix": "pip install -r requirements-skill.txt"}), file=sys.stderr)
        return 2

    # Skill mode: the calling agent writes the final answer, so no hosted LLM is ever used,
    # and the index lives in a per-user cache (the skill folder may be read-only).
    docs_dir = Path(args.docs).resolve() if args.docs else ROOT / "data" / "documents"
    os.environ["IKI_DATA_DIR"] = str(docs_dir)
    if args.storage:
        os.environ["IKI_STORAGE_DIR"] = str(Path(args.storage).resolve())
    else:
        # one cache folder per document folder, so indexes never mix
        tag = hashlib.sha256(str(docs_dir).encode()).hexdigest()[:10]
        os.environ["IKI_STORAGE_DIR"] = str(_cache_root() / tag)
    sys.path.insert(0, str(ROOT))
    from backend import llm
    llm._providers = None            # hard-disable any hosted provider (dev checkouts)

    info = _ensure_index(force=(args.cmd == "index"))
    if args.cmd == "index":
        _out(info if info.get("rebuilt") else {"rebuilt": False})
        return 0

    engine = _engine()
    if args.cmd == "ask":
        res = engine.ask(args.question, top_k=args.top_k)
        res.pop("graph", None)           # keep output compact for the agent
        res.pop("mode", None)
        res["note"] = ("Evidence retrieved offline. 'answer' is extractive; synthesise your own "
                       "answer from the citations and always cite doc_ids.")
        _out(res)
    elif args.cmd == "equipment":
        _out({"equipment": engine.equipment_nodes()})
    elif args.cmd == "rca":
        from backend.agents import maintenance_rca
        # the simulated sensor feed belongs to the sample plant only, never to a user's documents
        res = maintenance_rca(engine, args.tag, live_feed=not args.docs)
        _out(res)
    elif args.cmd == "compliance":
        from backend.agents import compliance_report
        _out(compliance_report(engine))
    elif args.cmd == "lessons":
        from backend.agents import lessons_learned
        _out(lessons_learned(engine))
    elif args.cmd == "docs":
        _out({"documents": [{"doc_id": d, "doc_type": engine.doc_type(d)} for d in engine.all_docs()]})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
