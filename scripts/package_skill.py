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


TEXT_SUFFIXES = {".py", ".md", ".txt", ".csv", ".eml", ".json"}


def check_text_only(arcs: list[str]) -> None:
    """Agensi delivers a skill's files as text, so refuse to ship binary files."""
    bad = [a for a in arcs if Path(a).suffix.lower() not in TEXT_SUFFIXES and Path(a).name != "LICENSE"]
    if bad:
        raise SystemExit("Refusing to package, non-text files: " + ", ".join(bad))


def xlsx_to_csv(path: Path) -> str:
    """Convert a single-sheet workbook to CSV text (header row first)."""
    import csv, datetime, io
    import openpyxl
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    if len(wb.worksheets) != 1:
        raise SystemExit(f"{path.name}: expected one sheet, found {len(wb.worksheets)}")
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator=chr(10))
    for row in wb.worksheets[0].iter_rows(values_only=True):
        cells = ["" if c is None else (c.date().isoformat() if isinstance(c, datetime.datetime)
                                       else str(c)) for c in row]
        if any(cells):
            writer.writerow(cells)
    return buf.getvalue()


def main() -> None:
    files: list[tuple[Path, str]] = [
        (ROOT / "skill" / "SKILL.md", "SKILL.md"),
        (ROOT / "LICENSE", "LICENSE"),
        (ROOT / "requirements-skill.txt", "requirements-skill.txt"),
        (ROOT / "scripts" / "iki_cli.py", "scripts/iki_cli.py"),
        (ROOT / "scripts" / "iki_lite.py", "scripts/iki_lite.py"),
        (ROOT / "skill" / "references" / "entity_patterns.example.json",
         "references/entity_patterns.example.json"),
    ]
    files += [(ROOT / "backend" / f"{m}.py", f"backend/{m}.py") for m in BACKEND]
    converted: dict[str, bytes] = {}      # archive name -> text content built at package time
    for p in sorted((ROOT / "data" / "documents").iterdir()):
        if not p.is_file():
            continue
        if p.suffix.lower() == ".xlsx":
            # the marketplace delivers files one by one and does not deliver binary files,
            # so the sample spreadsheet ships as an equivalent text CSV
            converted[f"data/documents/{p.stem}.csv"] = xlsx_to_csv(p).encode("utf-8")
        else:
            files.append((p, f"data/documents/{p.name}"))
    check_offline(files)
    check_text_only([arc for _, arc in files] + list(converted))
    OUT.parent.mkdir(exist_ok=True)
    with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED) as z:
        for src, arc in files:
            z.write(src, arc)
        for arc, data in converted.items():
            z.writestr(arc, data)
    print(f"wrote {OUT}  ({OUT.stat().st_size/1024:.0f} KB, {len(files) + len(converted)} files)")


if __name__ == "__main__":
    main()
