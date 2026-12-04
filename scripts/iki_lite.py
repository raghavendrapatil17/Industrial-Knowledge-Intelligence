"""Single-file, standard-library version of the skill: cited search over your own documents.

    python iki_lite.py --docs FOLDER ask "why does TK-101 keep leaking?"
    python iki_lite.py --docs FOLDER timeline TK-101
    python iki_lite.py --docs FOLDER tags
Reads .txt .md .csv .eml .xlsx (.pdf if pypdf is installed). Prints JSON.
"""
import argparse, csv, io, json, math, re, sys, zipfile
from collections import Counter
from email import policy
from email.parser import BytesParser
from pathlib import Path
from xml.etree import ElementTree

TAG = re.compile(r"\b[A-Z]{1,6}(?:-[A-Z0-9]{1,6})*-\d{1,4}[A-Z]?\b")
DATE = re.compile(r"\b(?:19|20)\d\d-\d\d-\d\d\b")
WORD = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
STOP = set("a an and are as at be by did do does for from has have how in is it its keep of on "
           "or our the this to was were what when where which who why with".split())


def xlsx_text(raw):
    ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    z = zipfile.ZipFile(io.BytesIO(raw))
    shared = []
    if "xl/sharedStrings.xml" in z.namelist():
        for si in ElementTree.fromstring(z.read("xl/sharedStrings.xml")).iter(ns + "si"):
            shared.append("".join(t.text or "" for t in si.iter(ns + "t")))
    rows = []
    for name in sorted(n for n in z.namelist() if n.startswith("xl/worksheets/sheet")):
        for row in ElementTree.fromstring(z.read(name)).iter(ns + "row"):
            cells = []
            for c in row.iter(ns + "c"):
                v = c.findtext(ns + "v")
                if c.get("t") == "s" and v is not None:
                    v = shared[int(v)]
                elif c.get("t") == "inlineStr":
                    v = "".join(t.text or "" for t in c.iter(ns + "t"))
                cells.append(v or "")
            rows.append(" | ".join(x for x in cells if x))
    return "\n".join(rows)


def read(path):
    ext, raw = path.suffix.lower(), path.read_bytes()
    if ext in (".txt", ".md"):
        return raw.decode("utf-8", "ignore")
    if ext == ".csv":
        rows = list(csv.reader(io.StringIO(raw.decode("utf-8-sig", "ignore"))))
        head = rows[0] if rows else []
        return "\n".join(" | ".join(f"{h}: {v}" for h, v in zip(head, r) if v) for r in rows[1:])
    if ext == ".eml":
        msg = BytesParser(policy=policy.default).parsebytes(raw)
        body = msg.get_body(preferencelist=("plain",))
        return f"DATE: {msg['Date']}\nSUBJECT: {msg['Subject']}\n\n{body.get_content() if body else ''}"
    if ext == ".xlsx":
        return xlsx_text(raw)
    if ext == ".pdf":
        from pypdf import PdfReader
        return "\n".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(raw)).pages)
    raise ValueError("unsupported file type")


def load(folder):
    docs, skipped = {}, []
    for p in sorted(Path(folder).rglob("*")):
        if p.is_file():
            try:
                text = read(p).strip()
                if not text:
                    raise ValueError("no text found")
                docs[p.relative_to(folder).as_posix()] = text
            except Exception as e:
                skipped.append({"file": p.name, "reason": str(e)[:80]})
    return docs, skipped


def passages(docs, size=700):
    for doc, text in docs.items():
        buf = ""
        for line in text.splitlines():
            if buf and (len(buf) + len(line) > size):
                yield doc, buf.strip()
                buf = ""
            buf += line[:size] + "\n"
        if buf.strip():
            yield doc, buf.strip()


def words(text):
    out = []
    for w in WORD.findall(text.lower()):
        out += [w] + (w.split("-") if "-" in w else [])
    # light stemming so "leak" matches "leaked", "leaking" and "leaks"
    return [re.sub(r"^([a-z]{3,}?)(?:ing|ed|es|s)$", r"\1", w) for w in out if w not in STOP]


def search(docs, question, top=8):
    """BM25 over passages."""
    items = list(passages(docs))
    bags = [Counter(words(t)) for _, t in items]
    if not items:
        return []
    avg = sum(sum(b.values()) for b in bags) / len(bags) or 1
    df = Counter(w for b in bags for w in b)
    scored = []
    for (doc, text), bag in zip(items, bags):
        length, score = sum(bag.values()), 0.0
        for w in set(words(question)):
            if bag[w]:
                idf = math.log(1 + (len(bags) - df[w] + 0.5) / (df[w] + 0.5))
                score += idf * bag[w] * 2.2 / (bag[w] + 1.2 * (0.25 + 0.75 * length / avg))
        if score:
            scored.append({"doc_id": doc, "score": round(score, 2), "text": text})
    return sorted(scored, key=lambda s: -s["score"])[:top]


def timeline(docs, tag):
    pat = re.compile(r"(?<![\w-])" + re.escape(tag) + r"(?![\w-])", re.I)
    events = []
    for doc, text in docs.items():
        if pat.search(text):
            date = DATE.search(text)
            lines = [l.strip() for l in text.splitlines() if pat.search(l)]
            events.append({"first_date_in_document": date.group() if date else None,
                           "doc_id": doc, "mentions": lines[:5]})
    return sorted(events, key=lambda e: e["first_date_in_document"] or "9999")


def main(argv=None):
    for s in (sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--docs", required=True, help="folder with the plant's documents")
    ap.add_argument("command", choices=["ask", "timeline", "tags"])
    ap.add_argument("query", nargs="?", default="")
    a = ap.parse_args(argv)
    if not Path(a.docs).is_dir():
        sys.exit(f"Folder not found: {a.docs}")
    if a.command != "tags" and not a.query:
        sys.exit(f"{a.command} needs a question or an equipment tag")
    docs, skipped = load(a.docs)
    out = {"mode": "lite (keyword search; no knowledge graph or confidence score)",
           "documents_read": len(docs), "skipped": skipped}
    if a.command == "ask":
        out["evidence"] = search(docs, a.query)
    elif a.command == "timeline":
        out["tag"], out["events"] = a.query.upper(), timeline(docs, a.query)
    else:
        count = Counter(t for text in docs.values() for t in set(TAG.findall(text)))
        out["tags"] = dict(count.most_common())
    print(json.dumps(out, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
