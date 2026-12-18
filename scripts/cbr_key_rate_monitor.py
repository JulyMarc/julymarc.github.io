"""Watch the Bank of Russia English press-release list for a new key rate decision; keep decisions.json in sync.

Parsing is deliberately strict: only the three official sentence templates are accepted (keeps / lowers / raises).
If parsing fails or the page is unreachable, nothing is written to the repo and the owner gets a Telegram alert.
A new decision = a (date, headline) pair not already in decisions.json; it is inserted at the top of the list.

Usage: python3 scripts/cbr_key_rate_monitor.py
"""
import datetime, hashlib, json, re, subprocess, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "studies" / "cbr-rate-forecast" / "decisions.json"
URL = "https://www.cbr.ru/eng/press/keypr/"
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131 Safari/537.36"

HEADLINE_RE = re.compile(
    r"Bank of Russia (?P<verb>keeps|lowers|raises) the key rate\s+"
    r"(?:at (?P<at>\d+\.\d+)% p\.a\.|by (?P<delta>\d+\.\d+) pp to (?P<to>\d+\.\d+)% p\.a\.)",
    re.I)
DATE_RE = re.compile(r"\b(\d{1,2}) (Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]* (\d{4})\b")


def notify(text):
    """Owner alert on any failure or new decision; swallowed if send_tg is unavailable."""
    try:
        subprocess.run(["python3", str(Path.home() / "send_tg.py"), "--plain", f"ЦБ ключевая ставка: {text}"],
                       check=False, timeout=30)
    except Exception:
        pass


def fetch_page():
    r = subprocess.run(["curl", "-s", "-L", "-m", "30", "-A", UA, URL], capture_output=True, text=True)
    if r.returncode != 0 or len(r.stdout) < 1000:
        raise RuntimeError(f"curl rc={r.returncode}, {len(r.stdout)} bytes")
    return r.stdout


def parse_latest(html, prev_rate_pct):
    """Return {date, headline, new_rate_pct, prev_rate_pct, delta_pp, direction} or None if unmatched."""
    match = HEADLINE_RE.search(html)
    if not match: return None
    headline = match.group(0).rstrip(".") + "."
    verb = match.group("verb").lower()
    at = match.group("at"); delta = match.group("delta"); to = match.group("to")
    if verb == "keeps":
        new_rate, direction, delta_pp = float(at), "hold", 0.0
    else:
        new_rate = float(to); delta_pp = round(new_rate - prev_rate_pct, 2); direction = "cut" if verb == "lowers" else "hike"
    # The headline sits next to the first date that looks like "18 December 2026".
    i = match.start()
    date_match = DATE_RE.search(html, i, i + 1500) or DATE_RE.search(html, max(0, i - 1500), i)
    if not date_match: return None
    day, mon, year = date_match.groups()
    iso = datetime.datetime.strptime(f"{day} {mon} {year}", "%d %b %Y").date().isoformat()
    return dict(date=iso, headline=headline, new_rate_pct=round(new_rate, 2),
                prev_rate_pct=round(prev_rate_pct, 2), delta_pp=round(delta_pp, 2), direction=direction)


def load():
    try: return json.loads(OUT.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"schema_version": 1, "source": URL, "updated": "", "decisions": []}


def save_and_publish(doc, new):
    doc["decisions"].insert(0, new)
    doc["updated"] = datetime.date.today().isoformat()
    OUT.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for cmd in (["git", "add", str(OUT)],
                ["git", "commit", "-m", f"CBR decision {new['date']}: {new['headline']}"],
                ["git", "push", "origin", "main"]):
        r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
        if r.returncode:
            raise RuntimeError(f"{' '.join(cmd)}: {r.stderr[:200]}")


def main():
    try:
        html = fetch_page()
    except Exception as e:
        notify(f"не удалось получить {URL}: {e}"); sys.exit(1)
    doc = load()
    prev_rate = doc["decisions"][0]["new_rate_pct"] if doc["decisions"] else 14.0
    item = parse_latest(html, prev_rate)
    if item is None:
        notify(f"сайт ЦБ открылся, но заголовок не распознан (SHA-256 страницы {hashlib.sha256(html.encode()).hexdigest()[:12]}); проверить формат"); sys.exit(1)
    if any(d["date"] == item["date"] for d in doc["decisions"]):  # one decision per meeting date
        print("no new decision"); return
    try:
        save_and_publish(doc, item)
    except Exception as e:
        notify(f"новое решение {item['date']} ({item['headline']}), но git push упал: {e}"); sys.exit(1)
    notify(f"новое решение {item['date']}: {item['headline']} (прежняя ставка {item['prev_rate_pct']}%, новая {item['new_rate_pct']}%)")


if __name__ == "__main__":
    main()
