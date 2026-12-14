"""Staging diagnostic only. Never promote a listing or write inventory."""
import json, os
from collections import Counter
from pathlib import Path
from playwright.sync_api import sync_playwright
import direct_pages
import evidence_pipeline as ep
import pilot_gallery as pg
import research_full as q


def probe(x,page):
    data,error=direct_pages.fetch(x["url"])
    if error:return error
    html=data["rawHtml"]
    parsed=ep.parse_offer(x,data["markdown"],html,data["metadata"]["title"])
    if not parsed or parsed["stock"]!=x["stock_number"] or parsed["availability"]!="advertised_available":
        return "stock/status changed"
    candidates,_,_=pg.collect(x,parsed["core"],html,parsed["stock"])
    candidates=pg.bound_photos(x,candidates,html,parsed["stock"])
    details={};cache={}
    for c in candidates[:6]:
        blob=pg.diagnose_download(c["url"],details,cache)
        if not blob:continue
        # Separately verify the exact production dashboard load predicate.
        if page.evaluate("url=>checkBrowserImage(url)",c["url"]):
            print("Source image loaded",ep.dealer_host(x["url"]),ep.identity_key(x),blob[1][:12])
            return "loaded"
    print("Candidate images",len(candidates),"results",dict(Counter(d["reason"] for d in details.values())))
    return "no verified download"


def main():
    leads=list(json.loads(q.PATH.read_text())["leads"].values())
    denied=ep.excluded_hosts(leads)
    sample={}
    for x in sorted(leads,key=lambda x:x.get("model") not in ep.TRACKED):
        host=ep.dealer_host(x["url"])
        if host in denied or x.get("url") in q.SEED_URLS or not ep.eligible(x):continue
        if x.get("full_page_method")!="direct" or not q.fresh(x.get("full_page_checked"),24):continue
        if x.get("availability")!="advertised_available" or not x.get("stock_number"):continue
        if x.get("layout",{}).get("status")=="mismatch":continue
        sample.setdefault(host,x)
    with sync_playwright() as p:
        browser=p.chromium.launch(headless=True,executable_path=os.getenv("CHROMIUM_PATH"))
        page=browser.new_page()
        page.route("**/*",lambda r:r.continue_() if r.request.resource_type=="image" and q.safe(r.request.url) and q.allowed(r.request.url) else r.abort())
        code=Path("site/index.html").read_text().split("function checkBrowserImage(url)",1)[1].split('\nfetch("inventory.json"',1)[0]
        page.add_script_tag(content="function checkBrowserImage(url)"+code)
        results=Counter(probe(x,page) for x in list(sample.values())[:4])
        print("Independent image transport diagnostic only",dict(results),flush=True)
        browser.close()
        if not results["loaded"]:raise SystemExit("No real source image loaded")
if __name__=="__main__":main()
