"""Isolated Firecrawl pilot. Never writes production inventory or deploys Pages."""
import json, os, re, time, urllib.request, urllib.error
from pathlib import Path
from urllib.parse import urlsplit, urljoin
from html.parser import HTMLParser
import research_full as q

OUT=Path("firecrawl-benchmark.json")
def canonical(url):
    p=urlsplit(url)
    return p.scheme,(p.hostname or "").removeprefix("www."),p.port or 443,p.path.rstrip("/"),p.query

def scrape(url,key):
    headers={"Content-Type":"application/json"}
    if key:headers["Authorization"]="Bearer "+key
    req=urllib.request.Request("https://api.firecrawl.dev/v2/scrape",
        data=json.dumps({"url":url,"formats":["markdown","rawHtml"],"onlyMainContent":False,"maxAge":0,"proxy":"basic","timeout":45000}).encode(),headers=headers)
    try:
        with urllib.request.urlopen(req,timeout=65) as f: payload=json.load(f)
        if not payload.get("success"):return None,"api_unsuccessful"
        data=payload.get("data") or {}
        meta=data.get("metadata") or {}
        if meta.get("statusCode") not in (None,200):return None,"page_status_"+str(meta.get("statusCode"))
        if meta.get("error"):return None,"page_error"
        actual=meta.get("url") or meta.get("sourceURL")
        if not actual or canonical(actual)!=canonical(url):return None,"redirect_or_missing_identity"
        return data,None
    except urllib.error.HTTPError as e:return None,"api_http_"+str(e.code)
    except Exception as e:return None,type(e).__name__

class Badges(HTMLParser):
    def __init__(self):
        super().__init__();self.badges=[]
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        if tag=="img":
            self.badges.append((a.get("alt","")+" "+a.get("title",""),a.get("src","")))

def sold_badge(raw,html):
    # Require explicit sold/pending badge, not 'sold by' or sales navigation.
    p=Badges();p.feed(html or "")
    candidates=p.badges+re.findall(r"!\[([^\]]*)\]\(([^)\s]+)\)",raw or "")
    return any(re.fullmatch(r"\s*(?:sold!?|sale pending|pending sale)\s*",alt,re.I)
               or re.search(r"/(?:sold|sale[-_]?pending)(?:[-_][a-z0-9]+)?\.(?:png|gif|jpe?g|webp)(?:[?#]|$)",src,re.I)
               for alt,src in candidates)

def collect(x,raw,html,stock):
    """Use images whose labels identify the exact RV, not general website imagery."""
    p=q.GalleryHTML();p.feed(html or "")
    pairs=p.items+re.findall(r"!\[([^\]]*)\]\((https?://[^)\s]+)(?:\s+[^)]*)?\)",raw)
    out={}
    for alt,src in pairs:
        u=urljoin(x["url"],src)
        if urlsplit(u).scheme!="https" or not urlsplit(u).hostname:continue
        if re.search(r"logo|placeholder|no[-_]?image|favicon|sprite|banner|spacer|/white\.gif|/blank\.gif|/sold",urlsplit(u).path,re.I):continue
        other=q.stock_from(alt)
        if other and stock and other!=stock:continue
        if q.identity(x,alt) or (re.search(r"floor[\s_-]*plan|unit_tech_drawing",alt+" "+u,re.I) and ("unit_tech_drawing" in u or q.identity(x,alt))):
            out.setdefault(u,{"url":u,"alt":alt,"scope":"listing","source":x["url"]})
    return list(out.values())[:32]

def inspect(x,data):
    raw=data.get("markdown") or "";html=data.get("rawHtml") or ""
    meta=data.get("metadata") or {}
    result={"url":x["url"],"title":x["title"],"retrieved":True,"markdown_chars":len(raw),"html_chars":len(html)}
    if sold_badge(raw,html):
        result.update(status="sold_badge",availability="unavailable")
        return result
    parsed=q.listing_sections(x,raw,meta.get("title") or "")
    if not parsed:
        result.update(status="identity_or_stock_unresolved")
        return result
    result.update(stock=parsed["stock"],price=parsed["price"],price_quote=parsed["price_quote"],layout=parsed["layout"],availability=parsed["availability"])
    if parsed["availability"]=="unavailable":
        result["status"]="unavailable";return result
    if not parsed["price"] or parsed["layout"]["status"]!="match":
        result["status"]="price_or_layout_unresolved";return result
    candidates=collect(x,parsed["core"],html,parsed["stock"])
    # Do not inherit unvalidated curated reference photos in this benchmark.
    q.REVIEWED={}
    result["image_candidates"]=len(candidates)
    gallery=q.gallery(x,candidates)
    result["gallery"]=gallery
    result["status"]="complete" if set(gallery)==set(q.KINDS) else "photos_incomplete"
    return result

def main():
    d=json.loads(Path("site/inventory.json").read_text())
    key=os.getenv("FIRECRAWL_API_KEY","").strip()
    # Anonymous mode is a limited pilot; account mode is a single 20-page benchmark.
    if not key:raise SystemExit("FIRECRAWL_API_KEY is missing; add the repository Actions secret.")
    limit=20
    items=[{"model":m,"title":t,"url":u} for m,t,u in q.SEEDS]
    known={x["url"] for x in items}
    # Prioritize budget-matching leads, while sampling each named model before
    # taking multiple additional units of the same trim.
    tracked=("Salem Hemisphere 356QB","Wildwood Heritage Glen 356QB","Coachmen Chaparral 367BH","Palomino Puma 39DBT","Forest River Sierra 381RBOK","Keystone Avalanche 395BH","Heartland Milestone 386BH","Forest River Sabre 38DBQ","Forest River Sandpiper 383RBLOK","Keystone Avalanche 396BH")
    pools={m:[] for m in tracked}
    for x in sorted(d["leads"].values(),key=lambda x:(not(0<(x.get("price") or x.get("indexed_price") or 0)<=35000),x.get("last_seen","")),reverse=False):
        if x.get("url") in known or x.get("model") not in pools or not q.identity(x,x.get("title","")) or not re.search(r"\bused\b",x.get("title",""),re.I):continue
        if x.get("availability")=="unavailable" or not q.individual(x):continue
        pools[x["model"]].append(x)
    while len(items)<limit and any(pools.values()):
        for model in tracked:
            if len(items)>=limit:break
            if not pools[model]:continue
            x=pools[model].pop(0)
            items.append(x);known.add(x["url"])
    rows=[]
    report={"mode":"api_key" if key else "keyless","limit":limit,"budget":35000,"tracked_models":list(tracked),"models_sampled":sorted(set(x["model"] for x in items[:limit])),"baseline":{"tavily_previous_pages":15,"tavily_previous_complete_under_budget":0},"results":rows}
    try:
        for x in items[:limit]:
            data,error=scrape(x["url"],key)
            if error:
                row={"url":x["url"],"title":x["title"],"retrieved":False,"status":error}
            else:row=inspect(x,data)
            rows.append(row)
            print(json.dumps({k:v for k,v in row.items() if k!="gallery"}),flush=True)
            if error in ("api_http_401","api_http_402","api_http_403","api_http_429"):break
            time.sleep(6.2)
    finally:
        report["summary"]={"attempted":len(rows),"retrieved":sum(bool(x.get("retrieved")) for x in rows),"priced":sum(bool(x.get("price")) for x in rows),"complete_under_budget":sum(x.get("status")=="complete" and 0<x.get("price",0)<=35000 for x in rows),"complete_available_under_budget":sum(x.get("status")=="complete" and x.get("availability")=="advertised_available" and 0<x.get("price",0)<=35000 for x in rows)}
        OUT.write_text(json.dumps(report,indent=2))
        print("Firecrawl benchmark:",json.dumps(report["summary"]),flush=True)
    if not report["summary"]["complete_available_under_budget"]:
        raise SystemExit("Not validated: no fully verified advertised-available under-budget listing. No deployment.")
if __name__=="__main__":main()
