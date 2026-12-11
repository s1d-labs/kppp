"""The family's `eproc` task: the old Karnataka eProcurement portal (eproc.karnataka.gov.in, 2007 to May 2023), all departments.

One queue item = one search slice (status and publish-date window) and a block of result pages (20 tenders per page).
For each tender: the details page; for tenders that can have a selected supplier, the Bid Evaluation Results page.
The award link works once per rendered page, so the page is shown again before each award (see eproc.py).
Try without the hub: python crawl_eproc.py --local AWARDED 01-03-2019 31-03-2019 1 1
"""
import json
import os
import sys
import time

import requests
from scrape_hub_client import HubClient, LocalHub, stop_flag, timed_request

import eproc

PROJECT = os.environ.get("SCRAPE_POOL_PROJECT", "")
DEADLINE = time.time() + float(os.environ.get("SCRAPE_MAX_HOURS", "1")) * 3600 - 120
UA = "s1d-labs scraper (https://github.com/s1d-labs)"


def slash(d):
    """'01-03-2019' -> '01/03/2019' (the portal's form format)."""
    return d.replace("-", "/")


def process_item(hub, http, payload, stop, pace):
    """Yield (record_id, data) for the tenders of one item. Raises eproc.PortalError / RuntimeError (the item is retried later)."""
    status, frm, to = payload["status"], slash(payload["from"]), slash(payload["to"])
    p0, p1 = payload.get("page_from", 1), payload.get("page_to", 10**6)
    S = eproc.Session(http, pace)
    S.open()
    soup = S.search(status, frm, to)
    if eproc.no_results(soup):
        return
    page = p0
    if page > 1:
        soup = S.goto(page)
    while page <= p1:
        rows = eproc.parse_results(soup)
        if not rows:
            return
        details = {}
        for row in rows:  # detail links keep working on the rendered page; the award link does not (below)
            if stop.is_set() or time.time() > DEADLINE:
                raise RuntimeError("out of time")
            try:
                if row["detail_href"]:
                    dsoup = S.get(row["detail_href"])
                    details[row["tender_number"]] = (eproc.parse_detail(dsoup), eproc.parse_detail_lists(dsoup))
            except eproc.PortalError as e:
                hub.failure("detail", row["tender_number"], str(e)[:150])
        for row in rows:
            num, awards, award_error = row["tender_number"], [], False
            if status in eproc.AWARD_STATUSES and row["award_href"]:
                try:
                    soup = S.goto(page)  # fresh render: the award link works once per render
                    fresh = {r["tender_number"]: r for r in eproc.parse_results(soup)}
                    awards = S.award(fresh[num]["award_href"], num)
                except eproc.SessionExpired:
                    # old tenders: the portal cannot build the award page. Keep the tender without a winner, flagged.
                    award_error = True
                    hub.metric("award_error")
                    soup = S.recover(page)
                except (eproc.PortalError, KeyError) as e:
                    hub.failure("award", num, str(e)[:150])
                    continue
            if num not in details and row["detail_href"]:
                continue  # detail failed: leave the tender for the retry, do not store a half record
            d, lists = details.get(num, (None, None))
            rid, rec = eproc.build_record(row, status, d, lists, awards)
            if award_error:
                rec["details"]["fields"]["award_page"] = "error"
            yield rid, rec
        if len(rows) < 20:
            return
        page += 1
        if page <= p1:
            soup = S.goto(page)


def make_http(hub, session):
    return lambda method, url, **kw: timed_request(hub, session, method, url, timeout=60, **kw)


def local(status, frm, to, p0, p1):
    hub = LocalHub()
    s = requests.Session(); s.headers["User-Agent"] = UA
    n = 0
    for rid, data in process_item(hub, make_http(hub, s), {"status": status, "from": frm, "to": to, "page_from": int(p0), "page_to": int(p1)},
                                  stop_flag(install=False), lambda: 0.4):
        print(json.dumps({"record_id": rid, "data": data}, ensure_ascii=False)); n += 1
    print(f"{n} records, counters {hub.counts}", file=sys.stderr)


def main():
    hub = HubClient(PROJECT, job_index=int(os.environ.get("SCRAPE_JOB_INDEX", "0")), total_jobs=int(os.environ.get("SCRAPE_TOTAL_JOBS", "1")))
    stop = stop_flag()
    s = requests.Session(); s.headers["User-Agent"] = UA
    http = make_http(hub, s)
    pace = lambda: max(0.4, hub.settings.get("delay_ms", 0) / 1000)
    try:
        while time.time() < DEADLINE and not stop.is_set():
            if hub.settings.get("paused"):
                time.sleep(30); continue
            items = hub.claim(1, steal=True, retry_failed=True)
            if not items:
                break
            item, n = items[0], 0
            try:
                for rid, data in process_item(hub, http, item["payload"], stop, pace):
                    hub.record(rid, data); n += 1
            except (RuntimeError, eproc.PortalError) as e:  # PortalError is a RuntimeError
                hub.complete([item["key"]], "failed", error=str(e)[:100], fetched=n)
                continue
            hub.complete([item["key"]], "done", fetched=n)
        hub.close("failed", "stopped by signal") if stop.is_set() else hub.close()
    except BaseException as e:
        hub.close("failed", f"{type(e).__name__}: {e}"[:200])
        raise


if __name__ == "__main__":
    if sys.argv[1:2] == ["--local"]:
        local(*(sys.argv[2:7] if len(sys.argv) >= 7 else ("AWARDED", "01-03-2019", "31-03-2019", "1", "1")))
    else:
        main()
