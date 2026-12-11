"""Parsing tests on saved eproc.karnataka.gov.in pages (no network)."""
from pathlib import Path

import eproc

P = Path(__file__).parent / "pages"
soup = lambda n: eproc.soup_of((P / n).read_text())


def test_results_rows():
    rows = eproc.parse_results(soup("eproc_list.html"))
    assert len(rows) == 20 and rows[0]["sl_no"] == "1"
    r = rows[0]
    assert r["tender_number"] == "KPWD/2018-19/BD/WORK_INDENT100953" and r["category"] == "WORKS"
    assert r["department_location"] == "KPWD_CHITRADURGA_DIV" and r["published_date"] == "30/03/2019 16:47:16"
    assert "viewEprocTenderDetails" in r["detail_href"] and "initEprocTenderSelection" in r["award_href"]
    assert "&amp;" not in r["detail_href"]


def test_departments_and_form():
    s = soup("eproc_list.html")
    assert len(eproc.departments(s)) > 300
    action, fields = eproc.serialise_form(s)
    assert action.startswith("https://eproc.karnataka.gov.in/") and "eprocTenders:status" in fields


def test_detail():
    s = soup("eproc_detail.html")
    d = eproc.parse_detail(s)
    assert d["Department"] == "Karnataka Public Works Department" and d["Type of Quotation"] == "ITEM_WISE"
    assert d["Estimated Contract Value"] == "1981597.17" and d["Tender Published User Login"] == "pwd_ee19_chi"
    cond, docs, items = eproc.parse_detail_lists(s)
    assert len(cond) == 25 and len(docs) == 7 and docs[0]["type"] == "TECHNICAL_BID"
    assert items and items[0]["estimate"] == "1981597.17"


def test_award():
    a = eproc.parse_award(soup("eproc_award.html"))
    assert a == [{"supplier": "H M RAFIQ AHMED", "company": "", "amount": 1929297.77}]


def test_award_page_of_stale_conversation_is_empty():
    assert eproc.parse_award(soup("eproc_award_empty.html")) == []


def test_award_group_layout():
    s = eproc.soup_of("<table><tr><td>1</td><td>ACME BUILDERS ( ACME PVT LTD )</td><td><table><tr><td>x</td></tr></table></td></tr></table>")
    assert eproc.parse_award(s) == [{"supplier": "ACME BUILDERS", "company": "ACME PVT LTD", "amount": None}]


def test_record_shape():
    row = eproc.parse_results(soup("eproc_list.html"))[0]
    s = soup("eproc_detail.html")
    awards = eproc.parse_award(soup("eproc_award.html"))
    rid, rec = eproc.build_record(row, "AWARDED", eproc.parse_detail(s), eproc.parse_detail_lists(s), awards)
    f = rec["details"]["fields"]
    assert rid == "KPWD/2018-19/BD/WORK_INDENT100953" == f["tender_id"]
    assert f["org_name"] == "Karnataka Public Works Department" and f["stage"] == "Awarded" and f["tender_category"] == "Works"
    assert f["tender_value"] == "19,81,597.17" and f["emd_amount"] == "49,600" and f["tender_fee"] == "500"
    assert f["winner_bidder_name"] == "H M RAFIQ AHMED" and f["awarded_value"] == "19,29,297.77" and f["bidder_count"] == 1
    assert f["published_date"] == "30-03-2019 16:47:16" and f["bid_validity_days"] == 90
    assert rec["selected_bids"] == awards and rec["source"] == "eproc.karnataka.gov.in"


def test_record_without_award():
    row = eproc.parse_results(soup("eproc_list.html"))[0]
    rid, rec = eproc.build_record(row, "PUBLISHED", None, None, None)
    f = rec["details"]["fields"]
    assert f["winner_bidder_name"] == "" and f["awarded_value"] == "" and f["stage"] == "Published" and f["bidder_count"] == 0


def test_money_and_number():
    assert eproc.money("6506000") == "65,06,000" and eproc.money("----") == "" and eproc.money("1929297.77") == "19,29,297.77"
    assert eproc.number("1,50,000") == 150000 and eproc.number("") is None
