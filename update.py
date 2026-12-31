import io, json, re, sys, datetime as dt
import requests
from pypdf import PdfReader

events = json.load(open("data.json"))
today = dt.date.today()
problems = []

def ghana_release(d):
    month = d.strftime("%B")
    base = f"https://www.bog.gov.gh/wp-content/uploads/{d:%Y/%m}/MPC-Press-Release-{month}-{d.year}"
    for url in (base + ".pdf", base + "-1.pdf"):
        r = requests.get(url, timeout=30, headers={"User-Agent": "Mozilla/5.0"})
        if r.ok and r.content[:4] == b"%PDF":
            pages = PdfReader(io.BytesIO(r.content)).pages
            return " ".join(" ".join(p.extract_text() for p in pages).split())

def rate_from(text):
    num = r"(\d+(?:\.\d+)?)"
    for pat in (rf"Monetary Policy Rate \(MPR\) from {num} percent to {num} percent",
                rf"(?:maintain|keep)\w* the (?:Monetary )?Policy Rate (?:unchanged )?at {num} percent",
                rf"(?:lower|reduce|cut|raise|increase)\w* the (?:Monetary )?Policy Rate by \d+ basis points to {num} percent"):
        m = re.search(pat, text, re.IGNORECASE)
        if m:
            return m.groups()[-1]

for e in events:
    d = e["date"]
    if e["country"] != "Ghana" or e["event"] != "Rate decision" or e["actual"] or len(d) != 10:
        continue
    day = dt.date.fromisoformat(d)
    if day > today:
        continue
    try:
        text = ghana_release(day)
        rate = rate_from(text) if text else None
    except Exception as err:
        print(err)
        rate = None
    if rate:
        older = [x["actual"] for x in events if x["country"] == "Ghana"
                 and x["event"] == "Rate decision" and x["actual"] and x["date"] < d]
        e["actual"] = f"{float(rate):g}%"
        e["previous"] = older[-1] if older else ""
    else:
        problems.append(d)

json.dump(events, open("data.json", "w"), indent=1)
if problems:
    sys.exit(f"Check by hand, no figure found for: {problems}")
