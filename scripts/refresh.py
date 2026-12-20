import os, json, datetime, re, urllib.request
from pathlib import Path
from urllib.parse import urlsplit
import evidence_pipeline as ep
from enrich import labelled_price, exact_identity, individual, layout_evidence

path = Path("site/inventory.json")
data = json.loads(path.read_text())
key = os.environ["TAVILY_API_KEY"]

models = [
    "Salem Hemisphere 356QB",
    "Wildwood Heritage Glen 356QB",
    "Coachmen Chaparral 367BH",
    "Palomino Puma 39DBT",
    "Forest River Sierra 381RBOK",
    "Keystone Avalanche 395BH",
    "Heartland Milestone 386BH",
    "Forest River Sabre 38DBQ",
    "Forest River Sandpiper 383RBLOK",
    "Keystone Avalanche 396BH"
]

now = datetime.datetime.now(datetime.timezone.utc)
month = now.strftime("%Y-%m")
stamp = now.isoformat()
slot = now.strftime("%Y-%m-%d") + str(now.hour // 12)
data["credits"].setdefault(month, 0)

def save():
    path.write_text(json.dumps(data, indent=2))

holdout=os.getenv("HOLDOUT_TEST")=="1"
blocked=ep.excluded_hosts(data["leads"].values())
if holdout and slot in data["slots"] and data.get("verification_budget_v5"):
    print("Use existing discovery in this slot without new search charges")
    raise SystemExit(0)
# Check provider-wide usage on every path, not just holdout. Provider totals
# include staging and production; a local inventory ledger alone does not.
# Reserve the maximum scheduled searches plus reference-image lookups.
from quota import check
if holdout:
    print("Excluded access-restricted hosts",len(blocked))
used,limit=check("tavily",14)
data["credits"][month]=max(used,data["credits"][month])
if data["credits"][month]+14>limit:
    raise SystemExit("Insufficient verified search allowance")
if not holdout and slot in data["slots"] and data.get("verification_budget_v5"):
    raise SystemExit(0)
data["verification_budget_v5"]=True
if slot not in data["slots"]:
    data["slots"].append(slot)
data["slots"] = data["slots"][-70:]

queries = [(m, f'used "{m}" RV for sale dealer asking price')
           for m in models]
queries += [
    ("Discovery", "used fifth wheel two full bathrooms two bedrooms washer dryer hookups under $35000 for sale"),
    ("Discovery", "used RV two full baths loft laundry prep under $35000 dealer"),
    ("Discovery", "used fifth wheel two full bathrooms private bunkhouse washer dryer prep individual RV listing stock price at or below $35000"),
    ("Discovery", "used destination trailer two full bathrooms two bedrooms washer dryer hookups individual listing at or below $35000"),
    ("Discovery", "used fifth wheel two full baths bunkhouse under $35000 RV dealer stock number photos")
]

source_cache={}
half=now.hour//12
# Both priority 356QB models every cycle; four of the remaining eight per cycle.
# All ten named models get coverage over the two daily runs.
scheduled=queries[:10] if holdout else queries[:2]+queries[2+half*4:6+half*4]
for model, query in scheduled+[queries[10+(now.day+i)%5] for i in range(2)]:
    if holdout and model!="Discovery" and models.index(model)%2==half:
        # Rotate half the models beyond dealers with /product/ paths at no extra cost.
        query=f'used "{model.split()[-1]}" "{model.split()[-2]}" RV for sale stock price'
    elif model!="Discovery" and (holdout or now.day%2):
        query=f'used "{model.split()[-1]}" "{model.split()[-2]}" "two full" dealer sale price inurl:product' 
    if holdout and model=="Discovery":
        query=query.replace("under $35000","").replace("at or below $35000","")+" inurl:product"
    if data["credits"][month] >= 900:
        break
    data["credits"][month] += 1
    save()

    try:
        request = urllib.request.Request(
            "https://api.tavily.com/search",
            data=json.dumps({
                "query": query,
                "exclude_domains":sorted(blocked|ep.NON_DEALERS)[:100],
                "search_depth": "basic",
                "auto_parameters": False,
                "max_results": 20,
                "include_answer": False,
                "include_raw_content": "markdown"
            }).encode(),
            headers={
                "Authorization": "Bearer " + key,
                "Content-Type": "application/json"
            }
        )
        with urllib.request.urlopen(request, timeout=45) as response:
            results = json.load(response)["results"]

        for result in results:
            url = result.get("url", "")
            if urlsplit(url).scheme not in ("https", "http"):
                continue
            if ep.dealer_host(url) in blocked:continue
            if holdout:
                for lead in ep.inventory_links(url,result.get("raw_content") or ""):
                    data["leads"].setdefault(lead["url"],lead)
            title = result.get("title", "")
            snippet = result.get("content", "")
            if model != "Discovery" and model.split()[-1].lower() not in (title + snippet).lower():
                continue
            if not re.search(r"used|for sale|dealer|inventory|sale price",
                             title + snippet, re.I):
                continue
            amounts = {int(x.replace(",", "")) for x in
                       re.findall(r"\$\s*([\d,]+)", title + " " + snippet)}
            amounts = {x for x in amounts if 5000 <= x <= 200000}
            price = labelled_price(snippet)
            old = data["leads"].get(url, {"history": [], "first_seen": stamp})
            history = old["history"]
            # Only seller-page verified prices enter the new verified price history.
            matched=next((m for m in models if exact_identity({"title":title,"model":m},title)),None)
            selected=matched or (old.get("model") if model=="Discovery" and old.get("model") not in (None,"Discovery") else model)
            old.update({
                "model": selected,
                "title": title,
                "snippet": snippet,
                "indexed_price": price,
                "url": url,
                "last_seen": stamp
            })
            old["search_signal"]=ep.search_signal(old,result.get("raw_content") or snippet)
            data["leads"][url] = old
            if isinstance(result.get("raw_content"),str) and result["raw_content"]:
                source_cache[url]={"url":url,"title":title,"raw_content":result["raw_content"],"method":"tavily_search_full"}

    except urllib.error.HTTPError as error:
        print("Search HTTP error:", error.code)
        if error.code in (401, 403, 429, 432, 433):
            break
    except Exception as error:
        print(type(error).__name__)

    save()

# Seed specific dealer pages found in manual research; recheck via enrich.py.
# Observed public web copies are not current dealer verification.
for url,title,snippet in [
    ("https://www.hilltopcamper.com/product/used-2017-forest-river-rv-sierra-381rbok-3780478-5","Used 2017 Forest River RV Sierra 381RBOK | Brainerd, MN | #20114A","Dealer page advertised Our Price: $29,995. Front master bedroom, rear private bunkhouse, two full baths, washer/dryer prep. 19 gallery images. Web copy may be stale."),
    ("https://www.showmerv.com/product/used-2017-forest-river-rv-sierra-381rbok-3810653-5","Used 2017 Forest River RV Sierra 381RBOK | Clinton, MO | #E325","Dealer page advertised List Price: $27,900. Same-year 381RBOK model layout: front master bedroom, rear private bunkhouse, two full baths, washer/dryer prep. 29 gallery images. Web copy may be stale.")
]:
    if url not in data["leads"]:
        data["leads"][url]={"model":"Forest River Sierra 381RBOK","title":title,"snippet":snippet,"url":url,"first_seen":stamp,"last_seen":stamp,"history":[],"availability":"unconfirmed","source_note":"Manually discovered public web copy; fresh seller verification required"}
Path("/tmp/rv-scout-source-cache.json").write_text(json.dumps(source_cache))
data["updated"] = stamp
save()
if holdout:
    print("Inventory URLs",len(data["leads"]),"linked",sum("discovered_from" in x for x in data["leads"].values()),"reserved",data["credits"][month])
    raise SystemExit(0)
# Search separately for exact-year/model reference images. Cache by model, not listing.
# Image descriptions are search evidence, not dealer confirmation or unit photographs.
catalog=data.setdefault("reference_catalog",{})
targets={}
for x in data["leads"].values():
    if not individual(x) or x.get("model")=="Discovery" or layout_evidence(x.get("snippet",""))["status"]=="mismatch": continue
    yr=re.search(r"\b(?:19|20)\d{2}\b",x.get("title",""))
    if not yr: continue
    p=labelled_price(x.get("snippet",""))
    if p is not None and p>35000: continue
    if re.search(r"\b(?:sale pending|no longer available|sold out)\b",x.get("snippet",""),re.I): continue
    if layout_evidence(x.get("snippet",""))["status"]=="match" or p:
        targets[yr.group()+"|"+x["model"]]=x
todo=[]
for identity,x in targets.items():
    entry=catalog.setdefault(identity,{})
    if all(x.get("verified_gallery",{}).get(k) for k in ("floorplan","exterior","interior")): continue
    last=entry.get("attempted","")
    try:
        if now-datetime.datetime.fromisoformat(last)<datetime.timedelta(days=2): continue
    except ValueError: pass
    todo.append((identity,x))
todo.sort(key=lambda pair:(layout_evidence(pair[1].get("snippet",""))["status"]!="match",catalog[pair[0]].get("attempted",""),"356QB" not in pair[0]))
for identity,x in todo[:2]:
    if data["credits"][month]>=900: break
    entry=catalog[identity]
    entry["attempted"]=stamp
    data["credits"][month]+=1
    save()
    missing=[k for k in ("floorplan","exterior","interior") if not x.get("verified_gallery",{}).get(k)]
    kind=missing[int(entry.get("search_round",0))%len(missing)] if missing else "floorplan"
    entry["search_round"]=int(entry.get("search_round",0))+1
    query=identity.replace("|"," ")+" RV "+kind+" exact model year dealer gallery manufacturer photos"
    try:
        request=urllib.request.Request("https://api.tavily.com/search",data=json.dumps({"query":query,"search_depth":"basic","auto_parameters":False,"max_results":6,"include_images":True,"include_image_descriptions":True}).encode(),headers={"Authorization":"Bearer "+key,"Content-Type":"application/json"})
        with urllib.request.urlopen(request,timeout=45) as response: result=json.load(response)
        sources=entry.setdefault("source_pages",[])
        for hit in result.get("results",[]):
            u=hit.get("url","")
            if isinstance(u,str) and urlsplit(u).scheme=="https" and urlsplit(u).hostname and exact_identity(x,str(hit.get("title",""))):
                if u not in sources: sources.append(u)
        entry["source_pages"]=sources[-10:]
        for img in result.get("images",[]):
            if not isinstance(img,dict): continue
            url=img.get("url",""); desc=img.get("description","")
            if not isinstance(desc,str) or not exact_identity(x,desc): continue
            if not isinstance(url,str) or urlsplit(url).scheme!="https" or not urlsplit(url).hostname: continue
            kinds=[k for k,pattern in [("floorplan",r"floor[\s-]*plan|layout drawing"),("exterior",r"exterior|outside|front view|rear view"),("interior",r"interior|kitchen|living room|bedroom|bunkhouse|bathroom|dinette")] if re.search(pattern,desc,re.I)]
            if len(kinds)==1:
                k=kinds[0]
                candidates=entry.setdefault("image_candidates",{}).setdefault(k,[])
                if not any(v["url"]==url for v in candidates): candidates.append({"url":url,"description":desc})
                entry["image_candidates"][k]=candidates[-8:]
    except urllib.error.HTTPError as error:
        print("Reference search HTTP error:",error.code)
        if error.code in (401,403,429,432,433): break
    except Exception as error: print("Reference search:",type(error).__name__)
    save()
save()
