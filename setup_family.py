"""Put this family's projects in the pool and register its health checks. Run by the Setup workflow (GitHub Actions: the hub
trusts this repo, s1d-labs/<family>, through its OIDC token). Safe to run again: queue items that exist are kept."""
from scrape_hub_client import register_project, seed_queue, set_pool, set_probes

from family import FAMILY, PROBES, PROJECTS

# TEMPORARY (2026-12-15): the hub's health checks through its Indian proxies time out for most .gov.in sites (all GePNIC
# portals too) since 2026-12-11, while both sites answer through the same proxies. Work is not held on them until that is fixed.
HOLD_OFF = True

print("health checks:", set_probes(FAMILY, PROBES))
for p in PROJECTS:
    register_project(p["name"], title=p["title"], unit_label=p["unit_label"], record_label=p["record_label"],
                     expected_units=len(p["items"]), expected_records=sum(i["payload"].get("expected", 0) for i in p["items"]))
    set_pool(p["name"], FAMILY, p["task"], target=p["target"], env=p["env"],
             probe="" if HOLD_OFF else p["probe"],
             proxy=p.get("proxy", "IN"), geo=p.get("geo"), threads=2, delay_ms=300 if p["task"] == "crawl" else 400)
    print(p["name"], "queue:", seed_queue(p["name"], p["items"]))
