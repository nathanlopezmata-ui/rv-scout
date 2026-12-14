"""Verify the exact data which would be published. Incomplete leads may remain in storage."""
import json, re
from datetime import datetime,timezone,timedelta
from pathlib import Path
from urllib.parse import urlsplit
import os
KINDS={"floorplan","exterior","interior"}
now=datetime.now(timezone.utc)
def recent(value):
    try:
        age=now-datetime.fromisoformat(value)
        return timedelta(0)<=age<timedelta(hours=48)
    except (ValueError,TypeError):return False
def https(value):
    try:
        u=urlsplit(value)
        return u.scheme=="https" and bool(u.hostname) and not u.username and not u.password
    except (ValueError,TypeError):return False
def check(d):
    ready=[]
    for x in d["leads"].values():
        if x.get("publish_ready") is not True:continue
        assert x.get("individual") is True,x["url"]
        assert x.get("layout",{}).get("status")=="match",x["url"]
        assert x.get("availability")!="unavailable" and x.get("indexed_status")!="unavailable",x["url"]
        assert x.get("price_evidence")=="seller_page" and recent(x.get("price_checked")),x["url"]
        assert isinstance(x.get("price"),(int,float)) and 5000<=x["price"]<=35000,x["url"]
        assert https(x.get("url")),x["url"]
        g=x["verified_gallery"]
        assert set(g)==KINDS,x["url"]
        assert len({v["url"] for v in g.values()})==3,x["url"]
        assert len({v["sha256"] for v in g.values()})==3,x["url"]
        for v in g.values():
            assert https(v["url"]) and https(v["source"]),x["url"]
            assert v["origin"] in ("seller","reference"),x["url"]
            assert v["classification"] and re.fullmatch(r"[0-9a-f]{64}",v["sha256"]),x["url"]
            assert recent(v["checked"]),x["url"]
        ready.append(x)
    assert all(0<=v<=900 for v in d["credits"].values()),"Credit cap exceeded"
    assert all(0<=v<=850 for v in d.get("firecrawl_credits",{}).values()),"Firecrawl cap exceeded"
    under=[x for x in ready if x["price"]<=35000]
    available=[x for x in under if x.get("availability")=="advertised_available" and recent(x.get("availability_checked"))]
    print(json.dumps({"complete":len(ready),"under_budget":len(under),"under_budget_advertised_available":len(available),"offers":[{"title":x["title"],"price":x["price"],"status":x.get("availability"),"url":x["url"]} for x in under]},indent=2))
    if os.getenv("REQUIRE_REAL_MATCH")=="1":
        assert under,"No actual under-budget listing with verified price, layout and all three photos. Do not deploy."
        assert available,"No complete under-budget listing with advertised availability. Do not deploy."
    if os.getenv("REQUIRE_BROAD_MATCH")=="1":
        from research_full import SEED_URLS
        gate=d.get("quality_gate",{})
        assert len(gate.get("models_attempted",[]))>=5,"Holdout did not cover at least five model families."
        assert len(gate.get("hosts_attempted",[]))>=3,"Holdout did not cover at least three independent listing hosts."
        report=json.loads(Path("reference-pilot-report.json").read_text())
        from evidence_pipeline import dealer_host,listing_key
        extracted=[r for r in report if r.get("retrieved")]
        assert len({r["model"] for r in extracted})>=5,"Insufficient retrieved models"
        assert len({dealer_host(r["url"]) for r in extracted})>=3,"Insufficient retrieved hosts"
        assert all("manually reviewed" not in v["classification"] for x in ready for v in x["verified_gallery"].values())
        successful={x["url"] for x in report if x.get("publish_ready") and x.get("availability")=="advertised_available"}
        assert any(x["url"] in successful and listing_key(x["url"]) not in {listing_key(u) for u in SEED_URLS} for x in available),"No newly verified non-seed listing; do not deploy."
    return ready
if __name__=="__main__":
    check(json.loads(Path("site/inventory.json").read_text()))
