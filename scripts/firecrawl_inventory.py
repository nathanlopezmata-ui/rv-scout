"""Firecrawl seller verification with independent, visually checked exact-year photo fallback."""
import json, os, re, time
from pathlib import Path
import research_full as q
import benchmark_firecrawl as pilot
import pilot_gallery as pg
import evidence_pipeline as ep
import direct_pages
import urllib.request
from collections import Counter
from urllib.parse import urlsplit

# These three public images were visually inspected against the exact stock 03103
# marketplace page. They are labeled references, not condition guarantees.
REFERENCE={
 "2020|Wildwood Heritage Glen 356QB":{
   "floorplan":"https://images.rvenvy.com/0f8bcb4f9637e8067708be2990aade1778c2c11a2df2060e74147315aa697a03/1920.webp",
   "exterior":"https://images.rvenvy.com/0bc86eb87de8247907f25367f293facafe145c12b599e2c620971a6149422b80/1024.webp",
   "interior":"https://images.rvenvy.com/0da991c836608e3ac488a573b019008e49b15cf649b23acdb0ca0ad711a00b40/1024.webp",
   "source":"https://rvenvy.com/inventory/used-2020-forest-river-rv-wildwood-heritage-glen-356qb-03103"
 }
}
MODELS=ep.TRACKED

def discover_references(x,entry,d):
    """A bounded exact-model search; search results are leads, not verified photos."""
    key=os.getenv("TAVILY_API_KEY","")
    month=q.MONTH
    credits=d.setdefault("credits",{})
    if not key or credits.get(month,0)>=900:return
    if q.fresh(entry.get("reference_search_checked"),24):return
    entry["reference_search_checked"]=q.STAMP
    credits[month]=credits.get(month,0)+1
    q.PATH.write_text(json.dumps(d,indent=2))
    query=ep.identity_key(x).replace("|"," ")+" RV floor plan exterior interior manufacturer brochure photos"
    request=urllib.request.Request("https://api.tavily.com/search",data=json.dumps({"query":query,"search_depth":"basic","auto_parameters":False,"max_results":8}).encode(),headers={"Authorization":"Bearer "+key,"Content-Type":"application/json"})
    try:
        with urllib.request.urlopen(request,timeout=45) as response:payload=json.load(response)
        sources=entry.setdefault("source_pages",[])
        for item in payload.get("results",[]):
            u=item.get("url","")
            if urlsplit(u).scheme=="https" and urlsplit(u).hostname and q.identity(x,item.get("title","")) and u not in sources and u!=x["url"]:
                sources.append(u)
        entry["source_pages"]=sources[-12:]
    except Exception as exc:
        print("Reference search error:",type(exc).__name__,flush=True)

def outcome_counts(report):
    """A verified exclusion is a resolved decision, never a publication success."""
    excluded={"over_budget","unavailable","layout_mismatch"}
    counts=Counter(row.get("error") for row in report)
    return {
        "sources_requested":len(report),
        "sources_excluded":sum(counts[reason] for reason in excluded),
        "sources_unresolved":sum(n for reason,n in counts.items() if reason and reason not in excluded),
        "over_budget":counts["over_budget"],
    }

def main():
    key=os.getenv("FIRECRAWL_API_KEY","")
    holdout=os.getenv("HOLDOUT_TEST")=="1"
    direct=holdout and os.getenv("DIRECT_PAGES")=="1"
    if holdout and os.getenv("NO_CURATED_REFERENCES")!="1":raise SystemExit("Holdout must be independent")
    if not direct and not key:raise SystemExit("Firecrawl secret missing")
    d=json.loads(q.PATH.read_text())
    # Keep independently reviewed photographs as optional reference data, not a test shortcut.
    q.REVIEWED={} if os.getenv("NO_CURATED_REFERENCES")=="1" else {k:{kind:(v[kind],v["source"]) for kind in q.KINDS} for k,v in REFERENCE.items()}
    catalog=d.setdefault("reference_catalog",{})
    if holdout:
        for entry in catalog.values():
            entry.pop("verified_reference",None)
            entry.pop("specifications",None)
    for m,t,u in q.SEEDS:
        d["leads"].setdefault(u,{"model":m,"title":t,"url":u,"snippet":"","history":[],"first_seen":q.STAMP,"last_seen":q.STAMP})
    for x in d["leads"].values():
        x["publish_ready"]=bool(x.get("publish_ready") and x.get("price_evidence")=="seller_page" and q.fresh(x.get("price_checked")) and x.get("layout",{}).get("status")=="match" and x.get("availability")!="unavailable" and x.get("indexed_status")!="unavailable" and 5000<=(x.get("price") or 0)<=35000 and set(x.get("verified_gallery",{}))==set(q.KINDS) and all(q.fresh(v.get("checked")) for v in x["verified_gallery"].values()))
    targets=ep.choose_targets(list(d["leads"].values()),12)
    if os.getenv("HOLDOUT_TEST")=="1":
        # Exercise URLs outside the original hand-selected test inventory.
        for x in d["leads"].values():
            if x.get("last_evidence_error") in ("page_status_301","page_status_308") and not x.get("canonical_checked"):
                x["canonical_checked"]=q.STAMP
                x.pop("full_page_checked",None)
        pool=ep.holdout_pool(d["leads"].values())
        blocked=ep.excluded_hosts(d["leads"].values())
        # A new marketplace parser can now resolve split titles and condition headings.
        for candidate in pool:
            if ep.dealer_host(candidate["url"])=="rvusa.com" and candidate.get("last_verification_result")=="price_unresolved" and not candidate.get("price_type_checked"):
                candidate["price_type_checked"]=q.STAMP
                candidate.pop("full_page_checked",None)
            if ep.dealer_host(candidate["url"])=="rvusa.com" and candidate.get("last_evidence_error")=="identity_or_stock_unresolved" and not candidate.get("split_condition_checked"):
                candidate["split_condition_checked"]=q.STAMP
                candidate.pop("full_page_checked",None)
        targets=ep.choose_targets([x for x in pool if ep.dealer_host(x["url"]) not in blocked],30 if direct else 12)
        for x in d["leads"].values():x["publish_ready"]=False
        if not direct:
            from quota import check
            used,limit=check("firecrawl",len(targets)+2)
            d.setdefault("firecrawl_credits",{})[q.MONTH]=max(used,d.get("firecrawl_credits",{}).get(q.MONTH,0))
    report=[]
    reference_requests=0
    reference_searches=0
    month=q.MONTH
    slot=q.NOW.strftime("%Y-%m-%d")+str(q.NOW.hour//12)
    ledger=d.setdefault("firecrawl_credits",{})
    ledger.setdefault(month,0)
    if d.get("firecrawl_slot")==slot and not holdout:
        print("Firecrawl already ran in this search slot; retain fresh inventory.")
        q.PATH.write_text(json.dumps(d,indent=2));return
    if not direct:d["firecrawl_slot"]=slot
    try:
        for x in targets:
            row={"title":x["title"],"url":x["url"],"model":x["model"],"host":ep.dealer_host(x["url"])};report.append(row)
            if holdout and row["host"] in blocked:
                report.pop()
                continue
            if holdout and not direct and (not q.safe(x["url"]) or not q.allowed(x["url"])):
                row["error"]="access_unavailable"
                blocked.add(row["host"])
                continue
            if not direct and ledger[month]>=850:
                row["error"]="monthly_scan_cap";break
            if not direct:ledger[month]+=1
            q.PATH.write_text(json.dumps(d,indent=2))
            x["publish_ready"]=False
            x["full_page_checked"]=q.STAMP
            x.pop("last_evidence_error",None)
            try:
                data,error=direct_pages.fetch(x["url"]) if direct else pilot.scrape(x["url"],key)
                if error:
                    if holdout and error in ("page_status_401","page_status_403","page_status_429","access_unavailable"):blocked.add(row["host"])
                    row["error"]=error
                    x["last_evidence_error"]=error
                    if error in ("api_http_401","api_http_402","api_http_403","api_http_429"):break
                    continue
                row["retrieved"]=True
                raw=data.get("markdown") or "";html=data.get("rawHtml") or ""
                parsed=ep.parse_offer(x,raw,html,(data.get("metadata") or {}).get("title",""))
                if not parsed:
                    row["error"]="identity_or_stock_unresolved";x["last_evidence_error"]=row["error"];continue
                if pilot.sold_badge(parsed.get("offer",""),""):
                    parsed["availability"]="unavailable"
                candidates,_,structured=pg.collect(x,parsed["core"],html,parsed["stock"])
                statuses={str(o["availability"]).lower() for o in structured}
                if statuses & {"soldout","outofstock","discontinued","preorder","presale"}:
                    parsed["availability"]="unavailable"

                row.update(price=parsed["price"],price_quote=parsed["price_quote"],layout=parsed["layout"],availability=parsed["availability"])
                x["seller_locations"]=ep.seller_locations(parsed["offer"])
                q.apply_evidence(x,parsed,"direct" if direct else "firecrawl_full_page")
                x["individual"]=True;x["last_seen"]=q.STAMP
                x["indexed_status"]=parsed["availability"]
                if parsed["availability"]=="unavailable":
                    row["error"]="unavailable";x["last_evidence_error"]=row["error"];continue
                if not parsed["price"]:
                    if holdout:
                        row["pricing_context"]=[re.sub(r"[^a-zA-Z0-9 $.,:|#-]"," ",m.group())[:105] for m in re.finditer(r"(?im)^[#* |]*(?:sale price|price|asking price|list price|msrp|\$[0-9,]+)\b[^\n]{0,35}",parsed["core"][:10000])][:6]
                    row["error"]="price_conflict" if x.get("price_evidence")=="conflict" else "price_unresolved"
                    continue
                if not 5000<=parsed["price"]<=35000:
                    row["error"]="over_budget";continue
                ik=ep.identity_key(x)
                entry=catalog.setdefault(ik,{})
                entry["managed_sources"]=True
                x.pop("layout_reference",None)
                spec_images={}
                if parsed["layout"]["status"]=="unknown" and parsed["layout"].get("laundry") and reference_requests<2:
                    for src in ep.reference_sources(x,catalog,d["leads"].values())[:2]:
                        if reference_requests>=2 or q.fresh(entry.setdefault("reference_attempts",{}).get(src),48):continue
                        reference_requests+=1
                        entry["reference_attempts"][src]=q.STAMP
                        ref,err=direct_pages.fetch(src)
                        if err:continue
                        facts=ep.reference_specs(x,ref["metadata"]["title"],ref["markdown"])
                        if facts:
                            entry.setdefault("specifications",{})[src]={**facts,"checked":q.STAMP}
                            spec_images[src]=pg.reference_photos(x,src,ref)
                if parsed["layout"]["status"]=="unknown" and parsed["layout"].get("laundry"):
                    for src,facts in entry.get("specifications",{}).items():
                        if src==x["url"] or not q.fresh(facts["checked"],48):continue
                        merged=ep.combine_layout(parsed["layout"],facts)
                        if merged["status"]=="match":
                            x["layout"]=parsed["layout"]=row["layout"]=merged
                            x["layout_reference"]=src
                            break
                if parsed["layout"]["status"]!="match":
                    row["error"]="layout_"+parsed["layout"]["status"];continue
                # Prefer exact unit gallery. Fallback photos require exact year/model evidence.
                details={};cache={}
                q.image_bytes=lambda u:pg.diagnose_download(u,details,cache)

                # Reject generic floorplans and related inventory images unless identity is bound.
                candidates=pg.bound_photos(x,candidates,html,parsed["stock"])
                candidates.extend(spec_images.get(x.get("layout_reference"),[]))
                g=q.gallery(x,candidates,catalog)
                if set(g)!=set(q.KINDS) and reference_requests<2:
                    if reference_searches<2 and not q.fresh(entry.get("reference_search_checked"),24):
                        discover_references(x,entry,d);reference_searches+=1
                    sources=ep.reference_sources(x,catalog,d["leads"].values())
                    attempted=entry.setdefault("reference_attempts",{})
                    for src in sources:
                        if reference_requests>=2 or (not direct and ledger[month]>=850):break
                        if q.fresh(attempted.get(src),48):continue
                        reference_requests+=1;ledger[month]+=int(not direct);attempted[src]=q.STAMP
                        q.PATH.write_text(json.dumps(d,indent=2))
                        refdata,referror=direct_pages.fetch(src) if direct else pilot.scrape(src,key)
                        if referror:continue
                        candidates.extend(pg.reference_photos(x,src,refdata))
                        g=q.gallery(x,candidates,catalog)
                        if set(g)==set(q.KINDS):break
                # Retain individually verified categories even if the gallery is incomplete.
                reusable=entry.setdefault("verified_reference",{})
                for kind,item in g.items():
                    reusable[kind]={**item,"origin":"reference"}
                row.update(candidate_count=len(candidates),gallery_categories=list(g),downloads=[{"url":u,**v} for u,v in details.items()],reference_requests_this_run=reference_requests)
                x["missing_photo_categories"]=[kind for kind in q.KINDS if kind not in g]
                if set(g)==set(q.KINDS) and x.get("price_evidence")=="seller_page":
                    x["verified_gallery"]=g;x["publish_ready"]=True
                else:row["error"]="photos_incomplete" if set(g)!=set(q.KINDS) else "price_conflict"
            except Exception as exc:
                row["error"]="processing_"+type(exc).__name__
            finally:
                row["publish_ready"]=bool(x.get("publish_ready"))
                x["last_verification_result"]=row.get("error","complete")
                print(json.dumps({k:v for k,v in row.items() if k!="downloads"}),flush=True)
                if row.get("downloads"):
                    print("Photo checks:",json.dumps(dict(Counter(v["reason"] for v in row["downloads"]))),flush=True)
                q.PATH.write_text(json.dumps(d,indent=2))
                if not direct:time.sleep(6.2)
    finally:
        ready=[x for x in d["leads"].values() if x.get("publish_ready")]
        failures=dict(Counter(x.get("error","complete") for x in report))
        d["quality_gate"]={"checked":q.STAMP,"sources_extracted":sum(bool(x.get("retrieved")) for x in report),"complete":len(ready),"complete_under_budget":len(ready),"confirmed_complete":sum(x.get("availability")=="advertised_available" for x in ready),"missing_images":sum(x.get("error")=="photos_incomplete" for x in report),"missing_current_price":sum(x.get("error") in ("price_unresolved","price_conflict") for x in report),"models_attempted":sorted({x["model"] for x in report}),"hosts_attempted":sorted({x["host"] for x in report if x["host"]}),"failure_categories":failures,"reference_requests":reference_requests}
        retrieved=[r for r in report if r.get("retrieved")]
        d["quality_gate"].update(
            **outcome_counts(report),
            models_retrieved=sorted({r["model"].casefold() for r in retrieved}),
            hosts_retrieved=sorted({r["host"] for r in retrieved}),
            identities_resolved=sum("availability" in r for r in report),
        )
        d["updated"]=q.STAMP
        q.PATH.write_text(json.dumps(d,indent=2))
        Path("reference-pilot-report.json").write_text(json.dumps(report,indent=2))
        print("Final staged report:",json.dumps(d["quality_gate"]),flush=True)
if __name__=="__main__":main()
