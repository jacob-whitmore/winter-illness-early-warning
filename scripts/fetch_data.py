"""Fetch the latest weekly data for the Winter illness early warning dashboard.

Writes three CSV files in data/ plus data/updated.json, which records when each
source last refreshed. If a source fails (Google Trends sometimes blocks
automated requests), the previous file is kept and the failure is recorded, so
the page can say how old each source is.
"""

import csv
import datetime as dt
import json
import pathlib
import random
import sys
import time

import requests

ROOT = pathlib.Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
STATUS_FILE = DATA / "updated.json"

TRENDS_TERMS = [
    ("flu", "flu"),
    ("flu_symptoms", "flu symptoms"),
    ("cold_symptoms", "cold symptoms"),
    ("sore_throat", "sore throat"),
    ("cough", "cough"),
    ("norovirus", "norovirus"),
    ("sickness_bug", "sickness bug"),
]

UKHSA = "https://api.ukhsa-dashboard.data.gov.uk/themes/infectious_disease/sub_themes"
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"}


def now():
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def strip_json(text):
    return json.loads(text[text.index("{"):])


# ---------------- Google Trends ----------------

def trends_term(session, keyword):
    req = {"comparisonItem": [{"keyword": keyword, "geo": "GB", "time": "today 5-y"}], "category": 0, "property": ""}
    r = session.get("https://trends.google.com/trends/api/explore",
                    params={"hl": "en-GB", "tz": "0", "req": json.dumps(req)}, timeout=30)
    r.raise_for_status()
    widget = next(w for w in strip_json(r.text)["widgets"] if w["id"] == "TIMESERIES")
    r2 = session.get("https://trends.google.com/trends/api/widgetdata/multiline",
                     params={"hl": "en-GB", "tz": "0", "req": json.dumps(widget["request"]), "token": widget["token"]},
                     timeout=30)
    r2.raise_for_status()
    points = strip_json(r2.text)["default"]["timelineData"]
    return [(dt.datetime.fromtimestamp(int(p["time"]), dt.timezone.utc).date().isoformat(),
             p["value"][0], 1 if p.get("isPartial") else 0) for p in points]


def fetch_trends():
    session = requests.Session()
    session.headers.update(UA)
    session.get("https://trends.google.com/trends/explore", params={"geo": "GB", "hl": "en-GB"}, timeout=30)
    series = {}
    for col, kw in TRENDS_TERMS:
        for attempt in range(4):
            try:
                series[col] = trends_term(session, kw)
                break
            except Exception as exc:  # noqa: BLE001
                if attempt == 3:
                    raise RuntimeError(f"Google Trends failed for '{kw}': {exc}") from exc
                time.sleep(20 * (attempt + 1) + random.random() * 5)
        time.sleep(4 + random.random() * 3)
    weeks = [w for w, _, _ in series["flu"]]
    for col, _ in TRENDS_TERMS:
        if [w for w, _, _ in series[col]] != weeks:
            raise RuntimeError(f"Google Trends weeks did not line up for {col}")
    rows = []
    for i, week in enumerate(weeks):
        row = {"week_starting": week}
        for col, _ in TRENDS_TERMS:
            row[col] = series[col][i][1]
        row["partial_week"] = series["flu"][i][2]
        rows.append(row)
    write_csv("google_trends_uk_weekly.csv", ["week_starting"] + [c for c, _ in TRENDS_TERMS] + ["partial_week"], rows)
    return weeks[-1]


# ---------------- UKHSA ----------------

def ukhsa_series(path):
    url = f"{UKHSA}/{path}"
    params = {"page_size": 365, "format": "json"}
    out = []
    while url:
        r = requests.get(url, params=params, headers=UA, timeout=60)
        r.raise_for_status()
        j = r.json()
        out.extend(j["results"])
        url, params = j.get("next"), None
    return out


def fetch_ukhsa():
    base = "respiratory/topics/Influenza/geography_types/Nation/geographies/England/metrics/"
    start = (dt.date.today() - dt.timedelta(weeks=262)).isoformat()

    def by_week(rows):
        return {r["date"]: r["metric_value"] for r in rows
                if r.get("age") == "all" and r.get("stratum") == "default" and r["date"] >= start}

    pos = by_week(ukhsa_series(base + "influenza_testing_positivityByWeek"))
    adm = by_week(ukhsa_series(base + "influenza_healthcare_hospitalAdmissionRateByWeek"))
    weeks = sorted(set(pos) & set(adm))
    write_csv("ukhsa_flu_england_weekly.csv", ["week_starting", "flu_admissions_per_100k", "flu_test_positivity_pct"],
              [{"week_starting": w, "flu_admissions_per_100k": adm[w], "flu_test_positivity_pct": pos[w]} for w in weeks])

    noro = ukhsa_series("gastrointestinal/topics/norovirus/geography_types/Nation/geographies/England/metrics/norovirus_cases_count")
    count = {r["date"]: r["metric_value"] for r in noro if r.get("stratum") == "count"}
    avg = {r["date"]: r["metric_value"] for r in noro if r.get("stratum") == "five_season_average"}
    nweeks = sorted(set(count) & set(avg))
    write_csv("ukhsa_norovirus_england_weekly.csv", ["week_starting", "norovirus_lab_reports", "five_season_average"],
              [{"week_starting": w, "norovirus_lab_reports": count[w], "five_season_average": avg[w]} for w in nweeks])
    return weeks[-1]


REGIONS = ["East Midlands", "East of England", "London", "North East", "North West",
           "South East", "South West", "West Midlands", "Yorkshire and Humber"]


def fetch_ukhsa_regions():
    start = (dt.date.today() - dt.timedelta(weeks=262)).isoformat()
    rows = []
    for region in REGIONS:
        base = ("respiratory/topics/Influenza/geography_types/UKHSA%20Region/geographies/"
                + requests.utils.quote(region) + "/metrics/")
        pos = {r["date"]: r["metric_value"] for r in ukhsa_series(base + "influenza_testing_positivityByWeek")
               if r.get("age") == "all" and r["date"] >= start}
        adm = {r["date"]: r["metric_value"] for r in ukhsa_series(base + "influenza_healthcare_hospitalAdmissionRateByWeek")
               if r.get("age") == "all" and r["date"] >= start}
        if len(pos) < 20:
            raise RuntimeError(f"UKHSA region {region}: only {len(pos)} weeks of positivity")
        for w in sorted(pos):
            rows.append({"week_starting": w, "region": region,
                         "flu_admissions_per_100k": adm.get(w, ""), "flu_test_positivity_pct": pos[w]})
        time.sleep(1)
    write_csv("ukhsa_flu_regions_weekly.csv",
              ["week_starting", "region", "flu_admissions_per_100k", "flu_test_positivity_pct"], rows)
    return max(r["week_starting"] for r in rows)


def write_csv(name, fields, rows):
    if len(rows) < 20:
        raise RuntimeError(f"{name}: only {len(rows)} rows returned, keeping the previous file")
    with open(DATA / name, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def main():
    status = json.loads(STATUS_FILE.read_text()) if STATUS_FILE.exists() else {}
    ok = 0
    for key, fn in (("google_trends", fetch_trends), ("ukhsa", fetch_ukhsa), ("ukhsa_regions", fetch_ukhsa_regions)):
        entry = status.get(key, {})
        entry["last_attempt"] = now()
        try:
            entry["latest_week"] = fn()
            entry["last_success"] = entry["last_attempt"]
            entry["last_error"] = None
            ok += 1
            print(f"{key}: updated to week {entry['latest_week']}")
        except Exception as exc:  # noqa: BLE001
            entry["last_error"] = str(exc)[:300]
            print(f"{key}: FAILED, keeping previous data: {exc}", file=sys.stderr)
        status[key] = entry
    STATUS_FILE.write_text(json.dumps(status, indent=2) + "\n")
    if ok == 0:
        sys.exit(1)


if __name__ == "__main__":
    main()
