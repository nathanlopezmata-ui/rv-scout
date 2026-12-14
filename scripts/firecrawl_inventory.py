"""Firecrawl seller verification with independent, visually checked exact-year photo fallback."""
import json, os, re, time
from pathlib import Path
import research_full as q
import benchmark_firecrawl as pilot
import pilot_gallery as pg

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
MODELS=("Salem Hemisphere 356QB","Wildwood Heritage Glen 356QB","Coachmen Chaparral 367BH","Palomino Puma 39DBT","Forest River Sierra 381RBOK","Keystone Avalanche 395BH","Heartland Milestone 386BH","Forest River Sabre 38DBQ","Forest River Sandpiper 383RBLOK","Keystone Avalanche 396BH")
def main():
    key=os.getenv("FIRECRAWL_API_KEY","")
    if not key:raise SystemExit("Firecrawl secret missing")
    d=json.loads(q.PATH.read_text())
    q.REVIEWED={k:{kind:(v[kind],v["source"]) for kind in q.KINDS} for k,v in REFERENCE.items()}
    # Independently inspected exact-year exterior and interior examples.
    q.REVIEWED["2017|Forest River Sierra 381RBOK"]={
      "floorplan":("https://spec.dlrwebservice.com/3/rv/fp/2017-Forest-River-Sierra-381RBOK-fp.jpeg","https://www.rvusa.com/rv-guide/2017-forest-river-sierra-381rbok-fifth-wheel-specs-fp29525"),
      "exterior":("https://d1gn2w3at35yty.cloudfront.net/media/unit_media/11706836/141.jpg","https://berrylandcampers.com/trailers/fifth-wheel/forest-river/forest-river/sierra/N044424/overview"),
      "interior":("https://res.cloudinary.com/outdoorsy/image/upload/c_limit,w_2880,h_2160/t_odw,a_exif,q_auto,f_webp,h_576,w_768,c_fill/v1525460688/p/rentals/29594/images/pdp8chglfun48jk7lfau.jpg","https://www.outdoorsy.com/rv-rental/lenoir_nc/2017_forest-river_sierra_29594-listing")
    }
    catalog=d.setdefault("reference_catalog",{})
    sierra=catalog.setdefault("2017|Forest River Sierra 381RBOK",{})
    guide="https://www.rvusa.com/rv-guide/2017-forest-river-sierra-381rbok-fifth-wheel-specs-fp29525"
    sierra["source_pages"]=[guide]+[u for u in sierra.get("source_pages",[]) if u!=guide]
    for m,t,u in q.SEEDS:
        d["leads"].setdefault(u,{"model":m,"title":t,"url":u,"snippet":"","history":[],"first_seen":q.STAMP,"last_seen":q.STAMP})
    # Retain independently verified complete records until their evidence expires.
    # Rechecked records are invalidated immediately before the fresh scrape.
    for x in d["leads"].values():
        x["publish_ready"]=bool(x.get("publish_ready") and x.get("price_evidence")=="seller_page" and q.fresh(x.get("price_checked")) and x.get("layout",{}).get("status")=="match" and x.get("availability")!="unavailable" and x.get("indexed_status")!="unavailable" and 5000<=(x.get("price") or 0)<=35000 and set(x.get("verified_gallery",{}))==set(q.KINDS) and all(q.fresh(v.get("checked")) for v in x["verified_gallery"].values()))
    targets=[]
    for m,t,u in (q.SEEDS[2],q.SEEDS[0]):
        x=d["leads"][u]
        if x.get("availability")!="unavailable" and x.get("indexed_status")!="unavailable":targets.append(x)
    # Next passes may select up to 12 offers across all tracked models.
    if os.getenv("FOCUSED_TEST")!="1":
        pools={m:[] for m in MODELS}
        for x in sorted(d["leads"].values(),key=lambda x:(not(0<(x.get("price") or x.get("indexed_price") or 0)<=35000),x.get("full_page_checked",""))):
            if x in targets or x.get("model") not in pools or x.get("availability")=="unavailable" or x.get("indexed_status")=="unavailable":continue
            if q.identity(x,x.get("title","")) and q.individual(x):pools[x["model"]].append(x)
        while len(targets)<12 and any(pools.values()):
            for m in MODELS:
                if len(targets)>=12:break
                if pools[m]:targets.append(pools[m].pop(0))
    report=[]
    reference_requests=0
    month=q.NOW.strftime("%Y-%m")
    slot=q.NOW.strftime("%Y-%m-%d")+str(q.NOW.hour//12)
    ledger=d.setdefault("firecrawl_credits",{})
    ledger.setdefault(month,0)
    if os.getenv("FOCUSED_TEST")!="1" and d.get("firecrawl_slot")==slot:
        print("Firecrawl already ran in this search slot; retain fresh inventory.")
        q.PATH.write_text(json.dumps(d,indent=2));return
    d["firecrawl_slot"]=slot
    try:
        for x in targets:
            row={"title":x["title"],"url":x["url"]};report.append(row)
            if ledger[month]>=850:
                row["error"]="monthly_scan_cap";break
            ledger[month]+=1
            q.PATH.write_text(json.dumps(d,indent=2))
            x["publish_ready"]=False
            data,error=pilot.scrape(x["url"],key)
            x["full_page_checked"]=q.STAMP
            if error:
                row["error"]=error
                if error in ("api_http_401","api_http_402","api_http_403","api_http_429"):break
                continue
            raw=data.get("markdown") or "";html=data.get("rawHtml") or ""
            parsed=q.listing_sections(x,raw,(data.get("metadata") or {}).get("title",""))
            if pilot.sold_badge(raw,html):
                x["availability"]="unavailable";row["error"]="sold_badge";continue
            if not parsed:
                row["error"]="identity_or_stock_unresolved";continue
            if parsed["availability"]=="unavailable":
                x["availability"]="unavailable";row["error"]="unavailable";continue
            row.update(price=parsed["price"],layout=parsed["layout"],availability=parsed["availability"])
            if not parsed["price"] or not 5000<=parsed["price"]<=35000 or parsed["layout"]["status"]!="match":
                row["error"]="price_or_layout_unresolved";continue
            candidates,attrs,structured=pg.collect(x,parsed["core"],html,parsed["stock"])
            statuses={str(o["availability"]).lower() for o in structured}
            if statuses & {"soldout","outofstock","discontinued"}:
                x["availability"]="unavailable";row["error"]="structured_sold";continue
            if statuses & {"instock","limitedavailability"}:
                parsed["availability"]="advertised_available"
            row["availability"]=parsed["availability"]
            # Validate known exact-model stock/reference photos, then use the seller gallery
            # for any missing categories. Access restrictions remain enforced on all hosts.
            details={};cache={}
            q.image_bytes=lambda u:pg.diagnose_download(u,details,cache)
            refs=q.gallery(x,[])
            # Prefer seller photos only when reference gallery is incomplete;
            # no credit-consuming vision calls are needed when reference categories are complete.
            g=refs if set(refs)==set(q.KINDS) else q.gallery(x,candidates,catalog)
            # Bounded rendered reference-page fallback, never used for offer evidence.
            yr=re.search(r"\b(?:19|20)\d{2}\b",x["title"])
            identity_key=yr.group()+"|"+x["model"] if yr else ""
            entry=catalog.get(identity_key,{})
            if set(g)!=set(q.KINDS) and reference_requests<2:
                for src in entry.get("source_pages",[])[:3]:
                    if src==x["url"] or reference_requests>=2 or ledger[month]>=850:continue
                    reference_requests+=1;ledger[month]+=1
                    q.PATH.write_text(json.dumps(d,indent=2))
                    refdata,referror=pilot.scrape(src,key)
                    if referror:continue
                    meta=refdata.get("metadata") or {}
                    reftext=refdata.get("markdown") or ""
                    heading=" ".join(re.findall(r"(?m)^#{1,3}\s+([^\n]+)",reftext)[:3])
                    if not (q.identity(x,meta.get("title") or "") or q.identity(x,heading)):continue
                    ref_candidates=pilot.collect({**x,"url":src},reftext,refdata.get("rawHtml") or "","")
                    for item in ref_candidates:
                        item["source"]=src
                    g=q.gallery(x,candidates+ref_candidates,catalog)
                    if set(g)==set(q.KINDS):break
            row["reference_requests_this_run"]=reference_requests
            row.update(candidate_count=len(candidates),gallery_categories=list(g),downloads=[{"url":u,**v} for u,v in details.items()])
            q.apply_evidence(x,parsed,"firecrawl_full_page")
            x["individual"]=True;x["last_seen"]=q.STAMP
            x["indexed_status"]=parsed["availability"]
            if set(g)==set(q.KINDS) and x.get("price_evidence")=="seller_page" and x.get("indexed_status")!="unavailable":
                x["verified_gallery"]=g;x["publish_ready"]=True
            row["publish_ready"]=x["publish_ready"]
            print(json.dumps({k:v for k,v in row.items() if k!="downloads"}),flush=True)
            print("Photo checks:",json.dumps({k:sum(v["reason"]==k for v in details.values()) for k in {v["reason"] for v in details.values()}}),flush=True)
            time.sleep(6.2)
    finally:
        ready=[x for x in d["leads"].values() if x.get("publish_ready")]
        d["quality_gate"]={"checked":q.STAMP,"sources_requested":len(targets),"sources_extracted":sum("price" in x for x in report),"sources_unresolved":sum("error" in x for x in report),"complete":len(ready),"complete_under_budget":len(ready),"confirmed_complete":sum(x.get("availability")=="advertised_available" for x in ready),"missing_images":sum("gallery_categories" in x and len(x["gallery_categories"])!=3 for x in report),"missing_current_price":sum(not x.get("price") for x in report)}
        d["updated"]=q.STAMP
        q.PATH.write_text(json.dumps(d,indent=2))
        Path("reference-pilot-report.json").write_text(json.dumps(report,indent=2))
        print("Final staged report:",json.dumps(d["quality_gate"]),flush=True)
if __name__=="__main__":main()
