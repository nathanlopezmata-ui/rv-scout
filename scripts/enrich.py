"""Collect seller-provided listing image URLs and improve price parsing."""
import datetime as dt
import ipaddress
import json
import re
import socket
import time
import urllib.request
import urllib.error
import urllib.robotparser
from html.parser import HTMLParser
from html import unescape
from pathlib import Path
from urllib.parse import urlsplit, urljoin

PATH = Path("site/inventory.json")
AGENT = "RVScout/1.0"
ROBOTS = {}
LAST = {}
NOW = dt.datetime.now(dt.timezone.utc)

def individual(x):
    t,s,u = (x.get(k,"") for k in ("title","snippet","url"))
    if not re.search(r"\b(?:19|20)\d{2}\b",t) or re.search(r"\b(?:sold|rvs for sale|campers for sale|inventory|price range|floorplans|specifications|model info|values)\b",t,re.I) or re.search(r"\bnew\s+(?:(?:19|20)\d{2}|fifth wheel|travel trailer|destination trailer)\b",t+" "+s,re.I):
        return False
    if re.search(r"youtube\.com|/rv-research/|jdpower\.com",u,re.I) or re.search(r"(?:^|\n)\s*(?:[#* -]+\s*)?SOLD[! .]*\s*(?:\n|$)",s,re.I):
        return False
    m=x.get("model","")
    if m=="Discovery":
        return bool(re.search(r"\bused\b",t+" "+s,re.I) and re.search(r"\b(?:fifth wheel|travel trailer|destination trailer)\b",t+" "+s,re.I))
    return bool(m and m.split()[-1].lower() in t.lower())

def price_from(x):
    s=x.get("snippet","")
    s=re.split(r"(?im)^\s*(?:[#*]+\s*)?(?:Want S.more|Similar Units|Shop Similar|Related categories|Thanks for Stopping By|Explore insurance|Offers on select|Down payment of|Example vehicle|Example STK|USED DISCLAIMER|NEW DISCLAIMER)\b",s,maxsplit=1)[0]
    if re.search(r"prices? ranging|price range|RVs from \$",s,re.I) and not re.search(r"(?:our|sale|asking) price\s*:",s,re.I):
        return None
    pat=r"\$\s*([0-9]{1,3}(?:,[0-9]{3})+|[0-9]{4,6})(?:\.\d{2})?(?![\d,])"
    for pattern in [
        r"(?:our price|sale price|asking price|now price|internet price|dealer price|selling price)\s*[:\-]?\s*"+pat,
        r"(?m)^\s*(?:[#*]+\s*)?(?:price|sales price|list price)\s*[:\-]?\s*"+pat+r"\s*$",
        r"(?m)^\s*"+pat+r"\s*$"
    ]:
        vals={int(v.replace(",","")) for v in re.findall(pattern,s,re.I) if 5000<=int(v.replace(",",""))<=200000}
        if vals:
            return next(iter(vals)) if len(vals)==1 else None
    return None

def safe(url):
    try:
        p=urlsplit(url)
        if p.scheme!="https" or not p.hostname or p.username or p.password or p.port not in (None,443):
            return False
        return all(ipaddress.ip_address(a[4][0]).is_global for a in socket.getaddrinfo(p.hostname,443,type=socket.SOCK_STREAM))
    except (OSError,ValueError):
        return False

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        return None

OPENER=urllib.request.build_opener(NoRedirect)

def get(url,limit):
    if not safe(url):
        raise ValueError("Not public HTTPS")
    host=urlsplit(url).netloc
    time.sleep(max(0,2-(time.monotonic()-LAST.get(host,0))))
    LAST[host]=time.monotonic()
    req=urllib.request.Request(url,headers={"User-Agent":AGENT,"Accept":"text/html,text/plain"})
    with OPENER.open(req,timeout=8) as r:
        return r.read(limit).decode("utf-8","replace")

def allowed(url):
    origin="https://"+urlsplit(url).netloc
    if origin not in ROBOTS:
        try:
            txt=get(origin+"/robots.txt",200_000)
            if "<html" in txt[:300].lower():
                ROBOTS[origin]=False
            else:
                rp=urllib.robotparser.RobotFileParser()
                rp.parse(txt.splitlines())
                ROBOTS[origin]=rp
        except urllib.error.HTTPError as e:
            ROBOTS[origin]=e.code in (404,410)
        except Exception:
            ROBOTS[origin]=False
    rule=ROBOTS[origin]
    if isinstance(rule,bool):
        return rule
    delay=rule.crawl_delay(AGENT) or rule.crawl_delay("*") or 0
    if delay>10:
        return False
    if delay:
        host=urlsplit(url).netloc
        time.sleep(max(0,delay-(time.monotonic()-LAST.get(host,0))))
    return rule.can_fetch(AGENT,url)

class Metadata(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.meta=[]
        self.images=[]
        self.page_title=[]
        self.in_title=False
        self.blocks=[]
        self.current=None
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        if tag=="title":
            self.in_title=True
        if tag=="img":
            alt=a.get("alt","") or a.get("title","") or ""
            for k in ("data-src","data-lazy","data-original","data-large","src"):
                if a.get(k):
                    self.images.append((alt,a[k]))
        if tag=="meta" and (a.get("property") or a.get("name") or "").lower() in ("og:image","og:image:secure_url","twitter:image","twitter:image:src"):
            self.meta.append(a.get("content",""))
        if tag=="script" and (a.get("type") or "").lower()=="application/ld+json":
            self.current=[]
    def handle_data(self,data):
        if self.in_title:
            self.page_title.append(data)
        if self.current is not None:
            self.current.append(data)
    def handle_endtag(self,tag):
        if tag=="title":
            self.in_title=False
        if tag=="script" and self.current is not None:
            self.blocks.append("".join(self.current))
            self.current=None

def nodes(v):
    if isinstance(v,list):
        for q in v:
            yield from nodes(q)
    elif isinstance(v,dict):
        yield v
        for k in ("@graph","mainEntity","item"):
            if k in v:
                yield from nodes(v[k])

def image_values(v):
    if isinstance(v,str):
        yield v
    elif isinstance(v,list):
        for q in v:
            yield from image_values(q)
    elif isinstance(v,dict):
        yield from image_values(v.get("contentUrl") or v.get("url") or "")

def photos(html,url,model,title):
    parser=Metadata()
    parser.feed(html)
    found=[]
    trim=model.split()[-1].lower() if model!="Discovery" else ""
    for block in parser.blocks:
        try:
            obj=json.loads(block)
        except (ValueError,TypeError):
            continue
        for n in nodes(obj):
            types=n.get("@type",[])
            if isinstance(types,str):
                types=[types]
            name=str(n.get("name","")).lower()
            if not any(t in ("Product","Vehicle","Car","MotorizedBicycle","IndividualProduct") for t in types):
                continue
            if trim and trim not in name:
                continue
            if not trim and (not name or name not in title.lower()):
                continue
            found.extend(image_values(n.get("image",[])))
    for alt,src in parser.images:
        if trim and trim in alt.lower() and not re.search(r"floor\s*plan|logo|stock image",alt,re.I):
            found.append(src)
    found.extend(parser.meta)
    out=[]
    for v in found:
        if not v:
            continue
        src=urljoin(url,v)
        p=urlsplit(src)
        if p.scheme!="https" or not p.hostname or p.username or p.password or re.search(r"(?:logo|placeholder|no[-_]?image|default[-_]?image|favicon|sprite|banner|/white\.gif|/spacer\.gif)",p.path,re.I):
            continue
        if src not in out:
            out.append(src)
    return out[:8]


def listing_status(html,x):
    """Positive listing-level evidence only; general site navigation is not proof."""
    p=Metadata()
    p.feed(html)
    title=" ".join(p.page_title)
    trim=x.get("model","").split()[-1].lower()
    if re.search(r"\b(?:sold|no longer available|listing removed|page not found)\b",title,re.I):
        return "unavailable"
    # Require a matching listing title rather than a redirected category page.
    if x.get("model")!="Discovery" and trim not in title.lower():
        return "unconfirmed"
    for block in p.blocks:
        try:
            obj=json.loads(block)
        except (ValueError,TypeError):
            continue
        for n in nodes(obj):
            name=str(n.get("name","")).lower()
            if not name or (x.get("model")!="Discovery" and trim not in name):
                continue
            if x.get("model")=="Discovery" and name not in x.get("title","").lower():
                continue
            offers=n.get("offers",[])
            for offer in offers if isinstance(offers,list) else [offers]:
                if not isinstance(offer,dict):
                    continue
                a=str(offer.get("availability","")).split("/")[-1].lower()
                if a in ("soldout","outofstock","discontinued"):
                    return "unavailable"
                if a in ("instock","limitedavailability"):
                    return "advertised_available"
    # Visible listing body, before related units or legal disclaimers.
    body=unescape(re.sub(r"<[^>]+>"," ",re.sub(r"<(?:script|style)\b[^>]*>.*?</(?:script|style)>"," ",html,flags=re.I|re.S)))
    body=re.sub(r"\s+"," ",body)
    m=re.search(re.escape(trim),body,re.I) if trim and x.get("model")!="Discovery" else None
    if not m:
        return "unconfirmed"
    segment=body[m.start():m.start()+3500]
    segment=re.split(r"similar (?:units|rvs|inventory)|related listings|disclaimer|example vehicle",segment,flags=re.I)[0]
    if re.search(r"\b(?:this (?:rv|unit|vehicle|listing) (?:has been sold|is sold|is no longer available)|sale pending|sold out|SOLD!)\b",segment,re.I):
        return "unavailable"
    if re.search(r"\b(?:in stock|available now|currently available|available for sale)\b",segment,re.I):
        return "advertised_available"
    return "unconfirmed"


def main():
    d=json.loads(PATH.read_text())
    candidates=[]
    for x in d["leads"].values():
        x["individual"]=individual(x)
        if not x["individual"]:
            x["availability"]="unavailable" if re.search(r"\bSOLD\b",x.get("title",""),re.I) else "unconfirmed"
            continue
        new=price_from(x)
        # Replace ambiguous range-derived values with unknown.
        x["price"]=new
        if new and (not x.get("history") or x["history"][-1]["price"]!=new):
            x.setdefault("history",[]).append({"date":NOW.isoformat(),"price":new})
        candidates.append(x)
    candidates.sort(key=lambda x:(0 if x.get("price") and x["price"]<30000 else 1,0 if "356QB" in x.get("model","") else 1))
    attempts=0
    for x in candidates:
        if attempts>=24:
            break
        prev=x.get("photo_checked")
        if prev:
            try:
                if x.get("availability_checked") and NOW-dt.datetime.fromisoformat(prev)<dt.timedelta(hours=10):
                    continue
            except ValueError:
                pass
        attempts+=1
        x["photo_checked"]=NOW.isoformat()
        x["availability_checked"]=NOW.isoformat()
        x["availability"]="unconfirmed"
        url=x.get("url","")
        try:
            if url.startswith("http://"):
                url="https://"+url[7:]
            if not allowed(url):
                continue
            html=get(url,3_000_000)
            x["availability"]=listing_status(html,x)
            if x["availability"]=="unavailable":
                continue
            gallery=photos(html,url,x.get("model",""),x.get("title",""))
            if gallery:
                x["photos"]=gallery
                x["photo"]=gallery[0]
                x["photo_source"]="Seller page metadata; may contain stock images"
        except urllib.error.HTTPError as e:
            if e.code in (404,410):
                x["availability"]="unavailable"
        except Exception:
            continue
    PATH.write_text(json.dumps(d,indent=2))
    print("Individual leads:",len(candidates),"with seller previews:",sum(bool(x.get("photo")) for x in candidates),"pages attempted:",attempts)


# Independent, source-labelled evidence. Do not confuse financing or MSRP with asking price.
def labelled_price(text):
    text=re.split(r"(?im)^\s*(?:[#*]+\s*)?(?:Similar Units|Shop Similar|Related listings|Example vehicle|Example STK|USED DISCLAIMER|NEW DISCLAIMER|Down payment of)\b",text,maxsplit=1)[0]
    amount=r"\$\s*([0-9]{1,3}(?:,[0-9]{3})+|[0-9]{4,6})(?:\.\d{2})?(?![\d,])"
    for label in [r"(?:our|sale|sales|asking|internet|dealer|selling|now|cash)\s+price",r"(?<![\w])price",r"list\s+price"]:
        vals=set()
        for m in re.finditer(label+r"\s*[:,\-]?\s*"+amount,text,re.I):
            before=text[max(0,m.start()-32):m.start()]
            after=text[m.end():m.end()+15]
            if re.search(r"(?:MSRP|retail|original|list|regular|vehicle|estimated|monthly|example|finance|payment|starting)\s*$",before,re.I) or re.match(r"\s*(?:/mo|per month|monthly)",after,re.I):
                continue
            v=int(m.group(1).replace(",",""))
            if 5000<=v<=200000: vals.add(v)
        if vals: return next(iter(vals)) if len(vals)==1 else None
    return None

def exact_identity(x,text):
    year=re.search(r"\b(?:19|20)\d{2}\b",x.get("title",""))
    model=x.get("model","")
    if not year or model=="Discovery": return False
    tokens=model.lower().split()
    trim=tokens[-1]
    normalized=re.sub(r"[^a-z0-9]","",text.lower())
    return year.group() in text and trim in normalized and tokens[-2] in normalized

def visible_body(html):
    body=unescape(re.sub(r"<[^>]+>"," ",re.sub(r"<(?:script|style)\b[^>]*>.*?</(?:script|style)>"," ",html,flags=re.I|re.S)))
    return re.sub(r"\s+"," ",body)

def direct_evidence(html,x):
    p=Metadata(); p.feed(html)
    title=" ".join(p.page_title)
    trim=x.get("model","").split()[-1].lower()
    status=listing_status(html,x)
    if status=="unavailable": return status,None
    if not exact_identity(x,title): return "unconfirmed",None
    body=visible_body(html)
    m=re.search(re.escape(trim),body,re.I)
    segment=body[m.start():m.start()+3800] if m else ""
    segment=re.split(r"similar (?:units|rvs|inventory)|related listings|disclaimer|example vehicle",segment,flags=re.I)[0]
    if re.search(r"\b(?:sale pending|this (?:rv|unit|vehicle|listing) (?:has been sold|is sold|is no longer available)|sold out|SOLD!)\b",segment,re.I):
        return "unavailable",None
    price=labelled_price(segment)
    if price is None:
        values=set()
        for block in p.blocks:
            try: obj=json.loads(block)
            except (ValueError,TypeError): continue
            for n in nodes(obj):
                if not exact_identity(x,str(n.get("name",""))): continue
                offers=n.get("offers",[])
                for offer in offers if isinstance(offers,list) else [offers]:
                    if not isinstance(offer,dict) or offer.get("priceCurrency")!="USD": continue
                    try: v=int(float(str(offer.get("price","")).replace(",","")))
                    except (ValueError,TypeError,OverflowError): continue
                    if 5000<=v<=200000: values.add(v)
        if len(values)==1: price=values.pop()
    # A live, identifiable dealer offer is evidence of advertised availability, not guaranteed stock.
    if status=="unconfirmed" and price and re.search(r"\bstock\s*(?:#|number|no\.?)\s*[:#]?\s*[A-Z0-9-]+",segment,re.I) and re.search(r"\b(?:contact sales|request information|get (?:more )?info|make an offer|contact us|call (?:us|for details)|schedule (?:a )?(?:visit|tour)|get pre-qualified|send email|contact dealer|request a quote|request price)\b",body[:12000],re.I) and not re.search(r"\b(?:sale pending|sold out|no longer available|this (?:rv|unit|vehicle) (?:has been sold|is sold))\b",body[:12000],re.I):
        status="advertised_available"
    return status,price

def typed_images(html,url,x):
    p=Metadata();p.feed(html)
    if not exact_identity(x," ".join(p.page_title)): return {}
    trim=x["model"].split()[-1].lower()
    out={}
    for alt,src in p.images:
        if trim not in re.sub(r"[^a-z0-9]","",alt.lower()) and not re.search(r"unit_tech_drawing|floor[\s_-]*plan",src,re.I): continue
        if re.search(r"stock image|placeholder|logo",alt,re.I): continue
        u=urljoin(url,src)
        if urlsplit(u).scheme!="https" or not urlsplit(u).hostname: continue
        for kind,pattern in [("floorplan",r"floor[\s-]*plan|layout|tech(?:nical)? drawing"),("exterior",r"exterior|outside|front view|rear view"),("interior",r"interior|kitchen|living room|bedroom|bunkhouse|bathroom|dinette")]:
            if re.search(pattern,alt,re.I) or (kind=="floorplan" and re.search(r"unit_tech_drawing|floor[\s_-]*plan",src,re.I)): out.setdefault(kind,u)
    return out

def fresh(stamp,hours=48):
    try: return dt.timedelta(0)<=NOW-dt.datetime.fromisoformat(stamp)<=dt.timedelta(hours=hours)
    except (ValueError,TypeError): return False

def indexed_status(x):
    s=x.get("snippet","")
    if re.search(r"\b(?:sale pending|sold out|no longer available|this (?:rv|unit|vehicle|listing) (?:is sold|has been sold))\b",s,re.I): return "unavailable"
    if re.search(r"\b(?:in stock|available now|currently available|available for sale)\b",s,re.I): return "indexed_available"
    return "unconfirmed"

def layout_evidence(text):
    if re.search(r"\b(?:one|1|single)\s+(?:private\s+)?bedroom\b",text,re.I) and not re.search(r"\b(?:two|2)\s+(?:private\s+|separate\s+)?bedrooms\b",text,re.I):
        return {"status":"mismatch"}
    # Use only unit-specific description/specs, not related models or marketing.
    text=re.split(r"(?i)\b(?:standard features|similar units|similar rvs|related listings|disclaimer|ask the product expert)\b",text,maxsplit=1)[0]
    if re.search(r"\b(?:one|1|single)\s+(?:full\s+)?(?:bathroom|bath)\b|\b(?:one|1|single)\s+bedroom\b|\b(?:bath and a half|one and a half baths|1\.5 baths|half bath)\b|\b(?:no|without)\s+(?:washer|laundry)",text,re.I):
        # 'one full bath' can be the first of two; do not reject if explicit two full baths.
        if not re.search(r"\b(?:two|2)\s+full\s+bath|\b(?:second|2nd)\s+full\s+bath",text,re.I): return {"status":"mismatch"}
    full=bool(re.search(r"\b(?:two|2|dual)\s+full\s+bath|\b(?:second|2nd)\s+full\s+bath",text,re.I))
    bedrooms=bool(re.search(r"\b(?:two|2)\s+(?:private\s+|separate\s+)?bedrooms\b",text,re.I) or (re.search(r"\b(?:front|master|primary|private)\s+(?:master\s+)?(?:bedroom|suite)\b",text,re.I) and re.search(r"\b(?:private|rear|separate|second|2nd)\s+(?:private\s+)?(?:bunkhouse|bunk\s*room|bedroom|suite)\b",text,re.I)))
    laundry=bool(re.search(r"washer\s*(?:/|and|&|-)?\s*dryer\s*(?:available\s*[\|:]?\s*yes|prep|hookups?|connections?|ready)|(?:space\s+prepped|prep(?:ped)?|hookups?|space)\s+(?:for\s+)?(?:a\s+)?washer\s*(?:/|and|&|-)?\s*dryer",text,re.I))
    return {"status":"match" if full and bedrooms and laundry else "unknown","two_full_baths":full,"two_private_rooms":bedrooms,"laundry":laundry}

def rebuild():
    d=json.loads(PATH.read_text())
    candidates=[]
    for x in d["leads"].values():
        x["individual"]=individual(x)
        if not x["individual"]:
            x["availability"]="unavailable" if re.search(r"\bSOLD\b",x.get("title",""),re.I) else "unconfirmed"
            continue
        x["indexed_layout"]=layout_evidence(x.get("snippet",""))
        x["indexed_price"]=labelled_price(x.get("snippet",""))
        x["indexed_status"]=indexed_status(x)
        # Preserve prior source-checked prices separately; never promote a search snippet to verified.
        if x.get("price_evidence")!="seller_page" or not fresh(x.get("price_checked")):
            x["price"]=x["indexed_price"] if fresh(x.get("last_seen")) else None
            x["price_evidence"]="indexed" if x["price"] else "unknown"
        if x["indexed_status"]=="unavailable":
            x["availability"]="unavailable"
        elif not fresh(x.get("availability_checked")) or x.get("availability_evidence")!="seller_page":
            x["availability"]="unconfirmed"
        candidates.append(x)
    candidates.sort(key=lambda x:(not(0<(x.get("price") or 0)<30000), "356QB" not in x.get("model",""),x.get("availability_checked") or ""))
    attempts=0
    for x in candidates:
        if attempts>=36: break
        if x["indexed_status"]=="unavailable": continue
        if x.get("verification_attempt") and fresh(x["verification_attempt"],10): continue
        attempts+=1
        x["verification_attempt"]=NOW.isoformat()
        url=x.get("url","").replace("http://","https://",1) if x.get("url","").startswith("http://") else x.get("url","")
        try:
            if not allowed(url): continue
            html=get(url,3_000_000)
            status,price=direct_evidence(html,x)
            p=Metadata();p.feed(html)
            if exact_identity(x," ".join(p.page_title)):
                body=visible_body(html)
                match=re.search(r"\b(?:description|specifications)\b",body,re.I)
                # Specs and description often appear after gallery and price.
                section=body[match.start():match.start()+22000] if match else body[:22000]
                x["layout"]=layout_evidence(section)
                if x["layout"]["status"]=="unknown" and x.get("indexed_layout",{}).get("status")=="match":
                    x["layout"]=layout_evidence(body[:26000])
                x["layout_source"]=x["url"]
            x.update(availability=status,availability_checked=NOW.isoformat(),availability_evidence="seller_page")
            if status=="unavailable": continue
            if price:
                x.update(price=price,price_checked=NOW.isoformat(),price_evidence="seller_page")
                history=x.setdefault("verified_history",[])
                if not history or history[-1]["price"]!=price:
                    history.append({"date":NOW.isoformat(),"price":price})
            else:
                x.update(price=x.get("indexed_price") if fresh(x.get("last_seen")) else None,price_evidence="indexed" if x.get("indexed_price") and fresh(x.get("last_seen")) else "unknown")
            gallery=photos(html,url,x.get("model",""),x.get("title",""))
            if gallery: x.update(photos=gallery,photo=gallery[0],photo_source="Seller page metadata; may contain stock images")
            typed=typed_images(html,url,x)
            if typed: x.setdefault("typed_photos",{}).update(typed)
        except urllib.error.HTTPError as e:
            if e.code in (404,410): x.update(availability="unavailable",availability_checked=NOW.isoformat(),availability_evidence="seller_page")
        except Exception as e: print("Verification:",type(e).__name__)
    PATH.write_text(json.dumps(d,indent=2))
    print("Individual leads:",len(candidates),"seller checks attempted:",attempts,"seller-priced:",sum(x.get("price_evidence")=="seller_page" for x in candidates))

def self_test():
    assert labelled_price("Stock Number, 369533. MSRP, $38,999. Price, $34,999.") == 34999
    assert labelled_price("MSRP $38,999. Price: $34,999.") == 34999
    assert labelled_price("MSRP $38,999. Sale Price $29,999. $399/mo") == 29999
    assert labelled_price("Sale Price $29,999. Sale Price $31,999.") is None
    assert labelled_price("MSRP $38,999. Estimated payment $599/mo.") is None
    assert indexed_status({"snippet":"Sale pending. In stock"})=="unavailable"
    assert exact_identity({"title":"Used 2022 Forest River Salem Hemisphere 356QB","model":"Salem Hemisphere 356QB"},"2022 Salem Hemisphere 356QB interior")
    assert not exact_identity({"title":"Used 2022 Forest River Salem Hemisphere 356QB","model":"Salem Hemisphere 356QB"},"2023 Salem Hemisphere 356QB interior")
if __name__=="__main__":
    assert layout_evidence("Two full baths, front master bedroom, rear private bunkhouse, washer/dryer prep")["status"]=="match"
    assert layout_evidence("One bedroom, one bathroom")["status"]=="mismatch"
    self_test()
    rebuild()
