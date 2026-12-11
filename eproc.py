"""Old Karnataka eProcurement portal (eproc.karnataka.gov.in, 2007 to May 2023): session handling and parsers.

The portal is a JSF / Seam (MyFaces) app: one search form, a data scroller, and action links that depend on the session's
conversation. Endpoint notes from Vonter/blr-tenders-bids (ODbL), re-written here. What we found on the live portal:

- The search form needs a status; department and category are optional, so one search covers ALL departments.
- 20 rows per page. The `Sl No` column counts across pages, so the last row of page "last" is the result count.
- Detail links (`viewEprocTenderDetails`) carry their own conversation id and keep working while the page is open.
- The award link (`initEprocTenderSelection`) works ONCE per rendered page: after it, post the page again (`rerender`).
- Only the selected supplier(s) are public, not the list of all bidders.
Pure parsers (`parse_results`, `parse_detail`, `parse_award`, `build_record`) are tested on saved pages in tests/pages.
"""
import html
import re
import time
import warnings
from datetime import datetime, timezone

from bs4 import BeautifulSoup

try:
    from bs4 import XMLParsedAsHTMLWarning
    warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)
except ImportError:  # pragma: no cover
    pass

ORIGIN = "https://eproc.karnataka.gov.in"
LIST_URL = ORIGIN + "/eprocurement/common/eproc_tenders_list.seam"
F = "eprocTenders:"
STATUSES = ["PUBLISHED", "CLOSED", "UNDER_EVALUATION", "EVALUATION_COMPLETED", "AWARDED", "EVALUATION_SUSPENDED",
            "NO_BIDS_RECIEVED", "RECALLED", "RETENDERED", "FINALIZED"]
# statuses whose "Bid Evaluation Results" page can name a selected supplier
AWARD_STATUSES = {"AWARDED", "EVALUATION_COMPLETED", "FINALIZED"}
COLUMNS = ["sl_no", "department_location", "tender_number", "title", "tender_type", "category", "sub_category", "value",
           "published_date", "closing_date", "actions"]


class PortalError(RuntimeError):
    pass


class SessionExpired(PortalError):
    """The portal sent us to error.seam: its answer to a lost conversation and to an award page it cannot build."""


def soup_of(text):
    with warnings.catch_warnings():  # the pages are XHTML: parsing them as HTML is intended
        warnings.simplefilter("ignore")
        return BeautifulSoup(text, "lxml")


def clean(s):
    return re.sub(r"\s+", " ", s or "").strip()


# ---------------------------------------------------------------- pure parsers

def serialise_form(soup):
    """(action URL, {field: value}) of the search form."""
    form = soup.find("form", id="eprocTenders")
    if form is None:
        raise PortalError("search form not found")
    data = {}
    for c in form.find_all(["input", "select", "textarea"]):
        name, typ = c.get("name"), c.get("type")
        if not name or (c.name == "input" and typ in ("submit", "button")):
            continue
        if c.name == "input" and typ in ("radio", "checkbox"):
            if c.has_attr("checked"):
                data[name] = c.get("value", "on")
        elif c.name == "select":
            o = c.find("option", selected=True) or c.find("option")
            data[name] = (o.get("value", "") if o else "")
        elif c.name == "textarea":
            data[name] = c.get_text()
        else:
            data[name] = c.get("value", "") or ""
    action = form.get("action") or "/eprocurement/common/eproc_tenders_list.seam"
    return (action if action.startswith("http") else ORIGIN + action), data


def departments(soup):
    sel = soup.find("select", attrs={"name": F + "departmentId"})
    return [(o.get("value"), clean(o.get_text())) for o in (sel.find_all("option") if sel else []) if o.get("value")]


def parse_results(soup):
    """Rows of the results table: [{'sl_no', ..., 'detail_href', 'award_href'}]. [] when there is no table."""
    table = soup.find(id=re.compile("browserTableEprocTenders"))
    out = []
    for tr in (table.find_all("tr") if table else []):
        tds = tr.find_all("td", recursive=False)
        if len(tds) != len(COLUMNS) or not clean(tds[0].get_text()).isdigit():
            continue
        row = dict(zip(COLUMNS, (clean(td.get_text(" ")) for td in tds)))
        hrefs = [html.unescape(a["href"]) for a in tr.find_all("a", href=True) if not a["href"].startswith("#")]
        row["detail_href"] = next((h for h in hrefs if "viewEprocTenderDetails" in h), None)
        row["award_href"] = next((h for h in hrefs if "initEprocTenderSelection" in h), None)
        row["addendum_href"] = next((h for h in hrefs if "eprocCorrigendum" in h), None)
        out.append(row)
    return out


def no_results(soup):
    return "No Tenders Found" in soup.get_text(" ", strip=True)


def parse_detail(soup):
    """Label -> value of the tender details page (first occurrence of a label wins). Eligibility and documents as lists."""
    pairs = {}
    for tr in soup.find_all("tr"):
        cells = [clean(c.get_text(" ")) for c in tr.find_all("td", recursive=False)]
        for i in range(0, len(cells) - 1, 2):
            label, value = cells[i].rstrip(" :"), cells[i + 1]
            if label and not label.isdigit() and 0 < len(label) < 70 and label not in pairs:
                pairs[label] = value
    for junk in ("Blue", "Blue English ಕನ್ನಡ Login", "English ಕನ್ನಡ"):
        pairs.pop(junk, None)
    return pairs


def parse_detail_lists(soup):
    """(eligibility conditions, required documents, work items) from the details page."""
    cond, docs, items = [], [], []
    for tr in soup.find_all("tr"):
        c = [clean(x.get_text(" ")) for x in tr.find_all("td", recursive=False)]
        if len(c) == 2 and c[0].isdigit() and len(c[1]) > 25:
            cond.append(c[1])
        elif len(c) == 4 and c[0].isdigit() and c[2] in ("TECHNICAL_BID", "FINANCIAL_BID", "PRE_QUALIFICATION"):
            docs.append({"name": c[1], "type": c[2], "optional": c[3]})
        elif len(c) >= 5 and c[0].isdigit() and re.fullmatch(r"[\d.,]+", c[3] or ""):
            items.append({"category": c[1], "name": c[2], "estimate": c[3], "created": c[4] if len(c) > 4 else ""})
    return cond, docs, items


_PAREN = re.compile(r"^(.*?)\s*\(\s*(.*?)\s*\)\s*$")


def _split_supplier(v):
    m = _PAREN.match(v)
    return (m.group(1).strip() or v, m.group(2).strip()) if m else (v, "")


def number(v):
    s = re.sub(r"[^\d.]", "", v or "")
    try:
        x = float(s) if s and s != "." else None
        return int(x) if x is not None and x.is_integer() else x
    except ValueError:
        return None


def parse_award(soup):
    """Selected suppliers of the Bid Evaluation Results page: [{'supplier', 'company', 'amount'}]. Three layouts."""
    groups, cur = [], {}
    for tr in soup.find_all("tr"):
        tds = [clean(c.get_text(" ")) for c in tr.find_all("td", recursive=False)]
        for i in range(0, len(tds) - 1, 2):
            lab, val = tds[i].lower(), tds[i + 1]
            if "selected supplier" in lab:
                if cur.get("supplier"):
                    groups.append(cur)
                name, company = _split_supplier(val)
                cur = {"supplier": name, "company": company, "amount": None}
            elif "company name" in lab and val and cur:
                cur["company"] = val
            elif "bid amount" in lab and "figure" in lab and cur:
                cur["amount"] = number(val)
    if cur.get("supplier"):
        groups.append(cur)
    if not groups:  # group / item tender: "Sl No | Selected Supplier | Selected Bid Items"
        for tr in soup.find_all("tr"):
            tds = tr.find_all("td", recursive=False)
            if len(tds) == 3 and clean(tds[0].get_text()).isdigit() and clean(tds[1].get_text()):
                name, company = _split_supplier(clean(tds[1].get_text(" ")))
                groups.append({"supplier": name, "company": company, "amount": None})
    seen, out = set(), []
    for g in groups:
        k = (g["supplier"], g["company"], g["amount"])
        if k not in seen:
            seen.add(k)
            out.append(g)
    return out


def money(v):
    """Plain number -> the Indian-grouping strings the other records use ('65,06,000'); '' when empty."""
    x = number(str(v)) if v not in (None, "") else None
    if x is None:
        return ""
    s = f"{x:.2f}".rstrip("0").rstrip(".")
    whole, _, frac = s.partition(".")
    if len(whole) > 3:
        head, tail, parts = whole[:-3], whole[-3:], []
        while len(head) > 2:
            parts.insert(0, head[-2:]); head = head[:-2]
        whole = ",".join(([head] if head else []) + parts + [tail])
    return whole + ("." + frac if frac else "")


def date_dmy(v):
    """'30/03/2019 16:47:16' -> '30-03-2019 16:47:16' (the KPPP records' form)."""
    return clean(v).replace("/", "-")


def build_record(row, status, detail, lists, awards):
    """One record from a list row, the search status, the parsed detail (dict or None), lists and awards. Pure."""
    d = detail or {}
    cond, docs, items = lists or ([], [], [])
    awards = awards or []
    won = [a for a in awards if a.get("supplier")]
    first = won[0] if won else {}
    total = sum(a["amount"] for a in won if a.get("amount") is not None) if won else None
    num = row["tender_number"]
    fields = {
        "tender_id": num, "tender_ref_no": num, "tender_title": row.get("title", ""),
        "work_description": d.get("Description", ""),
        "org_name": d.get("Department", ""), "location": row.get("department_location", ""),
        "org_chain": " || ".join(x for x in (d.get("Department", ""), row.get("department_location", "")) if x),
        "tender_category": (row.get("category") or d.get("Tender Category", "")).title(),
        "product_category": row.get("sub_category", ""), "tender_type": row.get("tender_type") or d.get("Tender Type", ""),
        "form_of_contract": d.get("Type of Quotation", ""), "evaluation_type": d.get("Tender Evaluation Type", ""),
        "procurement_entity_type": d.get("Type of Procurement Entity", ""), "denomination_type": d.get("Denomination Type", ""),
        "highest_bidder_selection": d.get("Highest Bidder Selection", ""), "no_of_calls": d.get("No Of Calls", ""),
        "stage": status.replace("_", " ").title(), "status_code": status,
        "tender_value": money(row.get("value")) or money(d.get("Estimated Contract Value")),
        "emd_amount": money(d.get("Amount of Earnest Money Deposit (INR)")), "tender_fee": money(d.get("Tender Processing Fee")),
        "published_date": date_dmy(row.get("published_date") or d.get("NIT Published Date", "")),
        "bid_submission_end_date": date_dmy(row.get("closing_date") or d.get("Last Date & Time for receipt of tenders", "")),
        "bid_opening_date": date_dmy(d.get("Date & Time for Opening of Financial Bid", "")),
        "clarification_end_date": date_dmy(d.get("Last Date & Time for Tender Queries/Clarifications", "")),
        "bid_validity_days": number(d.get("Bid Validity Period")),
        "contact_person": d.get("Contact Person Name", ""), "published_by": d.get("Tender Published User Name", ""),
        "published_by_login": d.get("Tender Published User Login", ""),
        "winner_bidder_name": first.get("supplier", ""), "winner_company": first.get("company", ""),
        "awarded_value": money(total) if total else "", "winners": [a["supplier"] for a in won],
        "bidder_count": len(won),
    }
    return num, {
        "list": {k: row.get(k) for k in COLUMNS[1:-1]},
        "details": {"fields": fields},
        "org_name": fields["org_name"],
        "sections": {"work_items": items, "eligibility": cond, "required_documents": docs},
        "selected_bids": awards,
        "fetched_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source": "eproc.karnataka.gov.in",
    }


# ---------------------------------------------------------------- live session

class Session:
    """One portal conversation. `http(method, url, **kw)` is the caller's metered request function (returns a response or None)."""

    def __init__(self, http, pace=lambda: 0.3):
        self.http, self.pace = http, pace
        self.action, self.fields, self.last = LIST_URL, {}, None
        self.expected, self.params = {}, None

    def _go(self, method, url, **kw):
        time.sleep(self.pace())
        r = self.http(method, url, **kw)
        if r is None or r.status_code >= 400:
            raise PortalError(f"{method} {url[-60:]} -> {None if r is None else r.status_code}")
        if r.url.split("?")[0].endswith("/error.seam"):
            raise SessionExpired("session expired (error.seam)")
        return r

    def open(self):
        soup = soup_of(self._go("GET", LIST_URL).text)
        self.action, self.fields = serialise_form(soup)
        return soup

    def post(self, extra, expect=None):
        data = {**self.fields, "eprocTenders_SUBMIT": "1", F + "_link_hidden_": "", **extra}
        r = self._go("POST", self.action, files={k: (None, str(v)) for k, v in data.items()},
                     headers={"Referer": self.action, "Origin": ORIGIN})
        soup = soup_of(r.text)
        self.action, self.fields = serialise_form(soup)
        bad = [k for k, v in (expect or {}).items() if self.fields.get(k, "") != v]
        if bad:  # a silent session reset shows a fresh default form: not an empty result
            raise PortalError("portal reset the search fields: " + ", ".join(bad))
        return soup

    def search(self, status, frm, to, dept="", category="-1"):
        extra = {F + "status": status, F + "tenderCreateDateFrom": frm, F + "tenderCreateDateTo": to,
                 F + "selectTender": "SEARCHTENDERS", F + "butSearch": "Search", F + "departmentId": dept,
                 F + "tenderCategory": category}
        self.expected = {k: extra[k] for k in (F + "status", F + "tenderCreateDateFrom", F + "tenderCreateDateTo")}
        self.params = (status, frm, to, dept, category)
        return self.post(extra, self.expected)

    def recover(self, page=1):
        """Open a new conversation and show `page` of the same search again (after error.seam)."""
        self.open()
        soup = self.search(*self.params)
        return soup if page == 1 else self.goto(page)

    def goto(self, page):
        """Show result page number `page` (1-based), or the word 'last'."""
        t = "last" if page == "last" else f"idx{page}"
        return self.post({F + "_link_hidden_": F + "dataScroller" + "Id" + t, F + "dataScrollerId": t, F + "butSearch": ""},
                         self.expected)

    def get(self, href):
        return soup_of(self._go("GET", href if href.startswith("http") else ORIGIN + href, headers={"Referer": self.action}).text)

    def award(self, href, tender_number):
        soup = self.get(href)
        text = clean(soup.get_text(" "))
        if "Bid Evaluation Results" not in text or clean(tender_number).casefold() not in text.casefold():
            raise PortalError("award page is not for this tender")
        return parse_award(soup)
