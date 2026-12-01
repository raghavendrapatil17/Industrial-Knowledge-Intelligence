"""
Build the agent-skill zip:  python scripts/package_skill.py
Output: dist/industrial-knowledge-intelligence.zip  (SKILL.md at the zip root)

Includes only what the offline skill needs; never .env, storage/, tests or the web UI.
"""
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "dist" / "industrial-knowledge-intelligence.zip"

BACKEND = ["__init__", "agents", "config", "entities", "external_kb", "graph",
           "ingestion", "llm", "rag", "sensors", "vectorstore"]


# The marketplace scan flags API-key handling and network access. The skill is fully
# offline, so refuse to package anything that even mentions them.
BANNED = ["anthropic", "openai", "api_key", "apikey", "sentence_transformers", "urllib",
          "import requests", "socket", "subprocess", "http.client", "os.system", "eval(", "exec("]


def check_offline(files: list[tuple[Path, str]]) -> None:
    problems = []
    for src, arc in files:
        if src.suffix != ".py":
            continue
        text = src.read_text(encoding="utf-8").lower()
        problems += [f"{arc}: contains '{w}'" for w in BANNED if w in text]
    if problems:
        sep = chr(10) + "  "
        raise SystemExit("Refusing to package, offline check failed:" + sep + sep.join(problems))


def main() -> None:
    files: list[tuple[Path, str]] = [
        (ROOT / "skill" / "SKILL.md", "SKILL.md"),
        (ROOT / "LICENSE", "LICENSE"),
        (ROOT / "requirements-skill.txt", "requirements-skill.txt"),
        (ROOT / "scripts" / "iki_cli.py", "scripts/iki_cli.py"),
        (ROOT / "skill" / "references" / "entity_patterns.example.json",
         "references/entity_patterns.example.json"),
    ]
    files += [(ROOT / "backend" / f"{m}.py", f"backend/{m}.py") for m in BACKEND]
    files += [(p, f"data/documents/{p.name}")
              for p in sorted((ROOT / "data" / "documents").iterdir()) if p.is_file()]
    check_offline(files)
    OUT.parent.mkdir(exist_ok=True)
    with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED) as z:
        for src, arc in files:
            z.write(src, arc)
    print(f"wrote {OUT}  ({OUT.stat().st_size/1024:.0f} KB, {len(files)} files)")


if __name__ == "__main__":
    main()
