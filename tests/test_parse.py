"""Parsing tests on saved API answers (no network)."""
import json
from pathlib import Path

import crawl

P = Path(__file__).parent / "pages"
load = lambda n: json.loads((P / n).read_text())


def test_awarded_work_record():
    rid, rec = crawl.build_record(load("row_awarded.json"), load("full_awarded.json"), load("bid_awarded.json"))
    f = rec["details"]["fields"]
    assert rid == str(load("row_awarded.json")["nitId"])
    assert f["winner_bidder_name"] == "K E ISAQ" and f["awarded_value"] == "2,47,775"
    assert f["tender_value"] == "2,69,890" and f["stage"] == "Awarded" and f["org_name"]
    assert f["award_date"]


def test_unawarded_has_no_winner():
    rid, rec = crawl.build_record(load("row_published.json"), None, None)
    f = rec["details"]["fields"]
    assert f["winner_bidder_name"] == "" and f["awarded_value"] == ""


def test_money_indian_grouping():
    assert crawl.money("6506000") == "65,06,000" and crawl.money(None) == "" and crawl.money("247775.00") == "2,47,775"
