import hashlib
import json
import os
import re
from datetime import date
from pathlib import Path

import requests
from bs4 import BeautifulSoup

URL = "https://www.ancom.ro/autorizare-ro/radioamatori/radioamatori-sesiuni-de-examinare/"
DB = Path("sessions.json")

NEEDLE = re.compile(r"anun[țţ][ăa]\s+sus[țţ]inerea")
DATE = re.compile(r"(?<![\d.])(\d{1,2})[./-](\d{1,2})[./-](\d{4})(?![\d.])")
DEADLINE = re.compile(r"limit[ăa]\s+de\s+depunere", re.I)
EXAM = re.compile(r"examinarea\s+va\s+avea\s+loc", re.I)


def find_dates(text):
    """Return real dates found in text (invalid ones like 31.02.2026 are skipped)."""
    out = []
    for d, m, y in DATE.findall(text):
        try:
            out.append(date(int(y), int(m), int(d)))
        except ValueError:
            pass
    return out


def clean(tag):
    # no separator: the page splits "14:00" into <strong>1</strong><strong>4:00</strong>
    return re.sub(r"\s+", " ", tag.get_text()).strip()


def load_db():
    if not DB.exists():
        return []
    try:
        return json.loads(DB.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        # don't overwrite a file we can't read
        raise SystemExit(f"{DB} is not valid JSON, fix or delete it first")


def save_db(items):
    tmp = DB.with_suffix(".tmp")
    tmp.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, DB)  # atomic, so a crash can't leave a half-written file


def scrape():
    r = requests.get(URL, headers={"User-Agent": "https://github.com/andreiverse/ancom-radioamateur-exams"},
                     timeout=15, verify=False)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "html.parser")

    starts, seen = [], set()
    for s in soup.find_all(string=NEEDLE):
        p = s.find_parent("p")
        if p is not None and id(p) not in seen:
            seen.add(id(p))
            starts.append(p)

    for p in starts:
        block = [p]
        for sib in p.find_next_siblings():
            if id(sib) in seen:
                break
            block.append(sib)

        paras = [clean(b) for b in block]
        paras = [t for t in paras if t and not t.startswith("____")]

        exam_date = deadline = None
        for t in paras:
            if EXAM.search(t):
                ds = find_dates(t)
                exam_date = ds[0] if ds else None
            elif DEADLINE.search(t):
                ds = find_dates(t)
                deadline = ds[0] if ds else None

        text = "\n".join(paras)
        yield {
            "id": hashlib.md5(text.encode("utf-8")).hexdigest(),
            "text": text,
            "reg_deadline": deadline.isoformat() if deadline else "",
            "exam_date": exam_date.isoformat() if exam_date else "",
        }


MD = Path("README.md")


def render_md(items):
    # newest exam date first; sessions with an unparsed date go last
    ordered = sorted(items, key=lambda it: it["exam_date"] or "", reverse=True)
    dated = [it for it in ordered if it["exam_date"]]
    undated = [it for it in ordered if not it["exam_date"]]
    today = date.today().isoformat()

    lines = ["# ANCOM radio amateur exam sessions", "",
             f"_Updated {today}. {len(items)} sessions, newest first._", ""]
    for it in dated + undated:
        d = it["exam_date"]
        status = "" if not d else (" (upcoming)" if d >= today else " (past)")
        lines.append(f"## {d or 'Date unknown'}{status}")
        lines.append("")
        lines.append(f"- **Exam date:** {d or '?'}")
        lines.append(f"- **Registration deadline:** {it['reg_deadline'] or '?'}")
        lines.append("")
        lines.extend(f"> {line}" for line in it["text"].splitlines())
        lines.append("")

    tmp = MD.with_suffix(".tmp")
    tmp.write_text("\n".join(lines), encoding="utf-8")
    os.replace(tmp, MD)


def main():
    items = load_db()
    known = {it["id"] for it in items}

    added = 0
    for session in scrape():
        if session["id"] in known:
            continue
        if not session["exam_date"] or not session["reg_deadline"]:
            print("warning: could not parse all dates for", session["id"])
        items.append(session)
        known.add(session["id"])
        added += 1
        print("new session:", session["exam_date"] or "?", "| deadline", session["reg_deadline"] or "?")

    if added:
        save_db(items)
    if added or not MD.exists():  # regenerate when data changed, or on first run
        render_md(items)
    print(f"{added} new, {len(items)} total")

if __name__ == "__main__":
    main()