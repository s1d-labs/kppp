"""The family's `crawl` task: Karnataka Public Procurement Portal (KPPP, kppp.karnataka.gov.in).

KPPP is an Angular app on a public JSON API (no login, no captcha). One queue item = one category (GOODS, WORKS, SERVICES) and one
publish-date window. The task pages through the search list (100 per page), fetches the full view of each tender, and for tenders
that have a selected bid (awarded or evaluation done) the selected bid (winner name and bid value).
Try without the hub: python crawl.py --local 'WORKS 05-12-2026 05-12-2026'   (or --local WORKS 05-12-2026 05-12-2026)
"""
import json
import os
import sys
import time
from datetime import datetime, timezone

import requests
from scrape_hub_client import HubClient, LocalHub, stop_flag, timed_get, timed_post

PROJECT = os.environ.get("SCRAPE_POOL_PROJECT", "")
API = os.environ.get("API", "https://kppp.karnataka.gov.in/supplier-registration-service/v1/api/portal-service")
SITE = "https://kppp.karnataka.gov.in"
DEADLINE = time.time() + float(os.environ.get("SCRAPE_MAX_HOURS", "1")) * 3600 - 120
UA = "s1d-labs scraper (https://github.com/s1d-labs)"
PAGE_SIZE = 100
PREFIX = {"GOODS": "", "WORKS": "works/", "SERVICES": "services/"}
FULLVIEW = {"GOODS": "goods-tender-full-view", "WORKS": "works-tender-full-view", "SERVICES": "service-tender-full-view"}
# statuses that can have a selected bid (winner)
BID_STATUSES = {"AWARDED", "EVALUATION_COMPLETED", "FINALIZED"}


def money(v):
    """KPPP amounts are plain numbers or strings like '247775.00'; the GePNIC records use strings like '65,06,000' (Indian grouping)."""
    if v in (None, ""):
        return ""
    try:
        x = float(v)
    except (TypeError, ValueError):
        return str(v)
    s = f"{x:.2f}".rstrip("0").rstrip(".")
    whole, _, frac = s.partition(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        parts = []
        while len(head) > 2:
            parts.insert(0, head[-2:]); head = head[:-2]
        if head:
            parts.insert(0, head)
        whole = ",".join(parts + [tail])
    return whole + ("." + frac if frac else "")


def ms_date(ms):
    """epoch milliseconds -> 'DD-MM-YYYY HH:MM:SS' in IST, like the other dates on the portal."""
    if not ms:
        return ""
    from datetime import timedelta
    return (datetime.fromtimestamp(ms / 1000, timezone.utc) + timedelta(hours=5, minutes=30)).strftime("%d-%m-%Y %H:%M:%S")


def build_record(row, full, bid):
    """One GePNIC-shaped record from a search row, the full view (dict or None) and the selected bid (dict or None). Pure."""
    full = full or {}
    nit = full.get("noticeInvitingTenderDTO") or {}
    sch = full.get("tenderSchedule") or {}
    awd = (full.get("tenderAwardDatesDTO") or {})
    ev = full.get("evalStagesCompletedInfoDTO") or {}
    bid = bid or {}
    cat = row.get("category") or sch.get("category") or ""
    status = row.get("status") or sch.get("status") or ""
    won = bool(bid) and bid.get("bidStatus") == "AWARDED"
    winner = bid.get("supplierName", "") if won else ""
    bid_value = bid.get("bidValue") or bid.get("bidItemValue")
    ecv = row.get("ecv") if row.get("ecv") is not None else sch.get("ecv")
    org = row.get("deptName") or sch.get("deptName") or ""
    loc = row.get("locationName") or sch.get("locationName") or ""
    chain = " || ".join(x for x in (org, loc) if x)
    fields = {
        "tender_id": str(row["nitId"]), "list_id": row.get("id"), "tender_ref_no": row.get("tenderNumber", ""),
        "tender_title": row.get("title", ""), "work_description": row.get("description") or sch.get("description") or "",
        "org_name": org, "org_id": row.get("deptId"), "location": loc, "location_id": row.get("locationId"), "org_chain": chain,
        "tender_category": cat.title(), "product_category": row.get("workCategoryName") or "",
        "tender_type": row.get("invitingStrategyText") or nit.get("invitingStrategyText") or "",
        "form_of_contract": nit.get("bidValueTypeText") or "", "contract_type": row.get("tenderType") or nit.get("tenderType") or "",
        "evaluation_type": nit.get("evaluationTypeText") or "", "file_number": row.get("fileName") or sch.get("fileNumber") or "",
        "stage": row.get("statusText") or sch.get("statusText") or status, "status_code": status,
        "tender_value": money(ecv), "tender_fee": money(nit.get("tenderFee")), "emd_amount": money(nit.get("emd")),
        "provisional_amount": money(sch.get("provisionalAmount")),
        "published_date": row.get("publishedDate") or nit.get("publishedDate") or "",
        "bid_submission_end_date": row.get("tenderClosureDate") or nit.get("tenderReceiptClose") or "",
        "bid_opening_date": nit.get("technicalBidOpen") or "", "clarification_end_date": nit.get("tenderQueryClose") or "",
        "pre_bid_meeting_date": nit.get("preBidMeetingDate") or "", "bid_validity_days": nit.get("bidValidityPeriod"),
        "award_date": ms_date(awd.get("awardedDates")),
        "winner_bidder_name": winner, "awarded_value": money(bid_value) if won else "",
        "selected_bid_status": bid.get("bidStatus", ""), "selected_bid_value": money(bid_value),
        "selected_bid_number": bid.get("bidNumber", ""), "selected_bid_negotiated_value": money(bid.get("negotiatedValue")),
        "selected_bid_supplier_id": bid.get("supplierId"), "selected_bid_msme": bid.get("msmeYn"),
        "winners": [winner] if winner else [],
        "published_by_post": nit.get("publishedByPost") or "", "contact_person": nit.get("contactPerson") or "",
        "tia_name": ev.get("commercialQualificationProcessApprover") or "",
        "view_link": f"{SITE}/portal/tender-detail/{row.get('nitId')}" if row.get("nitId") else "",
    }
    return str(row["nitId"]), {
        "list": {k: row.get(k) for k in ("id", "nitId", "tenderNumber", "title", "status", "deptName", "locationName", "publishedDate",
                                         "tenderClosureDate", "ecv", "workCategoryName", "tenderType", "invitingStrategy")},
        "details": {"fields": fields},
        "org_name": org,
        "sections": {"estimate_items": _items(full), "eligibility": [c.get("description") for c in (full.get("generalCriterionList") or [])]},
        "selected_bid": bid or None,
        "fetched_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source": "kppp.karnataka.gov.in",
    }


def _items(full):
    out = []
    for se in full.get("tenderSubEstimateList") or []:
        for it in se.get("itemList") or []:
            out.append({"code": it.get("itemCode"), "description": it.get("description"), "uom": it.get("uomName"),
                        "quantity": it.get("quantity"), "rate": it.get("finalRate"), "amount": it.get("netAmount")})
    return out


def parse_item_key(payload):
    return payload["category"], payload["from"], payload["to"]


def search(hub, s, cat, frm, to, page):
    body = {"category": cat, "status": "ALL", "publishedFromDate": frm, "publishedToDate": to}
    r = timed_post(hub, s, f"{API}/{PREFIX[cat]}search-eproc-tenders?page={page}&size={PAGE_SIZE}&order-by-tender-publish=true",
                   json=body, timeout=60)
    if r is None or r.status_code != 200:
        return None, None
    return r.json(), int(r.headers.get("x-total-count", "0"))


def get_json(hub, s, url, ok_400=False):
    r = timed_get(hub, s, url, timeout=45)
    if r is None:
        return None
    if r.status_code == 200:
        return r.json()
    if r.status_code == 400 and ok_400:       # "no bid selected for given nitId": normal
        return {}
    return None


def process_window(hub, s, cat, frm, to, stop, pace):
    """Yield (record_id, data) for every tender of the window. Raises RuntimeError when a page fails (item is retried later)."""
    page = 0
    while True:
        rows, total = search(hub, s, cat, frm, to, page)
        if rows is None:
            raise RuntimeError(f"search failed page {page}")
        for row in rows:
            if stop.is_set() or time.time() > DEADLINE:
                raise RuntimeError("out of time")
            full = get_json(hub, s, f"{API}/{row['nitId']}/{FULLVIEW[cat]}")
            if full is None:
                hub.failure("fullview", str(row["nitId"]), "full view did not load"); continue
            bid = None
            if row.get("status") in BID_STATUSES:
                bid = get_json(hub, s, f"{API}/bids/{row['nitId']}/tender-category/{cat}/get-selected-bid-for-lumpsum", ok_400=True)
                if bid is None:
                    hub.failure("selected_bid", str(row["nitId"]), "selected bid did not load"); continue
            yield build_record(row, full, bid)
            time.sleep(pace())
        page += 1
        if not rows or page * PAGE_SIZE >= total:
            return


def local(cat, frm, to):
    hub = LocalHub()
    s = requests.Session(); s.headers["User-Agent"] = UA
    n = 0
    for rid, data in process_window(hub, s, cat, frm, to, stop_flag(install=False), lambda: 0.3):
        print(json.dumps({"record_id": rid, "data": data}, ensure_ascii=False)); n += 1
        if n >= int(os.environ.get("LOCAL_MAX", "3")):
            break
    print(f"{n} records, counters {hub.counts}", file=sys.stderr)


def main():
    hub = HubClient(PROJECT, job_index=int(os.environ.get("SCRAPE_JOB_INDEX", "0")), total_jobs=int(os.environ.get("SCRAPE_TOTAL_JOBS", "1")))
    stop = stop_flag()
    s = requests.Session(); s.headers["User-Agent"] = UA
    pace = lambda: max(0.3, hub.settings.get("delay_ms", 0) / 1000)
    try:
        while time.time() < DEADLINE and not stop.is_set():
            if hub.settings.get("paused"):
                time.sleep(30); continue
            items = hub.claim(1, steal=True, retry_failed=True)
            if not items:
                break
            item = items[0]
            cat, frm, to = parse_item_key(item["payload"])
            n = 0
            try:
                for rid, data in process_window(hub, s, cat, frm, to, stop, pace):
                    hub.record(rid, data); n += 1
            except RuntimeError as e:
                hub.complete([item["key"]], "failed", error=str(e)[:100], fetched=n)
                continue
            hub.complete([item["key"]], "done", fetched=n)
        hub.close("failed", "stopped by signal") if stop.is_set() else hub.close()
    except BaseException as e:
        hub.close("failed", f"{type(e).__name__}: {e}"[:200])
        raise


if __name__ == "__main__":
    if sys.argv[1:2] == ["--local"]:
        a = " ".join(sys.argv[2:]).split()
        local(*(a if len(a) == 3 else ("WORKS", "05-12-2026", "05-12-2026")))
    else:
        main()
