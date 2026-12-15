"""Reusable source-evidence and scheduling logic; no listing-specific assumptions."""
from collections import defaultdict
from urllib.parse import urlsplit
import re, json, html as html_lib
from bs4 import BeautifulSoup
import research_full as q
from enrich import Metadata, nodes, image_values

TRACKED=("Salem Hemisphere 356QB","Wildwood Heritage Glen 356QB","Coachmen Chaparral 367BH","Palomino Puma 39DBT","Forest River Sierra 381RBOK","Keystone Avalanche 395BH","Heartland Milestone 386BH","Forest River Sabre 38DBQ","Forest River Sandpiper 383RBLOK","Keystone Avalanche 396BH")

def infer_model(title):
    """Only infer a model from a specific year/brand/trim in the listing title."""
    for model in TRACKED:
        if q.identity({"title":title,"model":model},title):
            return model
    m=re.search(r"\b(?:19|20)\d{2}\s+((?:Forest River|Keystone|Coachmen|Palomino|Heartland|Grand Design|Jayco|Dutchmen|CrossRoads|KZ|Alliance|DRV|Winnebago|Open Range|Highland Ridge|Prime Time|East to West)\s+(?:RV\s+)?[A-Za-z][A-Za-z0-9 -]{1,65}?)\s+(\d{2,4}[A-Z]{2,8})(?![A-Z0-9])",title,re.I)
    if not m:return None
    brand=re.sub(r"\bRV\b","",m.group(1),flags=re.I)
    return " ".join(brand.split()).title()+" "+m.group(2).upper()

def dealer_host(url):
    """Normalize www/mobile host aliases; reject nonproduction staging endpoints."""
    host=(urlsplit(url).hostname or "").lower().rstrip(".")
    return re.sub(r"^(?:www|m)\.", "", host)

def eligible(x):
    u=urlsplit(x.get("url",""))
    t=x.get("title","")
    if u.scheme!="https" or not u.hostname or not q.identity(x,t):return False
    if re.match(r"^(?:aws-test|staging|stage|dev|test|qa)[.-]",dealer_host(x["url"])):return False
    if any(dealer_host(x["url"])==host or dealer_host(x["url"]).endswith("."+host) for host in NON_DEALERS):return False
    if not re.search(r"\bused\b|\bpre[- ]owned\b",t,re.I):
        if not (re.search(r"(?i)\b(?:stock\s*#|RV for Sale in|full bath(?:room)?s?)",t) and
                re.search(r"(?i)\b(?:used|pre[- ]owned)\b",x.get("snippet","")+" "+u.path)):return False
    if re.search(r"\b(?:sold|inventory|floorplans|specifications|rvs for sale|campers for sale|values)\b",t,re.I):return False
    if x.get("availability")=="unavailable" or x.get("indexed_status")=="unavailable":
        # A newer search snippet is not evidence of renewed availability. Require
        # an explicit fresh positive seller-derived status before reconsidering.
        return False
    if sold_notice(t+"\n"+x.get("snippet","")):return False
    if re.search(r"(?i)\bnew\s+(?:20\d\d|fifth wheel|travel trailer|destination trailer)\b",t+" "+x.get("snippet","")[:350]):return False
    if x.get("search_signal",{}).get("status")=="unavailable":return False
    if re.search(r"(?im)^\s*[#* -]*(?:sold[!. ]*|sale pending|pending sale|no longer available)\s*$",x.get("snippet","")):return False
    return True

def choose_targets(leads,limit=12):
    """Refresh expiring ready cards, then rotate across models and hosts."""
    pools=defaultdict(list)
    for x in leads:
        if x.get("model")=="Discovery":
            model=infer_model(x.get("title",""))
            if model:x["model"]=model
        if not eligible(x) or q.fresh(x.get("full_page_checked"),10):continue
        # Repeatedly redirected and identity-less pages should not crowd out
        # fresh candidates. They may reenter after a newly discovered URL.
        if x.get("last_evidence_error") in ("redirect_or_missing_identity","identity_or_stock_unresolved") and q.fresh(x.get("full_page_checked"),168):continue
        pools[x["model"]].append(x)
    def rank(x):
        signal=x.get("search_signal",{})
        p=signal.get("price") or x.get("price") or x.get("indexed_price") or 0
        known=0 if 0<p<=35000 else 1 if not p else 2
        return (known,signal.get("status")!="advertised_available",signal.get("layout")!="match",not signal,not q.fresh(x.get("last_seen"),6),x.get("full_page_checked") or "",x.get("url",""))
    for p in pools.values():p.sort(key=rank)
    ready=sorted([x for p in pools.values() for x in p if x.get("publish_ready") and not q.fresh(x.get("price_checked"),24)],key=lambda x:x.get("price_checked") or "")
    selected=ready[:min(4,limit)]
    for x in selected:pools[x["model"]].remove(x)
    # First select each model once. Prioritize pinned models, then rotate older work.
    while len(selected)<limit and any(pools.values()):
        order=sorted((m for m in pools if pools[m]),key=lambda m:(m not in TRACKED[:2],pools[m][0].get("full_page_checked") or "",m))
        for m in order:
            if len(selected)>=limit:break
            used_hosts={dealer_host(x["url"]) for x in selected}
            p=pools[m]
            best=min(range(len(p)),key=lambda i:(rank(p[i])[0],dealer_host(p[i]["url"]) in used_hosts,rank(p[i])[1:]))
            selected.append(p.pop(best))
    return selected

def exact_product(x,raw_html,stock=""):
    """Require a unique matching Product/Vehicle, stock or canonical URL binding."""
    parser=Metadata();parser.feed(raw_html)
    expected=stock or q.expected_stock(x)
    products=[]
    url=urlsplit(x["url"])
    for block in parser.blocks:
        try:obj=json.loads(block)
        except (ValueError,TypeError):continue
        for n in nodes(obj):
            types=n.get("@type",[])
            if isinstance(types,str):types=[types]
            # Dealer JSON-LD often uses schema.org URLs instead of bare types.
            # Accept only recognized product classes, not generic WebPage/ItemList.
            kinds={re.split(r"[/#]",str(t).rstrip("/"))[-1] for t in types}
            if not kinds&{"Product","Vehicle","Car","IndividualProduct","MotorizedBicycle"}:continue
            name=str(n.get("name",""))
            if not q.identity(x,name):continue
            sku=str(n.get("sku") or n.get("productID") or "").upper()
            link=urlsplit(str(n.get("url") or ""))
            same_url=bool(link.path and (not link.hostname or link.hostname.removeprefix("www.")==(url.hostname or "").removeprefix("www.")) and link.path.rstrip("/")==url.path.rstrip("/") and link.query==url.query)
            if link.path and not same_url:continue
            if expected and sku!=expected and not (same_url and not sku):continue
            if not (same_url or (expected and sku==expected)):continue
            products.append((sku or expected,n))
    # Duplicated JSON-LD nodes are fine; conflicting products are not.
    unique={json.dumps(n,sort_keys=True):(sku,n) for sku,n in products}
    return next(iter(unique.values())) if len(unique)==1 else None

def current_price_field(obj):
    """Only an unqualified or explicitly current cash amount can set asking price."""
    if any(obj.get(k) is not None for k in ("billingDuration","billingIncrement","billingStart","eligibleTransactionVolume","validForMemberTier")):
        return False
    kind=obj.get("priceType")
    if kind is None:return True
    if not isinstance(kind,str):return False
    # In particular, schema.org/StrikethroughPrice is a former price.
    return re.split(r"[/#]",kind.rstrip("/"))[-1].lower() in {"saleprice","currentprice","sellingprice"}


def parse_offer(x,raw,raw_html,title):
    """Use page text first, then exact-product structured evidence for missing fields."""
    if dealer_host(x["url"])=="rvusa.com":
        raw=marketplace_sections(x,raw)
    base=q.listing_sections(x,raw,title)
    if base and dealer_host(x["url"])=="rvusa.com":
        price,quote=unit_specs_price(base["core"])
        display=corroborated_sale_price(base["core"],base["stock"])
        if display and not price and not quote:
            price,quote=display,f"Matching headline and stock sale price ${display:,}"
        if price and base["price"] is None and not base.get("price_quote"):
            base["price"],base["price_quote"]=price,quote
        elif (price and base["price"]!=price) or (not price and quote):
            base["price"],base["price_quote"]=None,"Conflicting unit spec prices"
    # A title, canonical fetched URL, and exact product/stock binding are all required.
    if not (q.identity(x,title) or base):return None
    if not re.search(r"(?i)\b(?:used|pre[- ]owned)\b",title+" "+raw[:1000]):
        return None
    product=exact_product(x,raw_html,base["stock"] if base else "")
    if base and (sold_notice(title) or sold_notice(base["offer"])):base["availability"]="unavailable"
    if re.search(r"(?i)\bnew\s+20\d\d\b",title):return None
    if not product:return base
    if not base and any(value and value!=product[0] for value in (q.stock_from(raw),q.expected_stock(x))):return None
    sku,n=product
    if not sku:return base
    offers=n.get("offers",[])
    if isinstance(offers,dict):offers=[offers]
    prices=set();statuses=set()
    for offer in offers:
        if not isinstance(offer,dict):continue
        statuses.add(str(offer.get("availability","")).split("/")[-1].lower())
        if not current_price_field(offer):continue
        currency=offer.get("priceCurrency")
        if currency not in (None,"USD"):continue
        # Some dealer platforms expose the exact asking price only through
        # Offer.priceSpecification. Reject monthly and conflicting prices.
        candidates=[offer.get("price")] if currency=="USD" else []
        specs=offer.get("priceSpecification") or []
        if isinstance(specs,dict):specs=[specs]
        for spec in specs:
            if not isinstance(spec,dict):continue
            typ=spec.get("@type",[])
            if isinstance(typ,str):typ=[typ]
            kinds={re.split(r"[/#]",str(t).rstrip("/"))[-1] for t in typ}
            if kinds and not kinds&{"PriceSpecification","UnitPriceSpecification"}:continue
            if spec.get("priceCurrency",currency)!="USD":continue
            if not current_price_field(spec):continue
            candidates.append(spec.get("price"))
        for candidate in candidates:
            try:
                value=float(str(candidate).replace(",",""))
                if value.is_integer() and 5000<=value<=200000:prices.add(int(value))
            except (ValueError,TypeError):pass
    if not base:
        base={"stock":sku,"price":None,"price_quote":None,"layout":{"status":"unknown"},"availability":"unconfirmed","core":raw,"offer":""}
    if re.search(r"(?im)^\s*[#* -]*(?:sold[!. ]*|sale pending|pending sale|no longer available)\s*$",raw):
        base["availability"]="unavailable"
    if sold_notice(title):base["availability"]="unavailable"
    if statuses&{"soldout","outofstock","discontinued","preorder","presale"}:
        base["availability"]="unavailable"
    elif base["availability"]!="unavailable" and statuses&{"instock","limitedavailability"}:
        base["availability"]="advertised_available"
    if str(base.get("price_quote") or "").startswith("Conflicting"):
        base["price"]=None
    elif len(prices)==1:
        p=next(iter(prices))
        if not base["price"]:
            base["price"]=p;base["price_quote"]="Exact-stock USD structured offer"
        elif base["price"]!=p:
            base["price"]=None;base["price_quote"]="Conflicting visible and structured prices"
    elif len(prices)>1:
        base["price"]=None;base["price_quote"]="Conflicting structured prices"
    desc=html_lib.unescape(re.sub(r"<[^>]+>"," ",str(n.get("description") or "")))
    extras=[]
    properties=n.get("additionalProperty") or []
    if isinstance(properties,dict):properties=[properties]
    for prop in properties:
        if isinstance(prop,dict):extras.append(str(prop.get("name",""))+" | "+str(prop.get("value","")))
    alt=q.layout(desc+"\n"+"\n".join(extras))
    base["layout"]=combine_layout(base["layout"],alt)
    return base

def identity_key(x):
    yr=re.search(r"\b(?:19|20)\d{2}\b",x.get("title",""))
    return yr.group()+"|"+x["model"] if yr else ""

def reference_sources(x,catalog,leads):
    """Build a reusable exact-year/model source set; no listing-specific URLs."""
    key=identity_key(x)
    entry=catalog.setdefault(key,{})
    found=[]
    for u in entry.get("source_pages",[]):
        if u!=x["url"] and u not in found:found.append(u)
    for other in leads:
        u=other.get("url","")
        if u==x["url"] or u in found or identity_key(other)!=key:continue
        if q.identity(x,other.get("title","")) and other.get("stock_number") and other.get("price_evidence")=="seller_page":found.append(u)
    return found[:10]

def listing_key(url):
    from urllib.parse import parse_qsl
    p=urlsplit(url)
    query=tuple(sorted((k,v) for k,v in parse_qsl(p.query) if not k.lower().startswith(("utm_","gclid","fbclid"))))
    return dealer_host(url),p.path.rstrip("/"),query

def holdout_pool(leads):
    seeds={listing_key(u) for u in q.SEED_URLS}
    stocks={(identity_key({"model":m,"title":t}),q.expected_stock({"title":t})) for m,t,_ in q.SEEDS}
    unique={}
    for x in leads:
        key=listing_key(x["url"])
        if key in seeds or x.get("source_note") or x.get("publish_ready"):continue
        if (identity_key(x),q.expected_stock(x)) in stocks:continue
        if key not in unique or x.get("last_seen","")>unique[key].get("last_seen",""):unique[key]=x
    return list(unique.values())

def search_signal(x,raw):
    """Rank search copies only. Never promote them to seller evidence."""
    parsed=q.listing_sections(x,raw,x["title"])
    if not parsed:return {}
    return {"status":parsed["availability"],"price":parsed["price"],"layout":parsed["layout"]["status"],
            "stock":parsed["stock"]}

def seller_locations(offer):
    return sorted(set(re.findall(r"(?im)^\s*[*#| -]*(?:unit location|location|located (?:at|in))\s*[:|]?\s*([A-Za-z.' -]{2,45},\s*[A-Z]{2})\b",q.clean(offer))))

def combine_layout(*parts):
    if any(p.get("status")=="mismatch" for p in parts):return {"status":"mismatch"}
    flags={k:any(p.get(k) for p in parts) for k in ("two_full_baths","two_private_rooms","laundry")}
    return dict(flags,status="match" if all(flags.values()) else "unknown",
                evidence=list(dict.fromkeys(v for p in parts for v in p.get("evidence",[]))))

def reference_specs(x,title,markdown):
    """Only reuse explicit architectural details. Laundry must be unit-specific."""
    if not q.identity(x,title) or len(set(re.findall(r"\b20\d\d\b",title)))!=1:return {}
    core=re.split(r"(?im)^#+\s*(?:similar|other|related|standard features|optional|recommended|more models)\b",markdown)[0]
    if not q.identity(x,core[:600]):return {}
    if re.search(r"(?i)\b(?:optional|select models|may vary)\b",core):return {}
    if any(q.norm(trim)!=q.norm(x["model"].split()[-1]) for trim in re.findall(r"\b\d{2,4}[A-Z]{2,8}\b",core)):return {}
    facts=q.layout(core[:18000])
    if facts["status"]=="mismatch":return {}
    return {k:facts[k] for k in ("two_full_baths","two_private_rooms") if facts.get(k)}

NON_DEALERS={"youtube.com","youtu.be","tiktok.com","instagram.com","facebook.com","jdpower.com","pinterest.com"}

def excluded_hosts(leads):
    return {dealer_host(x["url"]) for x in leads
            if x.get("last_evidence_error") in {"page_status_403","page_status_401","access_unavailable","page_status_429"}
            and q.fresh(x.get("full_page_checked"),168)}

def inventory_links(source,markdown):
    """Follow only same-host used-unit links, never transfer page-level claims."""
    from urllib.parse import urljoin,unquote
    seen=set()
    for match in re.finditer(r"(?<!!)\[([^\]\n]{1,220})\]\(([^)\s]+)\)",markdown[:300000]):
        label,target=match.groups()
        url=urljoin(source,target)
        if dealer_host(url)!=dealer_host(source) or urlsplit(url).scheme!="https":continue
        if urlsplit(url).username or urlsplit(url).password:continue
        slug=unquote(urlsplit(url).path).rstrip("/").split("/")[-1].replace("-"," ").replace("+"," ")
        model=infer_model(slug)
        if not model or listing_key(url) in seen:continue
        if not re.search(r"(?i)\b(?:used|pre owned)\s+20\d\d\b",slug):
            # Some unit URLs start with the year. Require a unit identifier
            # and independently matching used title, never a category or specs page.
            if not re.match(r"(?i)^20\d\d\s",slug):continue
            if not re.search(r"(?i)\b\d{5,}[a-z]?\b",slug):continue
            if re.search(r"(?i)\b(?:specs?|specifications|sold|pending|new|unavailable)\b",slug):continue
            if not q.identity({"title":slug,"model":model},label):continue
            if not re.search(r"(?i)\b(?:used|pre[- ]owned)\b",label):continue
            slug="Used "+slug
        if model not in TRACKED and not re.search(r"(?i)(?:BH|DB|QB|DS|FB|RB|BR|BHS|BHT|BHL|BHF|BHQ|DBQ|DBT|BHK|BHD|DBH|DBFS)$",model) and not re.search(r"(?i)two full bath|2 full bath|two bedroom|private bunk",label):continue
        if re.search(r"(?i)\b(?:sold|pending|unavailable)\b",label):continue
        seen.add(listing_key(url))
        yield {"url":url,"model":model if model in TRACKED else model.rsplit(" ",1)[0].title()+" "+model.split()[-1],"title":label if q.identity({"title":slug,"model":model},label) and re.search(r"(?i)\bused\b",label) else slug,
               "discovered_from":source,"snippet":"","history":[],"first_seen":q.STAMP,"last_seen":q.STAMP}
        if len(seen)>=25:break

def sold_notice(text):
    return bool(re.search(r"(?im)^\s*(?:[#>* -]+\s*)?(?:sold(?:!+|\s*[-:|]|\s*$)|sale pending\b|pending sale\b|no longer available\b)",text))

def marketplace_sections(x,raw):
    """RVUSA puts condition and location on the line below the exact heading."""
    main=re.split(r"(?im)^\s*(?:#+\s*)?(?:similar units|recommended listings|related rvs|more rvs from)\b",raw,maxsplit=1)[0]
    heading=re.search(r"(?im)^#{1,3}\s+([^\n]+)\n\s*(?:#{1,3}\s*)?Used (?:Fifth Wheel|Travel Trailer|Destination Trailer) in ([^\n]+)",main)
    if not heading or not q.identity(x,heading[1]):return raw
    region=heading[2].split(",")
    if len(region)<2:return raw
    city,state=[v.strip() for v in region[:2]]
    if not re.fullmatch(r"[A-Za-z .'’-]{2,45}",city) or not re.fullmatch(r"[A-Za-z ]{2,25}",state):return raw
    body=main[heading.end():]
    # Only a complete seller assertion about this exact unit can imply availability.
    status=""
    for line in body[:2000].splitlines():
        if q.identity(x,line) and re.match(r"(?i)^Used 20\d\d ",line) and re.search(
                r"(?i)(?<!not )\bavailable in "+re.escape(city)+r",\s*"+re.escape(state)+r"\b",line):
            status="Status: Available"
            break
    return f"# Used {heading[1]}\nLocation: {city}, {state}\n{status}\n{body}"

def unit_specs_price(core):
    """RVUSA display cards can split price labels and values into separate headings."""
    start=re.search(r"(?im)^\s*(?:#+\s*)?(?:unit specs|unit specifications)\s*$",core)
    if not start:return None,None
    fields=re.split(r"(?im)^\s*(?:#+\s*)?(?:similar|related|estimated payments|financing|payment calculator|description|dealer information|contact dealer|recommended)\b",core[start.end():],maxsplit=1)[0][:3500]
    values={}
    for label,amount in re.findall(r"(?im)^[#*| \t]*(sale price|price)[ \t:|]*(?:\n[#*| \t]*)?\$([\d,]{4,7})(?:\.00)?[ \t|]*$",fields):
        if not re.fullmatch(r"\d{4,6}|\d{1,3},\d{3}",amount):continue
        values.setdefault(label.lower(),set()).add(int(amount.replace(",","")))
    for label in ("sale price","price"):
        if label in values:
            if len(values[label])!=1:return None,"Conflicting unit spec prices"
            value=next(iter(values[label]))
            if 5000<=value<=200000:return value,f"Unit specs {label} ${value:,}"
            break
    return None,None

def corroborated_sale_price(core,stock):
    """Require the top display price and this stock's sale row to agree."""
    text=q.clean(core)
    boundary=re.split(r"(?im)^\s*(?:#+\s*)?(?:similar|related|more rvs|estimated payments|payment calculator|financing|recommended|other listings|dealer details)\b",text,maxsplit=1)[0][:12000]
    money=r"\$([0-9]{1,3},[0-9]{3}|[0-9]{4,6})(?:\.00)?"
    row=re.search(r"(?im)^[# |]*sale price[ :|]*\n[# |]*"+money+r"[ |]*$",boundary)
    if not row:return None
    prefix=boundary[:row.start()]
    if q.stock_from(prefix)!=stock or len(re.findall(r"(?im)^\s*(?:stock|stk)\s*(?:#|number|no\.?|:)",prefix))!=1:return None
    shown=re.findall(r"(?im)^[# |]*"+money+r"[ |]*$",re.split(r"(?im)^[# |]*(?:price|list price|msrp)[ :|]*$",prefix)[0])
    value=int(row[1].replace(",",""))
    if not shown or {int(n.replace(",","")) for n in shown}!={value}:return None
    if re.search(r"(?i)(?:payment|monthly|/mo|finance example)",boundary[max(0,row.start()-40):row.end()+24]):return None
    if 5000<=value<=200000:return value
