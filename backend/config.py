"""Central configuration. Reads .env if present; safe defaults otherwise."""
from __future__ import annotations

import os
from pathlib import Path

try:  # python-dotenv is optional (not needed in agent-skill mode)
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:  # pragma: no cover
    pass

ROOT = Path(__file__).resolve().parent.parent
# IKI_DATA_DIR / IKI_STORAGE_DIR let the agent-skill CLI point at any document folder
DATA_DIR = Path(os.getenv("IKI_DATA_DIR") or ROOT / "data" / "documents")
STORAGE_DIR = Path(os.getenv("IKI_STORAGE_DIR") or ROOT / "storage")
FRONTEND_DIR = ROOT / "frontend"
STORAGE_DIR.mkdir(parents=True, exist_ok=True)

INDEX_PATH = STORAGE_DIR / "index.json"        # chunks + entities
GRAPH_PATH = STORAGE_DIR / "graph.json"        # knowledge graph (node-link)

# Chunking
CHUNK_MAX_CHARS = 1100
CHUNK_OVERLAP_CHARS = 150

# Retrieval
TOP_K = 6
GRAPH_EXPANSION_HOPS = 1
