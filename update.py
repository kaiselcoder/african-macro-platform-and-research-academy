import io, json, re, sys, datetime as dt
import requests
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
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

def release_date(country, value, month, year):
    """Earliest news headline reporting this figure, else the release month only."""
    m = dt.datetime.strptime(month[:3], "%b").month
    start = dt.date(year + m // 12, m % 12 + 1, 1)
    try:
        r = requests.get("https://news.google.com/rss/search", timeout=30,
                         params={"q": f"{country} inflation {value}% {month}"})
        r.raise_for_status()
        found = []
        for item in ET.fromstring(r.content).iter("item"):
            title = item.findtext("title", "")
            day = parsedate_to_datetime(item.findtext("pubDate")).date()
            if (country[:5].lower() in title.lower() and "inflation" in title.lower()
                    and re.search(rf"(?<![\d.]){re.escape(value)}(?!\d|\.\d)", title)
                    and start <= day <= start + dt.timedelta(days=30)):
                found.append(day)
        if found:
            return min(found).isoformat()
    except Exception as err:
        print("date lookup:", err)
    return start.isoformat()[:7]


def nigeria_inflation():
    r = requests.get("https://www.cbn.gov.ng/api/GetAllInflationRates",
                     timeout=30, headers={"User-Agent": "Mozilla/5.0"})
    r.raise_for_status()
    rows = sorted(r.json(), key=lambda x: (x["tyear"], x["tmonth"]), reverse=True)
    new, old = rows[0], rows[1]
    name = f"Inflation ({new['period'][:3]} {new['tyear']})"
    recent = (today - dt.timedelta(days=200)).isoformat()
    if any(x["country"] == "Nigeria" and x["event"] == name and x["date"] >= recent for x in events):
        return
    events.append(dict(date=release_date("Nigeria", new["allItemsYearOn"], new["period"].split()[0], int(new["tyear"])), country="Nigeria", event=name,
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
    name = f"Inflation ({month[:3]} {year})"
    recent = (today - dt.timedelta(days=200)).isoformat()
    if any(x["country"] == "Ghana" and x["event"] == name and x["date"] >= recent for x in events):
        return
    step = float(change) * (1 if sign == "+" else -1)
    events.append(dict(date=release_date("Ghana", value, month, int(year)), country="Ghana", event=name,
                       actual=value + "%", previous=f"{float(value) - step:.1f}%"))


try:
    ghana_monthly()
except Exception as err:
    problems.append(f"Ghana inflation: {err}")

events.sort(key=lambda x: x["date"])
json.dump(events, open("data.json", "w"), indent=1)
if problems:
    sys.exit(f"Check by hand: {problems}")
