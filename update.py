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

def nigeria_release(d):
    no = 166 + [2, 5, 7, 9, 11].index(d.month) + (d.year - 2027) * 5
    month = d.strftime("%B")
    base = f"https://www.cbn.gov.ng/Out/{d.year}/CCD/"
    for name in (f"MPC Communique No {no} of {month} {d.year}",
                 f"MPC Communique No. {no} of {month} {d.year}",
                 f"MPC Communique No. {no} {month} {d.day} {d.year}"):
        url = base + name.replace(" ", "%20") + ".pdf"
        r = requests.get(url, timeout=30, headers={"User-Agent": "Mozilla/5.0"})
        if r.ok and r.content[:4] == b"%PDF":
            pages = PdfReader(io.BytesIO(r.content)).pages
            return " ".join(" ".join(p.extract_text() for p in pages).split())


def nigeria_rate(text):
    num = r"(\d+(?:\.\d+)?)"
    mpr = r"(?:Monetary Policy Rate(?: \(MPR\))?|MPR)"
    for pat in (rf"(?:retain|hold|maintain)\w* the {mpr} at {num} per ?cent",
                rf"(?:reduce|lower|cut|raise|increase)\w* the {mpr} by [\d,]+ basis points(?: from [\d.]+ per ?cent)? to {num} per ?cent"):
        m = re.search(pat, text, re.IGNORECASE)
        if m:
            return m.group(1)


def previous(country, event, before):
    older = [x["actual"] for x in events if x["country"] == country
             and x["event"] == event and x["actual"] and x["date"] < before]
    return older[-1] if older else ""


readers = {"Ghana": (ghana_release, rate_from), "Nigeria": (nigeria_release, nigeria_rate)}

for e in list(events):
    d = e["date"]
    if e["event"] != "Rate decision" or e["actual"] or len(d) != 10:
        continue
    day = dt.date.fromisoformat(d)
    if day > today:
        continue
    fetch, parse = readers[e["country"]]
    try:
        text = fetch(day)
        rate = parse(text) if text else None
    except Exception as err:
        print(err)
        text, rate = None, None
    if rate:
        e["actual"] = f"{float(rate):g}%"
        e["previous"] = previous(e["country"], e["event"], d)
    else:
        problems.append(e["country"] + " " + d)

def nigeria_inflation():
    r = requests.get("https://www.cbn.gov.ng/api/GetAllInflationRates",
                     timeout=30, headers={"User-Agent": "Mozilla/5.0"})
    r.raise_for_status()
    rows = sorted(r.json(), key=lambda x: (x["tyear"], x["tmonth"]), reverse=True)
    new, old = rows[0], rows[1]
    name = f"Inflation ({new['period'][:3]})"
    recent = (today - dt.timedelta(days=200)).isoformat()
    if any(x["country"] == "Nigeria" and x["event"] == name and x["date"] >= recent for x in events):
        return
    events.append(dict(date=today.isoformat(), country="Nigeria", event=name,
                       actual=new["allItemsYearOn"] + "%", previous=old["allItemsYearOn"] + "%"))


try:
    nigeria_inflation()
except Exception as err:
    problems.append(f"Nigeria inflation: {err}")

def ghana_monthly():
    t = requests.get("https://statsghana.gov.gh", timeout=30,
                     headers={"User-Agent": "Mozilla/5.0"}).text
    t = re.sub(r"<(script|style).*?</\1>", " ", t, flags=re.S)
    t = " ".join(re.sub(r"<[^>]+>", " ", t).split())
    m = re.search(r"CPI Inflation\(YoY\) (-?[\d.]+)% (\w+) (\d{4}) (\S)\s?([\d.]+) pp", t)
    if not m:
        raise ValueError("figure not found on page")
    value, month, year, sign, change = m.groups()
    name = f"Inflation ({month[:3]})"
    recent = (today - dt.timedelta(days=200)).isoformat()
    if any(x["country"] == "Ghana" and x["event"] == name and x["date"] >= recent for x in events):
        return
    step = float(change) * (1 if sign == "+" else -1)
    events.append(dict(date=today.isoformat(), country="Ghana", event=name,
                       actual=value + "%", previous=f"{float(value) - step:.1f}%"))


try:
    ghana_monthly()
except Exception as err:
    problems.append(f"Ghana inflation: {err}")

events.sort(key=lambda x: x["date"])
json.dump(events, open("data.json", "w"), indent=1)
if problems:
    sys.exit(f"Check by hand: {problems}")
