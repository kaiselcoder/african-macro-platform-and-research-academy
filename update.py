import csv, io, json, re, subprocess, sys, time, datetime as dt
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


def sa_statement_rate(d):
    month = d.strftime("%B").lower()
    url = ("https://www.resbank.co.za/content/dam/sarb/publications/statements/"
           f"monetary-policy-statements/{d.year}/{month}/{month}-statement.pdf")
    try:
        r = requests.get(url, timeout=30, headers={"User-Agent": "Mozilla/5.0"})
        if r.ok and r.content[:4] == b"%PDF":
            pages = PdfReader(io.BytesIO(r.content)).pages
            text = " ".join(" ".join(p.extract_text() for p in pages).split())
            m = re.search(r"(?:keep|leave|maintain|hold|increase|raise|reduce|lower|cut)\w* the (?:SARB )?policy rate"
                          r"[^.]{0,80}?\b(?:at|to) (\d+(?:\.\d+)?) ?(?:%|per ?cent)", text, re.IGNORECASE)
            if m:
                return m.group(1)
    except Exception as err:
        print("SA statement:", err)


def south_africa():
    r = requests.get("https://custom.resbank.co.za/SarbWebApi/WebIndicators/HomePageRates",
                     timeout=30, headers={"User-Agent": "Mozilla/5.0"})
    r.raise_for_status()
    feed = {x["Name"]: x for x in r.json()}
    cpi, rate = feed["CPI"], feed["SARB Policy Rate"]

    month = dt.date.fromisoformat(cpi["Date"][:10])
    name = f"Inflation ({month:%b %Y})"
    value = f"{float(cpi['Value']):.1f}"
    if not any(x["country"] == "South Africa" and x["event"] == name for x in events):
        prior = previous("South Africa", f"Inflation ({month.replace(day=1) - dt.timedelta(days=1):%b %Y})", "9999")
        if not prior and name == "Inflation (Nov 2026)":
            prior = "5.2%"
        events.append(dict(date=release_date("South Africa", value, f"{month:%B}", month.year),
                           country="South Africa", event=name, actual=value + "%", previous=prior))

    # read the statement on decision day; the feed is only a late backup
    seen = dt.date.fromisoformat(rate["Date"][:10])
    for x in events:
        d = x["date"]
        if not (x["country"] == "South Africa" and x["event"] == "Rate decision"
                and not x["actual"] and len(d) == 10):
            continue
        day = dt.date.fromisoformat(d)
        if day > today:
            continue
        new = sa_statement_rate(day)
        if not new and seen >= day + dt.timedelta(days=3):
            new = rate["Value"]
        if new:
            x["actual"] = f"{float(new):.2f}%"
            x["previous"] = previous("South Africa", "Rate decision", d)
        elif day < today:
            problems.append("South Africa rate " + d)


# Kenya and South Africa: added once; figures are not yet read automatically
seed = [("2026-11-19", "South Africa", "7.25%", "7.25%"), ("2026-12-09", "Kenya", "8.75%", "8.75%"),
        ("2027-02", "Kenya", "", "")]
seed += [(f"2027-{d}", "South Africa", "", "") for d in ("01-28", "03-18", "05-27", "07-22", "09-29", "11-25")]
for d, c, a, p in seed:
    if not any(x["country"] == c and x["event"] == "Rate decision" and x["date"][:7] == d[:7] for x in events):
        events.append(dict(date=d, country=c, event="Rate decision", actual=a, previous=p))
if not any(x["country"] == "Kenya" and x["event"] == "Inflation (Nov 2026)" for x in events):
    events.append(dict(date="2026-11", country="Kenya", event="Inflation (Nov 2026)", actual="7.6%", previous=""))


def headlines(query):
    r = requests.get("https://news.google.com/rss/search", timeout=30, params={"q": query})
    r.raise_for_status()
    return [(i.findtext("title", ""), parsedate_to_datetime(i.findtext("pubDate")).date())
            for i in ET.fromstring(r.content).iter("item")]


def agreed(items, start, end, must):
    """A Kenya figure counts only if 3 or more headlines agree on it."""
    seen = {}
    for title, day in items:
        t = title.lower()
        if not (start <= day <= end and all(re.search(w, t) for w in must)):
            continue
        if re.search(r"expect|likely|may |could|preview|forecast|poll|ahead", t):
            continue
        values = set(re.findall(r"(\d+(?:\.\d+)?)\s?(?:%|per ?cent|pc)", t))
        if len(values) == 1:
            seen.setdefault(values.pop(), []).append(day)
    best = max(seen, key=lambda v: len(seen[v]), default=None)
    if best and len(seen[best]) >= 3:
        return best, min(seen[best])


def kenya():
    # Kenya's central bank site blocks scripts, so these figures come from news reports
    for e in events:
        if e["country"] == "Kenya" and e["event"].startswith("Rate") and not e["actual"]:
            start = dt.date.fromisoformat(e["date"][:7] + "-01")
            if today < start:
                continue
            hit = agreed(headlines("Central Bank of Kenya rate MPC"), start, start + dt.timedelta(days=40),
                         [r"cbk|kenya", r"\brate", r"hold|held|keep|kept|retain|cut|raise|hike|lower|maintain"])
            if hit:
                e["previous"] = previous("Kenya", "Rate decision", e["date"])
                e["actual"], e["date"] = f"{float(hit[0]):.2f}%", hit[1].isoformat()

    first = today.replace(day=1)
    # figures come out at the very end of the month or the first days after it
    month = first if today.day >= 26 else (first - dt.timedelta(days=1)).replace(day=1)
    name = f"Inflation ({month:%b %Y})"
    if any(x["country"] == "Kenya" and x["event"] == name for x in events):
        return
    hit = agreed(headlines(f"Kenya inflation {month:%B %Y}"), month.replace(day=26),
                 month + dt.timedelta(days=45), [r"kenya", r"inflation", month.strftime("%B").lower()])
    if hit:
        older = [x for x in events if x["country"] == "Kenya" and x["event"].startswith("Inflation")]
        events.append(dict(date=hit[1].isoformat(), country="Kenya", event=name,
                           actual=hit[0] + "%", previous=older[-1]["actual"] if older else ""))


def rate_decisions():
    for e in events:
        d, c = e["date"], e["country"]
        if c not in ("Ghana", "Nigeria") or e["event"] != "Rate decision" or e["actual"] or len(d) != 10:
            continue
        day = dt.date.fromisoformat(d)
        if day > today:
            continue
        fetch, parse = (ghana_release, rate_from) if c == "Ghana" else (nigeria_release, nigeria_rate)
        try:
            text = fetch(day)
            rate = parse(text) if text else None
        except Exception as err:
            print(c, err)
            rate = None
        if rate:
            e["actual"] = f"{float(rate):g}%"
            e["previous"] = previous(c, "Rate decision", d)
        elif day < today:
            problems.append(f"{c} rate {d}")


# Days of the month when each country's inflation figure is normally due
def release_day():
    due = any(e["event"] == "Rate decision" and not e["actual"] and e["date"] == today.isoformat()
              for e in events)
    kenya_month = any(e["country"] == "Kenya" and not e["actual"] and e["date"] == today.isoformat()[:7]
                      for e in events)
    d = today.day
    windows = [("Ghana", 1, 12), ("Nigeria", 13, 18), ("South Africa", 17, 25), ("Kenya", 27, 31)]
    for country, a, b in windows:
        # inflation out this month already means there is nothing left to wait for
        done = any(e["country"] == country and e["event"].startswith("Inflation")
                   and e["date"][:7] == today.isoformat()[:7] for e in events)
        due = due or (a <= d <= b and not done)
    return due or kenya_month


def nigeria_history():
    r = requests.get("https://www.cbn.gov.ng/api/GetAllInflationRates",
                     timeout=30, headers={"User-Agent": "Mozilla/5.0"})
    r.raise_for_status()
    rows = sorted((x for x in r.json() if x["tyear"] >= 2000 and x["allItemsYearOn"]),
                  key=lambda x: (x["tyear"], x["tmonth"]))
    have = {x["event"] for x in events if x["country"] == "Nigeria"}
    before = ""
    for x in rows:
        name = f"Inflation ({x['period'][:3]} {x['tyear']})"
        value = x["allItemsYearOn"] + "%"
        # dated by the month after the data month; the exact release day is not in the feed
        y, m = x["tyear"] + x["tmonth"] // 12, x["tmonth"] % 12 + 1
        if name not in have:
            events.append(dict(date=f"{y}-{m:02d}", country="Nigeria", event=name,
                               actual=value, previous=before))
        before = value


def add_past(date, country, event, actual, previous_value):
    if not any(x["country"] == country and x["event"] == event and x["date"] == date for x in events) and not (
            event.startswith("Inflation") and any(x["country"] == country and x["event"] == event for x in events)):
        events.append(dict(date=date, country=country, event=event, actual=actual, previous=previous_value))


def bis(flow, key):
    r = requests.get(f"https://stats.bis.org/api/v2/data/dataflow/BIS/{flow}/1.0/{key}",
                     params={"startPeriod": "2000-01", "format": "csv"}, timeout=90)
    r.raise_for_status()
    return [(x["TIME_PERIOD"], float(x["OBS_VALUE"])) for x in csv.DictReader(io.StringIO(r.text))
            if x["OBS_VALUE"] not in ("", "NaN")]


def sa_rate_history():
    before = None
    for day, value in bis("WS_CBPOL", "D.ZA"):
        # later years are already on the page with announcement dates
        if before is not None and value != before and day < "2025":
            add_past(day, "South Africa", "Rate decision", f"{value:.2f}%", f"{before:.2f}%")
        before = value


def sa_inflation_history():
    before = ""
    for month, value in bis("WS_LONG_CPI", "M.ZA.771"):
        y, m = int(month[:4]), int(month[5:7])
        name = f"Inflation ({dt.date(y, m, 1):%b %Y})"
        add_past(f"{y + m // 12}-{m % 12 + 1:02d}", "South Africa", name, f"{value:.1f}%", before)
        before = f"{value:.1f}%"


def yearly_inflation():
    r = requests.get("https://api.worldbank.org/v2/country/GHA;NGA;KEN;ZAF/indicator/FP.CPI.TOTL.ZG",
                     params={"date": "2000:2025", "format": "json", "per_page": 200}, timeout=90)
    r.raise_for_status()
    before = {}
    for x in sorted(r.json()[1], key=lambda x: x["date"]):
        if x["value"] is None:
            continue
        country, value = x["country"]["value"], f"{x['value']:.1f}%"
        add_past(f"{x['date']}-12", country, f"Inflation ({x['date']} average)", value, before.get(country, ""))
        before[country] = value


def imf_monthly():
    r = requests.get("https://api.imf.org/external/sdmx/2.1/data/CPI/GHA+KEN+NGA+ZAF.CPI._T.YOY_PCH_PA_PT.M",
                     params={"startPeriod": "2000"}, timeout=180)
    r.raise_for_status()
    names = {"GHA": "Ghana", "KEN": "Kenya", "NGA": "Nigeria", "ZAF": "South Africa"}
    for series in ET.fromstring(r.content).iter():
        if series.tag.split("}")[-1] != "Series":
            continue
        country = names.get(series.get("COUNTRY") or series.get("REF_AREA"))
        if not country:
            continue
        before = ""
        for obs in sorted(series, key=lambda o: o.get("TIME_PERIOD", "")):
            period, raw = obs.get("TIME_PERIOD"), obs.get("OBS_VALUE")
            if not period or not raw:
                continue
            y, m = int(period[:4]), int(period[-2:])
            value = f"{float(raw):.1f}%"
            add_past(f"{y + m // 12}-{m % 12 + 1:02d}", country,
                     f"Inflation ({dt.date(y, m, 1):%b %Y})", value, before)
            before = value


def load_history():
    # a source that fails is reported in the log and tried again on the next run
    for job in (nigeria_history, sa_rate_history, imf_monthly, sa_inflation_history, yearly_inflation):
        try:
            count = len(events)
            job()
            print(job.__name__, "added", len(events) - count)
        except Exception as err:
            print("::warning::", job.__name__, err)


def save_and_publish():
    events.sort(key=lambda x: x["date"])
    new = json.dumps(events, indent=1)
    if new == open("data.json").read():
        return
    open("data.json", "w").write(new)
    for cmd in (["config", "user.name", "calendar-bot"],
                ["config", "user.email", "bot@users.noreply.github.com"],
                ["commit", "-am", "Update data"], ["pull", "--rebase"], ["push"]):
        subprocess.run(["git"] + cmd)


load_history()
deadline = time.time() + 170 * 60
while True:
    today = dt.date.today()
    problems.clear()
    for check in (rate_decisions, nigeria_inflation, nigeria_history, ghana_monthly, south_africa, kenya):
        try:
            check()
        except Exception as err:
            problems.append(f"{check.__name__}: {err}")
    save_and_publish()
    if not release_day() or time.time() > deadline:
        break
    time.sleep(120)

if problems:
    sys.exit(f"Check by hand: {problems}")
