"""
Pipeline tests for the Industrial Knowledge Intelligence platform.
Run:  pytest -q     (from the project root, after python scripts/build_index.py)
"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.entities import extract_entities, normalize
from backend.ingestion import ingest_dir, detect_doc_type
from backend.graph import build_graph


# ---------- entity extraction ----------
def test_extract_equipment_and_regulatory():
    ents = {e.id: e.type for e in extract_entities(
        "PUMP-204 driven by MOTOR-204A in Unit-3, ref WO-2019-0453, OISD-STD-106, A. Nair.")}
    assert ents.get("PUMP-204") == "equipment"
    assert ents.get("MOTOR-204A") == "equipment"
    assert ents.get("UNIT-3") == "location"
    assert ents.get("OISD-STD-106") == "regulatory"
    assert ents.get("WO-2019-0453") == "document"
    assert ents.get("A. Nair") == "personnel"


def test_normalize_tags_uppercased():
    assert normalize("pump-204") == "PUMP-204"


def test_doc_type_detection():
    assert detect_doc_type("DOCUMENT TYPE: Near-Miss Report\n...", "x.txt") == "Near-Miss Report"


# ---------- ingestion + graph ----------
@pytest.fixture(scope="module")
def chunks():
    cs = ingest_dir()
    assert cs, "no chunks — run scripts/generate_corpus.py first"
    return [c.dict() for c in cs]


def test_corpus_ingests(chunks):
    docs = {c["doc_id"] for c in chunks}
    assert len(docs) >= 15


def test_golden_thread_links_across_docs(chunks):
    G = build_graph(chunks)
    assert G.has_node("PUMP-204")
    linked = [n for n in G.neighbors("PUMP-204") if G.nodes[n].get("kind") == "document"]
    # the golden thread must span many document types
    assert len(linked) >= 8


# ---------- engine + agents (needs a built index) ----------
@pytest.fixture(scope="module")
def engine():
    from backend import config
    if not config.INDEX_PATH.exists():
        pytest.skip("index not built — run python scripts/build_index.py")
    from backend.rag import KnowledgeEngine
    return KnowledgeEngine()


def test_ask_returns_cited_answer(engine):
    r = engine.ask("PUMP-204 seal failure history")
    assert r["citations"], "no citations returned"
    assert r["answer"]
    assert 0.0 <= r["confidence"] <= 1.0


def test_ask_cross_document(engine):
    r = engine.ask("What do we know about PUMP-204 failure history and safety concerns?")
    cited = {c["doc_id"] for c in r["citations"]}
    assert len(cited) >= 3  # pulls from multiple documents


def test_rca_is_asset_specific(engine):
    from backend.agents import maintenance_rca
    pump = maintenance_rca(engine, "PUMP-204")
    comp = maintenance_rca(engine, "K-101")
    assert pump["n_failure_events"] > comp["n_failure_events"]
    assert pump["health_score"] < comp["health_score"]


def test_compliance_finds_gaps(engine):
    from backend.agents import compliance_report
    d = compliance_report(engine)
    assert d["summary"]["gaps"] >= 1
    assert d["summary"]["covered"] >= 1


def test_lessons_finds_recurring_patterns(engine):
    from backend.agents import lessons_learned
    d = lessons_learned(engine)
    assert d["stats"]["recurring_patterns"] >= 1


def test_live_upload_and_link(engine):
    # snapshot persisted state so this mutating test leaves no trace
    from backend import config
    index_backup = config.INDEX_PATH.read_bytes()
    graph_backup = config.GRAPH_PATH.read_bytes()
    before = len(engine.all_docs())
    res = engine.add_document("TEST-UPLOAD-PUMP.txt",
        "DOCUMENT TYPE: Work Order\nEQUIPMENT: PUMP-204\nPUMP-204 seal replaced. Ref OISD-STD-105.")
    try:
        assert res["entities_extracted"] >= 2
        assert "PUMP-204" in res["entities"]
        assert res["linked_to_documents"]  # links to existing PUMP-204 docs
        assert len(engine.all_docs()) == before + 1
    finally:
        # restore clean state: source file + persisted index + graph
        (config.DATA_DIR / res["doc_id"]).unlink(missing_ok=True)
        config.INDEX_PATH.write_bytes(index_backup)
        config.GRAPH_PATH.write_bytes(graph_backup)


def test_benchmark_beats_baseline(engine):
    from backend.benchmark import run
    r = run(engine)
    assert r["summary"]["retrieval_hit_rate"] >= r["summary"]["baseline_hit_rate"]


# ---------- security / robustness (from code review) ----------
def test_safe_filename_blocks_traversal():
    from backend.rag import _safe_filename
    assert _safe_filename("../../backend/config.py") == "config.py"
    assert _safe_filename("/etc/passwd") == "passwd.txt"
    assert _safe_filename(r"..\windows\x.txt") == "x.txt"
    assert _safe_filename("report:v2.txt") == "report_v2.txt"   # illegal char sanitised
    assert _safe_filename("notes") == "notes.txt"               # extensionless
    assert "/" not in _safe_filename("a/b/c.txt") and "\\" not in _safe_filename(r"a\b.txt")


def test_empty_corpus_does_not_crash():
    from backend.vectorstore import HybridIndex
    idx = HybridIndex([])                # BM25Okapi([]) would divide by zero
    assert idx.search("anything") == []


def test_personnel_false_positive_filtered():
    from backend.entities import extract_entities
    ids = {e.id: e.type for e in extract_entities("Refer to U. Kingdom; A. Nair signed off.")}
    assert "A. Nair" in ids and ids["A. Nair"] == "personnel"
    assert "U. Kingdom" not in ids


def test_multiformat_ingestion():
    """Structured (csv/xlsx) + unstructured (eml) parsing — heterogeneous documents."""
    from backend.ingestion import parse_bytes
    csv_txt = parse_bytes("x.csv", b"Equipment Tag,Area\nPUMP-204,Area-7\n")
    assert "PUMP-204" in csv_txt and "Spreadsheet" in csv_txt
    eml_txt = parse_bytes("x.eml", b"From: a@b\nSubject: PUMP-204 note\n\nBody mentions PUMP-204.")
    assert "PUMP-204" in eml_txt and "Email" in eml_txt
    import openpyxl, io
    wb = openpyxl.Workbook(); ws = wb.active; ws.append(["Tag"]); ws.append(["PUMP-204"])
    buf = io.BytesIO(); wb.save(buf)
    assert "PUMP-204" in parse_bytes("x.xlsx", buf.getvalue())


def test_ocr_ingestion():
    """OCR reads a scanned form/photo into text (Computer Vision / Document Intelligence)."""
    try:
        import rapidocr_onnxruntime  # noqa
        from PIL import Image, ImageDraw
    except Exception:
        pytest.skip("OCR engine not installed")
    import io
    img = Image.new("RGB", (400, 60), "white")
    ImageDraw.Draw(img).text((8, 20), "PUMP-204 OISD-STD-106", fill="black")
    buf = io.BytesIO(); img.save(buf, "PNG")
    from backend.ingestion import parse_bytes
    text = parse_bytes("scan.png", buf.getvalue())
    assert "PUMP-204" in text.replace(" ", "")


def test_pid_digitisation():
    """A P&ID/drawing image is digitised into tags AND inferred connections (not just OCR)."""
    try:
        import rapidocr_onnxruntime  # noqa
        from PIL import Image, ImageDraw
    except Exception:
        pytest.skip("OCR engine not installed")
    import io
    img = Image.new("RGB", (700, 200), "white")
    d = ImageDraw.Draw(img)
    for t, x in [("PUMP-204", 40), ("VALVE-77", 300), ("B-301", 560)]:
        d.text((x, 90), t, fill="black")
    buf = io.BytesIO(); img.save(buf, "PNG")
    from backend.ingestion import parse_bytes
    text = parse_bytes("PID-U3.png", buf.getvalue())
    assert "P&ID" in text and "connected to" in text
    assert "PUMP-204" in text.replace(" ", "")


def test_live_sensors_and_rca_fusion(engine):
    from backend import sensors
    r = sensors.current_readings("PUMP-204")
    assert r["readings"] and all("status" in x for x in r["readings"])
    from backend.agents import maintenance_rca
    assert "live_conditions" in maintenance_rca(engine, "PUMP-204")


def test_lessons_external_industry_match(engine):
    from backend.agents import lessons_learned
    d = lessons_learned(engine)
    assert d["external_matches"] >= 1
    assert any(p.get("industry_match") for p in d["patterns"])


def test_feedback_log():
    from backend import audit
    backup = audit._FEEDBACK.read_bytes() if audit._FEEDBACK.exists() else None
    try:
        before = audit.feedback_stats()["total"]
        audit.log_feedback("Is PUMP-204 at risk?", "up")
        s = audit.feedback_stats()
        assert s["total"] == before + 1 and s["up"] >= 1
    finally:
        if backup is not None:
            audit._FEEDBACK.write_bytes(backup)
        else:
            audit._FEEDBACK.unlink(missing_ok=True)


def test_grounding_gate(engine):
    good = engine.ask("What do we know about PUMP-204 failure history and safety concerns?")
    assert good["grounded"] is True and good["advisory"] is None
    off = engine.ask("quarterly revenue forecast marketing strategy")
    assert off["grounded"] is False and off["advisory"]   # flagged for verification


# ---------- regression + skill CLI ----------
def test_every_failure_theme_has_a_specific_recommendation():
    from backend.agents import _THEMES, _RECOMMENDATION_BY_THEME
    assert set(_THEMES) <= set(_RECOMMENDATION_BY_THEME), \
        f"themes without a recommendation: {set(_THEMES) - set(_RECOMMENDATION_BY_THEME)}"


def test_skill_cli_ask_returns_cited_json(tmp_path):
    import json, subprocess
    root = Path(__file__).resolve().parent.parent
    out = subprocess.run(
        [sys.executable, str(root / "scripts" / "iki_cli.py"), "--storage", str(tmp_path),
         "ask", "What is the vibration alarm setpoint for PUMP-204?"],
        capture_output=True, text=True, encoding="utf-8", check=True).stdout
    data = json.loads(out)
    assert data["citations"] and "mode" not in data
    assert any(c["doc_id"] == "insp-INS-2024-0210.txt" for c in data["citations"])


# ---------- improvements ----------
def test_sentence_split_keeps_initials_together():
    from backend.ingestion import split_sentences
    out = split_sentences("Inspector: A. Nair reported 6.9 mm/s. Next, e.g. this. Done!")
    assert out[0] == "Inspector: A. Nair reported 6.9 mm/s."
    assert len(out) == 3


def test_long_spreadsheet_split_on_rows_with_header_repeated():
    from backend.ingestion import _split_sections
    header = "COLUMNS: Date, Equipment, Value"
    rows = "\n".join(f"Date: 2024-01-{i%28+1:02d} | Equipment: PUMP-{200+i} | Value: {i}" for i in range(60))
    chunks = _split_sections(f"DOCUMENT TYPE: Spreadsheet / Data Export\n{header}\n{rows}")
    assert len(chunks) > 1
    assert all(len(c) <= 1300 for c in chunks)
    assert all(header in c for c in chunks[1:])           # header repeated
    assert all(line.startswith(("Date:", "DOCUMENT", "COLUMNS")) for c in chunks for line in c.split("\n"))


def test_custom_entity_patterns(tmp_path, monkeypatch):
    import json
    f = tmp_path / "pats.json"
    f.write_text(json.dumps([{"type": "equipment", "pattern": r"\bTK-\d{3}\b"},
                             {"type": "bogus", "pattern": "x"}, {"type": "equipment", "pattern": "("}]))
    monkeypatch.setenv("IKI_ENTITY_PATTERNS", str(f))
    ents = {e.id: e.type for e in extract_entities("Tank TK-101 leaked near PUMP-204")}
    assert ents.get("TK-101") == "equipment" and ents.get("PUMP-204") == "equipment"


def test_benchmark_counts_only_retrieval_hits_for_headline(engine):
    from backend.benchmark import run
    s = run(engine)["summary"]
    assert s["hit_rate_with_graph_expansion"] >= s["retrieval_hit_rate"]


def test_compliance_ignores_regulation_text_as_evidence(engine):
    from backend.agents import compliance_report
    for r in compliance_report(engine)["requirements"]:
        assert not any(engine.doc_type(d).startswith("Regulatory") for d in r["evidence"])


def test_api_key_protects_api_but_not_health(monkeypatch):
    pytest.importorskip("fastapi"); pytest.importorskip("httpx")
    monkeypatch.setenv("IKI_API_KEY", "secret")
    from fastapi.testclient import TestClient
    from backend.main import app
    c = TestClient(app)
    assert c.get("/api/health").status_code == 200
    assert c.get("/api/documents").status_code == 401
    assert c.get("/api/documents", headers={"x-api-key": "secret"}).status_code != 401


def test_shipped_example_pattern_file_is_valid(monkeypatch):
    root = Path(__file__).resolve().parent.parent
    monkeypatch.setenv("IKI_ENTITY_PATTERNS", str(root / "skill" / "references" / "entity_patterns.example.json"))
    ents = {e.id: e.type for e in extract_entities("TK-101 and MOC-2025-014 in Plant-B")}
    assert ents.get("TK-101") == "equipment"
    assert ents.get("MOC-2025-014") == "document"
    assert ents.get("PLANT-B") == "location" or ents.get("Plant-B") == "location"


def test_retrieval_works_on_a_tiny_corpus():
    """BM25 IDF collapses with 1-2 documents; the fallback must still find the chunk."""
    from backend.vectorstore import HybridIndex
    idx = HybridIndex([{"chunk_id": "a::0", "doc_id": "a", "doc_type": "x",
                        "text": "Equipment TK-101 leaked near the base.", "order": 0}])
    hits = idx.search("What happened to TK-101?")
    assert [h.chunk_id for h in hits] == ["a::0"]
    assert idx.search("completely unrelated zzz") == []


def test_offline_answer_keeps_short_factual_sentences():
    from backend.llm import _offline
    ctx = [{"doc_id": "wo.txt", "doc_type": "x",
            "text": "Equipment TK-101 leaked. Inspector: A. Nair found corrosion at the base."}]
    ans = _offline("What happened to TK-101?", ctx)
    assert "TK-101 leaked" in ans and "[wo.txt]" in ans


# ---------- skill hardening ----------
def test_wrapped_lines_are_rejoined_but_structure_is_kept():
    from backend.ingestion import split_sentences
    out = split_sentences(
        "Reliability flag raised: recurring seal/\nbearing distress on PUMP-204 indicates a systemic\n"
        "issue upstream of Boiler B-301.\n- Item one\n- Item two\n"
        "Date: 2024-01-01 | Equipment: P-1\nDate: 2024-01-02 | Equipment: P-2")
    assert out[0] == ("Reliability flag raised: recurring seal/bearing distress on PUMP-204 "
                      "indicates a systemic issue upstream of Boiler B-301.")
    assert out[1:3] == ["- Item one", "- Item two"]
    assert len(out) == 5        # table rows stay separate


def test_offline_answer_has_no_double_bullets():
    from backend.llm import _offline
    ctx = [{"doc_id": "p.txt", "doc_type": "x", "text": "- No active seal leak on PUMP-204 today."}]
    assert "- - " not in _offline("seal leak on PUMP-204?", ctx)


def test_skill_zip_is_offline_only(tmp_path):
    import zipfile, importlib.util
    root = Path(__file__).resolve().parent.parent
    spec = importlib.util.spec_from_file_location("package_skill", root / "scripts" / "package_skill.py")
    pkg = importlib.util.module_from_spec(spec); spec.loader.exec_module(pkg)
    pkg.OUT = tmp_path / "skill.zip"
    pkg.main()
    with zipfile.ZipFile(pkg.OUT) as z:
        names = z.namelist()
        assert "SKILL.md" in names and "LICENSE" in names
        assert "backend/llm_providers.py" not in names and "backend/dense.py" not in names
        blob = " ".join(z.read(n).decode("utf-8", "ignore").lower() for n in names if n.endswith(".py"))
    for word in ("anthropic", "openai", "api_key", "sentence_transformers", "urllib", "socket"):
        assert word not in blob


def test_engine_works_without_provider_modules(monkeypatch):
    """Simulates the skill package: no hosted provider installed -> offline answers."""
    from backend import llm
    monkeypatch.setattr(llm, "_providers", None)
    assert llm.available() is False and llm.provider_name() == "offline"
    ans, mode = llm.generate_answer("q", [{"doc_id": "a", "doc_type": "x",
                                           "text": "Pump PUMP-204 had a seal leak last week."}])
    assert mode == "offline"


def test_skill_md_is_valid_and_tells_agent_to_fail_honestly(tmp_path):
    """SKILL.md must name the skill, point only at files that ship in the zip, and tell the
    agent not to fabricate results when the script is unavailable."""
    import re, zipfile, importlib.util
    root = Path(__file__).resolve().parent.parent
    text = (root / "skill" / "SKILL.md").read_text(encoding="utf-8")
    front = re.match(r"^---\n(.*?)\n---\n", text, re.S).group(1)
    assert "name: industrial-knowledge-intelligence" in front and "description:" in front
    assert "Do not guess" in text and "fabricate" in text
    spec = importlib.util.spec_from_file_location("package_skill", root / "scripts" / "package_skill.py")
    pkg = importlib.util.module_from_spec(spec); spec.loader.exec_module(pkg)
    pkg.OUT = tmp_path / "skill.zip"; pkg.main()
    names = set(zipfile.ZipFile(pkg.OUT).namelist())
    referenced = set(re.findall(r"(?:scripts|references)/[\w.\-]+", text)) | {"requirements-skill.txt"}
    assert referenced <= names, f"SKILL.md references files not in the zip: {referenced - names}"


def test_skill_zip_ships_only_text_files_and_converts_the_sample_spreadsheet(tmp_path):
    """Agensi delivers files as text; the binary sample .xlsx must ship as an equivalent .csv."""
    import zipfile, importlib.util
    root = Path(__file__).resolve().parent.parent
    spec = importlib.util.spec_from_file_location("package_skill", root / "scripts" / "package_skill.py")
    pkg = importlib.util.module_from_spec(spec); spec.loader.exec_module(pkg)
    pkg.OUT = tmp_path / "skill.zip"; pkg.main()
    z = zipfile.ZipFile(pkg.OUT)
    names = z.namelist()
    assert not [n for n in names if n.endswith(".xlsx")]
    assert "data/documents/inspection-vibration-log.csv" in names
    for n in names:                                  # every file decodes as text
        z.read(n).decode("utf-8")
    from backend.ingestion import parse_bytes
    text = parse_bytes("log.csv", z.read("data/documents/inspection-vibration-log.csv"))
    assert "PUMP-204" in text and "6.9" in text and "2024-02-10" in text


def test_packager_rejects_binary_files():
    import importlib.util
    root = Path(__file__).resolve().parent.parent
    spec = importlib.util.spec_from_file_location("package_skill", root / "scripts" / "package_skill.py")
    pkg = importlib.util.module_from_spec(spec); spec.loader.exec_module(pkg)
    with pytest.raises(SystemExit):
        pkg.check_text_only(["data/documents/log.xlsx"])


def test_csv_title_comes_from_the_file_name():
    from backend.ingestion import parse_bytes
    text = parse_bytes("inspection-vibration-log.csv", b"Date,Equipment\n2024-02-10,PUMP-204\n")
    assert "TITLE: inspection vibration log" in text


# ---------- single-file lite mode ----------
def _lite():
    import importlib.util
    path = Path(__file__).resolve().parent.parent / "scripts" / "iki_lite.py"
    spec = importlib.util.spec_from_file_location("iki_lite", path)
    mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    return mod


def test_lite_runs_alone_on_a_managers_own_folder(tmp_path):
    """Copy ONLY iki_lite.py elsewhere and run it on a new folder in several formats."""
    import json, shutil, subprocess, openpyxl
    docs = tmp_path / "PlantDocs"; (docs / "2025").mkdir(parents=True)
    (docs / "wo.txt").write_text("DATE: 2025-03-02\nTank TK-101 leaked at the base. Corrosion found.\n", encoding="utf-8")
    (docs / "2025" / "log.csv").write_text("Date,Equipment,Notes\n2025-01-10,TK-101,thickness low\n", encoding="utf-8")
    wb = openpyxl.Workbook(); wb.active.append(["Date", "Equipment"]); wb.active.append(["2025-05-05", "TK-101"])
    wb.save(docs / "register.xlsx")
    (docs / "photo.bin").write_bytes(b"\x00\x01")
    script = shutil.copy(Path(__file__).resolve().parent.parent / "scripts" / "iki_lite.py", tmp_path / "alone.py")

    def run(*args):
        return json.loads(subprocess.run([sys.executable, "-I", str(script), "--docs", str(docs), *args],
                                         capture_output=True, text=True, encoding="utf-8", check=True).stdout)

    ans = run("ask", "why did TK-101 leak?")
    assert ans["documents_read"] == 3 and ans["evidence"][0]["doc_id"] == "wo.txt"
    assert [s["file"] for s in ans["skipped"]] == ["photo.bin"] and "confidence" not in ans
    line = run("timeline", "tk-101")
    assert [e["doc_id"] for e in line["events"]] == ["2025/log.csv", "wo.txt", "register.xlsx"]
    assert run("tags")["tags"]["TK-101"] == 3


def test_lite_on_sample_plant_and_empty_search():
    lite = _lite()
    docs, skipped = lite.load(Path(__file__).resolve().parent.parent / "data" / "documents")
    assert not skipped, skipped
    cited = [h["doc_id"] for h in lite.search(docs, "Why is PUMP-204 vibration rising?")]
    assert "WO-2024-1187.txt" in cited or "insp-INS-2024-0210.txt" in cited
    assert lite.search(docs, "zzzz qqqq") == []


def test_lite_stays_small_and_standard_library_only():
    import re
    text = (Path(__file__).resolve().parent.parent / "scripts" / "iki_lite.py").read_text(encoding="utf-8")
    assert len(text.encode()) < 7000                     # small enough to copy exactly
    assert not re.search(r"^\s*(?:from|import) (?:backend|rank_bm25|networkx|numpy|openpyxl)", text, re.M)


# ---------- never report "healthy" from missing data ----------
def test_no_recognised_records_means_unknown_not_healthy(tmp_path):
    import json, subprocess
    docs = tmp_path / "docs"; docs.mkdir()
    (docs / "case_study.txt").write_text(
        "The P-5A pump seal leaked repeatedly. P-5A later released liquid and a fire followed.\n", encoding="utf-8")
    (docs / "entity_patterns.json").write_text(
        json.dumps([{"type": "equipment", "pattern": r"\bP-\d{1,2}[A-Z]?\b"}]), encoding="utf-8")
    root = Path(__file__).resolve().parent.parent
    out = subprocess.run([sys.executable, str(root / "scripts" / "iki_cli.py"), "--docs", str(docs),
                          "--storage", str(tmp_path / "idx"), "rca", "P-5A"],
                         capture_output=True, text=True, encoding="utf-8", check=True).stdout
    d = json.loads(out)
    assert d["health_label"].startswith("Unknown") and d["health_score"] is None
    assert "does NOT mean it is healthy" in d["narrative"]
    assert d["documents_not_scored"] == ["case_study.txt"]
    assert "live_conditions" not in d          # no simulated readings on a user's own documents


def test_overview_and_report_cope_with_unknown_health(engine):
    from backend.analytics import operations_overview, entity_profile
    from backend.reports import rca_report_html
    assets = operations_overview(engine)["assets"]
    scores = [a["health_score"] for a in assets]
    assert scores == sorted(scores, key=lambda s: (s is None, s or 0))
    assert "n/a" in rca_report_html(engine, "NOPE-999")
    assert entity_profile(engine, "PUMP-204")["health"]["score"] is not None


def test_lite_finds_single_digit_tags():
    assert _lite().TAG.findall("Pump P-5A and P-5B failed") == ["P-5A", "P-5B"]
