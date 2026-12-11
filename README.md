# kppp

Karnataka Public Procurement Portal (https://kppp.karnataka.gov.in): tenders and selected bids (winner and bid value).
The portal is an Angular app over a public JSON API (`/supplier-registration-service/v1/api/portal-service`); no login, no captcha.

- Projects: `kppp-works`, `kppp-goods`, `kppp-services`. One queue item = one publish day (from 2023-05-20).
- Task `crawl`: lists the day (`POST .../search-eproc-tenders`, status ALL, 100 per page), fetches `<nitId>/<cat>-tender-full-view`,
  and for Awarded / Evaluation Completed tenders `bids/<nitId>/tender-category/<CAT>/get-selected-bid-for-lumpsum` (winner, value).
- Record id = nitId. Fields follow the GePNIC records (`details.fields`: tender_id, tender_title, org_name, tender_value,
  published_date, stage, winner_bidder_name, awarded_value, award_date ...).
- Not available: the list of all bidders (only the selected bid is public), bid counts.
- Test: `.venv/bin/python -m pytest tests`; `python crawl.py --local WORKS 05-12-2026 05-12-2026`; `scrape-check --items 2`.

## kppp-eproc: the old eProcurement portal (2007 to 2023)

Endpoint notes from Vonter/blr-tenders-bids (https://github.com/Vonter/blr-tenders-bids, ODbL); the code here is our own.
That dataset covers 18 Bengaluru bodies; this project takes ALL departments (352 in the department list).

- Portal: `https://eproc.karnataka.gov.in/eprocurement/common/eproc_tenders_list.seam` (JSF / Seam form, no login, no captcha).
  It answers from the team box and needs no Indian proxy (not tested from GitHub runners; `proxy` is None in family.py).
- Search: status (required) plus a publish-date window; department and category are optional. We search all departments.
  20 rows per page; `idxN` jumps to any page, so one queue item = one (status, year) slice and 10 pages (200 tenders).
- Per tender: the details page, and for AWARDED / EVALUATION_COMPLETED / FINALIZED the Bid Evaluation Results page
  (selected supplier and amount). The award link works once per rendered page, so the page is posted again before each award.
  Old tenders (about 2008) give a portal error on the award page: the record is kept with `award_page: "error"`.
- Only the selected supplier is public: no list of all bidders, no bid counts (`bidder_count` = number of selected suppliers).
- Record id = tender number. Fields as in the KPPP records (`details.fields`), plus `selected_bids`, `sections`.
- Size (year windows, counted 2026-12-11, `eproc_counts.json`): about 1.16 million tenders, 2007 to 2023; 5,866 queue items.
  Statuses: Evaluation Completed 709k, Retendered 232k, No Bids 102k, Recalled 49k, Suspended 32k, Awarded 26k, Under Evaluation 11k.
  Requests: about 1.2 million details + 2 per award page (up to 735k) = about 2.6 million. At 0.4 s per request and 2 threads
  per worker, plan for many worker-hours.
- Overlap: the portal runs to about May 2023, KPPP starts 2023-05-20.
- Try: `python crawl_eproc.py --local AWARDED 01-03-2019 31-03-2019 1 1`; `scrape-check --project kppp-eproc --items 2`.
