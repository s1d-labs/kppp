"""KPPP family. Projects kppp-works / -goods / -services: one queue item per category and publish day (2023-05-20 to today).
Project kppp-eproc: the old eProcurement portal (2007 to 2023, all departments): one item per search slice (status, publish year)
and block of 10 result pages (200 tenders), seeded from eproc_counts.json (counts taken 2026-12-11; see README)."""
import json
from datetime import date, timedelta
from pathlib import Path

FAMILY = json.loads((Path(__file__).parent / "scrape.json").read_text())["family"]
SITE = "https://kppp.karnataka.gov.in"
START = date(2023, 5, 20)           # first tender on the portal (published 20-05-2023)
CATEGORIES = {"works": "WORKS", "goods": "GOODS", "services": "SERVICES"}
# approx tenders per category on 2026-12-11 (status ALL): works 338,640, goods 63,277, services 88,356
EXPECTED = {"WORKS": 338640, "GOODS": 63277, "SERVICES": 88356}


def days(until=None):
    d, end = START, until or date.today()
    while d <= end:
        yield d
        d += timedelta(days=1)


def items(cat, until=None):
    ds = list(days(until))
    per = EXPECTED[cat] / len(ds)
    return [{"key": f"{cat.lower()}-{d:%Y-%m-%d}",
             "payload": {"category": cat, "from": f"{d:%d-%m-%Y}", "to": f"{d:%d-%m-%Y}", "expected": round(per)}} for d in ds]


EPROC_SITE = "https://eproc.karnataka.gov.in"
EPROC_PAGES_PER_ITEM = 10   # result pages (20 tenders each) in one queue item


def eproc_items():
    counts = json.loads((Path(__file__).parent / "eproc_counts.json").read_text())
    out = []
    for year, by_status in sorted(counts.items()):
        for status, n in sorted(by_status.items()):
            pages = -(-n // 20)
            for p0 in range(1, pages + 1, EPROC_PAGES_PER_ITEM):
                p1 = min(p0 + EPROC_PAGES_PER_ITEM - 1, pages)
                out.append({"key": f"{year}-{status.lower()}-p{p0:04d}",
                            "payload": {"status": status, "from": f"01-01-{year}", "to": f"31-12-{year}", "page_from": p0, "page_to": p1,
                                        "expected": min(n, p1 * 20) - (p0 - 1) * 20}})
    return out


PROJECTS = [
    {"name": f"{FAMILY}-{slug}", "title": f"KPPP {cat.title()} tenders", "task": "crawl", "target": "kppp.karnataka.gov.in",
     "env": {"API": f"{SITE}/supplier-registration-service/v1/api/portal-service"},
     "probe": f"{FAMILY}:kppp.karnataka.gov.in", "unit_label": "day", "record_label": "tender", "items": items(cat)}
    for slug, cat in CATEGORIES.items()
] + [
    {"name": f"{FAMILY}-eproc", "title": "Karnataka eProcurement (old portal, 2007-2023) tenders", "task": "eproc",
     "target": "eproc.karnataka.gov.in", "env": {}, "probe": f"{FAMILY}:eproc.karnataka.gov.in", "proxy": "IN", "geo": "IN",   # GitHub runners (US IPs) get no answer: Indian proxies and the India servers
     "unit_label": "200 tenders", "record_label": "tender", "items": eproc_items()}
]

PROBES = [{"name": f"{FAMILY}:eproc.karnataka.gov.in", "url": f"{EPROC_SITE}/eprocurement/common/eproc_tenders_list.seam",
           "expect": "eprocTenders"},
          {"name": f"{FAMILY}:kppp.karnataka.gov.in",
           "url": f"{SITE}/supplier-registration-service/v1/api/portal-service/metrics/get-count", "expect": "liveTenders"}]
