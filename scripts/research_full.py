"""Source-first RV research: full-page evidence, independent photo classification, and conservative publication."""
import datetime as dt
import hashlib
import io
import json
import math
import os
import re
import urllib.request
from pathlib import Path
from html.parser import HTMLParser
from urllib.parse import urlsplit, urljoin
from PIL import Image
from enrich import PATH, NOW, AGENT, OPENER, safe, allowed, get, Metadata, fresh, individual

STAMP=NOW.isoformat()
MONTH=NOW.strftime("%Y-%m")
KINDS=("floorplan","exterior","interior")
SEEDS=[
 ("Forest River Sierra 381RBOK","Used 2017 Forest River RV Sierra 381RBOK | Brainerd, MN | #20114A","https://www.hilltopcamper.com/product/used-2017-forest-river-rv-sierra-381rbok-3780478-5"),
 ("Forest River Sierra 381RBOK","Used 2017 Forest River RV Sierra 381RBOK | Clinton, MO | #E325","https://www.showmerv.com/product/used-2017-forest-river-rv-sierra-381rbok-3810653-5"),
 ("Wildwood Heritage Glen 356QB","Used 2020 Forest River RV Wildwood Heritage Glen 356QB | Moose Lake, MN | #03103","https://www.oaklakerv.com/product/used-2020-forest-river-rv-wildwood-heritage-glen-356qb-3532501-5"),
 ("Wildwood Heritage Glen 356QB","Used 2016 Forest River RV Wildwood Heritage Glen 356QB | Colbert, OK | #C9946","https://www.rvstation.com/product/used-2016-forest-river-rv-wildwood-heritage-glen-356qb-3771951-5"),
 ("Wildwood Heritage Glen 356QB","Used 2015 Forest River Wildwood Heritage Glen 356QB | Huber Heights, OH | #2756786C","https://rv.campingworld.com/rv/2015-forest-river-wildwood-heritage-glen-356qb-2756786c-huber-heights-oh")]
SEED_URLS={u for _,_,u in SEEDS}
# Model-year-specific images previously visually reviewed from identified source pages.
# They are reference images, never representations of the unit's condition.
REVIEWED={
 "2017|Forest River Sierra 381RBOK":{
 "floorplan":("https://assets-cdn.interactcp.com/interactrv/unit_tech_drawing/unit_tech_drawing_201706270911576158452617.jpg?modified=0428202519374618",SEEDS[0][2]),
 "exterior":("https://d1gn2w3at35yty.cloudfront.net/media/unit_media/11706836/141.jpg","https://berrylandcampers.com/trailers/fifth-wheel/forest-river/forest-river/sierra/N044424/overview"),
 "interior":("https://assets-cdn.interactcp.com/interactrv/images/unit_photo_20160708063307440199371.JPG",SEEDS[0][2])},
 "2020|Wildwood Heritage Glen 356QB":{
 "floorplan":("https://assets-cdn.interactcp.com/interactrv/unit_tech_drawing/unit_tech_drawing_20200109044853627389426.jpg?modified=0428202519374618",SEEDS[2][2])},
 "2016|Wildwood Heritage Glen 356QB":{
 "floorplan":("https://assets-cdn.interactcp.com/interactrv/unit_tech_drawing/mod70803.jpg?modified=0428202519374618",SEEDS[3][2])}
}

def norm(s):
    return re.sub(r"[^a-z0-9]","",str(s).lower())

def identity(x,text):
    year=re.search(r"\b(?:19|20)\d{2}\b",x.get("title",""))
    tokens=[t for t in x.get("model","").lower().split() if t not in ("forest","river","rv")]
    if not year or not tokens or tokens==["discovery"]: return False
    return bool(re.search(r"\b"+year.group()+r"\b",text)) and all(
        re.search(r"(?<![a-z0-9])"+r"[ -]*".join(re.findall(r"[a-z]+|[0-9]+",t))+r"(?![a-z0-9])",text,re.I)
        for t in tokens)

def stock_from(text):
    m=re.search(r"\b(?:stock|stk)\s*(?:#|number|no\.?|:)\s*[:,#|]?\s*([A-Z0-9-]{3,20})\b",text,re.I)
    return m.group(1).upper() if m else ""

def expected_stock(x):
    m=re.search(r"#\s*([A-Z0-9-]{3,20})\b",x.get("title",""),re.I)
    return m.group(1).upper() if m else ""

def clean(s):
    s=re.sub(r"!\[[^\]]*\]\([^\n)]*\)"," ",s)
    s=re.sub(r"\[([^\]]+)\]\([^\n)]*\)",r"\1",s)
    return re.sub(r"[\u00a0\t]+"," ",s).replace("**","").replace("__","")

def offer_price(s):
    """Use explicit asking-price hierarchy; never MSRP, payment or savings."""
    s=clean(s)
    money=r"\$\s*([0-9]{1,3}(?:,[0-9]{3})+|[0-9]{4,6})(?:\.00)?(?![\d,]|\.\d)"
    for label in [r"(?:our|dealer|special|sale|sales|asking|selling|internet|cash|current|listing)\s+price|clear\s*price",
                  r"(?<![\w])price",r"list\s+price"]:
        values={}
        for m in re.finditer(r"(?i)(?:"+label+r")\s*[:,|\-]?\s*"+money,s):
            before=s[max(0,m.start()-35):m.start()]
            after=s[m.end():m.end()+48]
            if re.search(r"(?i)\b(?:member(?:s only)?|conditional|employee|loyalty)\s*$",before):continue
            if re.match(r"(?i)\s*(?:with (?:approved |dealer )?financing|members only|after (?:down payment|trade-in))",after):continue
            if re.search(r"(?i)(?:MSRP|retail|original|regular|vehicle|list|member|members only|wholesale|invoice|estimated|monthly|example|finance|payment|starting|compare)\s*$",before): continue
            if re.match(r"(?i)\s*(?:/mo|per month|monthly)",after): continue
            v=int(m.group(1).replace(",",""))
            if 5000<=v<=200000: values[v]=m.group(0).strip()
        if values:
            if len(values)!=1:return None,"Conflicting visible asking prices"
            return next(iter(values.items()))
    # Camping World labels the actual displayed price by a nearby Make An Offer control.
    m=re.search(r"(?im)^\s*"+money+r"\s*\n(?:\s*\n)*\s*(?:Make An Offer|Check Availability)\b",s)
    if m:
        v=int(m.group(1).replace(",",""))
        if 5000<=v<=200000:return v,m.group(0).strip()[:160]
    return None,None

def layout(s):
    s=clean(s)
    s=re.sub(r"(?i)\bW\s*[/&]\s*D\b","washer/dryer",s)
    if re.search(r"\b(?:one|single|1)\s+(?:private\s+)?bedroom\b|\b(?:bath and a half|1\.5 baths|half bathroom)\b|\b(?:no|without)\s+(?:washer|laundry)\b",s,re.I):
        return {"status":"mismatch"}
    if re.search(r"(?i)\b(?:washer\s*[/&-]\s*dryer|laundry)\s*(?:prep|available|hookups?)?\s*[:|]\s*(?:no|false|optional)\b|\b(?:1\.5|one and a half)\s+bath|\bhalf bath\b|\b(?:number of\s+)?full\s+bath(?:room)?s?\s*[:|]\s*1\b|\b(?:number of\s+)?bedrooms?\s*[:|]\s*1\b",s):
        return {"status":"mismatch"}
    s=re.sub(r"(?i)\b(?:number of )?full bath(?:room)?s?\s*[:|]\s*2\b","two full baths",s)
    s=re.sub(r"(?i)washer\s*[/&-]\s*dryer\s+prep\s*[:|]\s*yes\b","washer/dryer prep",s)
    bath=re.search(r"\b(?:two|2|dual)\s+full\s+bath(?:room)?s?\b|\b(?:second|2nd)\s+full\s+bath(?:room)?\b",s,re.I)
    bedroom=re.search(r"\b(?:front|master|primary)\s+(?:private\s+)?(?:master\s+)?(?:bedroom|suite)\b|\b(?:two|2)\s+(?:private\s+|separate\s+)?bedrooms\b",s,re.I)
    bunk=re.search(r"\bprivate(?:\s*,?\s*(?:walk[- ]through|rear|separate))*\s+(?:bunk\s*house|bunk\s*room)\b|\b(?:rear|separate|second|2nd)\s+(?:private\s+)?(?:bedroom|suite)\b|\b(?:two|2)\s+(?:private\s+|separate\s+)?bedrooms\b",s,re.I)
    laundry=re.search(r"\bwasher\s*(?:/|and|&|-)?\s*dryer\s*(?:available\s*[\|:]?\s*yes|prep(?:ped)?|hookups?|connections?|ready|combo|installed)|\b(?:prepped|prep|hookups?)\s+(?:for\s+)?(?:a\s+)?washer\s*(?:/|and|&|-)?\s*dryer",s,re.I)
    return {"status":"match" if all((bath,bedroom,bunk,laundry)) else "unknown",
            "two_full_baths":bool(bath),"two_private_rooms":bool(bedroom and bunk),"laundry":bool(laundry),
            "evidence":[m.group(0) for m in (bath,bedroom,bunk,laundry) if m]}

def listing_sections(x,raw,title_hint=""):
    """Require a specific used unit title and stock identifier, not an inventory page."""
    t=raw.replace("\r","")
    headings=[m for m in re.finditer(r"(?m)^#{1,4}\s+([^\n]+)",t) if identity(x,m.group(1)) and re.search(r"\b(?:used|pre[- ]owned)\b",m.group(1),re.I)]
    if not headings and not (title_hint and identity(x,title_hint) and re.search(r"\b(?:used|pre[- ]owned)\b",title_hint,re.I)): return None
    start=headings[0].start() if headings else 0
    core=t[start:start+100000]
    if not core: return None
    core=re.split(r"(?im)^\s*(?:#{1,6}\s*)?(?:similar (?:rvs|units|listings)|shop similar|related (?:listings|units)|you might also be interested|recommended units|you may also like|other inventory)\b",core,maxsplit=1)[0]
    # Stock identifier occurs close to the listing title on a dealer offer.
    stock=stock_from(clean(core[:14000])) or (stock_from(title_hint) if title_hint else "")
    expected=expected_stock(x)
    if not stock or (expected and stock!=expected):return None
    sections=list(re.finditer(r"(?im)^\s*#{1,6}\s*(?:specifications|features & specs|description|listing description)\s*$",core))
    layout_parts=[]
    for m in sections:
        part=core[m.end():]
        part=re.split(r"(?im)^\s*#{1,6}\s*(?:features(?! & specs)|standard features|reviews|similar rvs|related listings|disclaimer|location details|good to go)\b",part,maxsplit=1)[0]
        layout_parts.append(part[:18000])
    layout_text="\n".join(layout_parts) if layout_parts else core[:20000]
    # 'Ask the Product Expert' is only a separate help section, not a layout boundary.
    offer=core[:sections[0].start()] if sections else core[:18000]
    offer=re.split(r"(?im)^\s*#{1,6}\s*(?:ask the product expert|calculate your payment)\b",offer,maxsplit=1)[0]
    sold=bool(re.search(r"(?im)^\s*(?:[#>* -]+\s*)?(?:sold[!. ]*|sale pending|pending sale|status\s*:\s*sold|no longer available)\s*$|\bthis (?:rv|unit|vehicle|listing) (?:is sold|has been sold|is no longer available)\b",clean(offer))) or bool(re.search(r"(?i)\b(?:sale pending|pending sale|sold out|not available|out of stock|no longer available|status\s*[:|]\s*(?:sold|pending))\b",clean(offer)+" "+title_hint))
    explicit=bool(re.search(r"\b(?:in stock|available now|currently available|status\s*:\s*available)\b",clean(offer)+" "+title_hint,re.I))
    if re.search(r"(?i)\b(?:if|when|not|check if|verify|confirm)\s+(?:this (?:unit|rv) is )?(?:in stock|available now|currently available)\b",clean(offer)):
        explicit=False
    price,evidence=offer_price(offer)
    # A few dealers place the actual asking price after specifications.
    if price is None and not evidence:
        price,evidence=offer_price(re.split(r"(?im)^\s*#{1,6}\s*(?:shop similar|disclaimer|our policies)\b",core,maxsplit=1)[0][:35000])
    return {"stock":stock,"price":price,"price_quote":evidence,"layout":layout(layout_text),
            "availability":"unavailable" if sold else "advertised_available" if explicit else "unconfirmed",
            "core":core,"offer":offer}

def extract_batch(d,urls):
    """Reserve at most one credit per URL, then use Tavily's published basic extraction pricing."""
    key=os.environ.get("TAVILY_API_KEY")
    if not key or not urls:return {}
    # Basic extract is billed 1 credit per 5 successful pages; round up conservatively per request.
    reserve=math.ceil(len(urls)/5)
    # Provider usage includes production and staging. Fail closed if unavailable.
    from quota import check
    try:
        provider_used,provider_limit=check("tavily",reserve)
    except (RuntimeError, ValueError, KeyError, OSError, TimeoutError) as exc:
        print("Full-page extract skipped: quota unverified or exhausted",type(exc).__name__)
        return {}
    credits=d.setdefault("credits",{})
    current=max(int(credits.get(MONTH,0)),provider_used)
    if current+reserve>min(900,provider_limit):return {}
    credits[MONTH]=current+reserve
    PATH.write_text(json.dumps(d,indent=2))
    req=urllib.request.Request("https://api.tavily.com/extract",data=json.dumps({"urls":urls,"extract_depth":"basic","include_images":True,"format":"markdown"}).encode(),headers={"Authorization":"Bearer "+key,"Content-Type":"application/json"})
    try:
        with urllib.request.urlopen(req,timeout=65) as response: payload=json.load(response)
        return {q.get("url"):q for q in payload.get("results",[]) if q.get("url") in urls}
    except Exception as e:
        print("Full-page extract failed:",type(e).__name__)
        return {}

class GalleryHTML(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.items=[];self.anchor=""
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        if tag=="a":self.anchor=a.get("href","")
        if tag!="img":return
        alt=a.get("alt","") or a.get("title","")
        for name in ("data-src","data-original","data-lazy","data-lazyload","data-large","data-full","data-zoom-image","data-image","data-full-src","src","srcset","data-srcset"):
            value=a.get(name,"")
            if value:
                for item in value.split(",") if "srcset" in name else [value]:
                    u=item.strip().split(" ")[0]
                    if u:self.items.append((alt,u))
        if self.anchor and re.search(r"\.(?:jpe?g|png|webp|avif)(?:[?#]|$)",self.anchor,re.I):self.items.append((alt,self.anchor))
    def handle_endtag(self,tag):
        if tag=="a":self.anchor=""

def source_images(x,raw,stock,returned,source=None):
    """Keep listing-bound alt text or images inside its own gallery, not site-wide images."""
    out={}
    source=source or x["url"]
    def add(url,alt,scope):
        if not isinstance(url,str):return
        url=urljoin(source,url)
        if urlsplit(url).scheme!="https" or not urlsplit(url).hostname:return
        if re.search(r"logo|placeholder|no[-_]?image|default[-_]?image|favicon|sprite|banner|spacer|icon|/white\.gif|/blank\.gif",urlsplit(url).path,re.I):return
        if scope=="numbered" and not identity(x,alt):return
        other=stock_from(alt)
        if other and stock and other!=stock:return
        out.setdefault(url,{"url":url,"alt":alt,"scope":scope,"source":source})
    for m in re.finditer(r"!\[([^\]]*)\]\((https?://[^)\s]+)(?:\s+[^)]*)?\)",raw):
        alt,u=m.groups()
        if identity(x,alt):add(u,alt,"numbered")

    # Exact listing HTML can expose galleries omitted by Markdown conversion.
    try:
        if allowed(source):
            html=get(source,3_000_000)
            p=Metadata();p.feed(html)
            if identity(x," ".join(p.page_title)):
                g=GalleryHTML();g.feed(html)
                for alt,u in g.items+p.images:
                    if identity(x,alt):add(u,alt,"numbered")

    except Exception:
        pass
    # Extract API images may lack captions. Only use those whose URL is present
    # in the identified unit's own offer/gallery segment, or a typed floor plan.
    for item in returned or []:
        u=item.get("url") if isinstance(item,dict) else item
        if isinstance(u,str) and u in raw and re.search(r"/(?:unit_photo|unit_tech_drawing|unit_media|rv-images|images/unit_photo)",u,re.I):
            add(u,"","unit_gallery")
    return list(out.values())[:28]

_MODEL=None
_IMAGE_CACHE={}
def image_bytes(url):
    if url in _IMAGE_CACHE:return _IMAGE_CACHE[url]
    answer=None
    try:
        if not safe(url) or not allowed(url):return None
        req=urllib.request.Request(url,headers={"User-Agent":AGENT,"Accept":"image/*"})
        with OPENER.open(req,timeout=9) as response:
            if not response.headers.get("Content-Type","").lower().startswith("image/"):return None
            raw=response.read(8_000_001)
        if len(raw)>8_000_000:return None
        with Image.open(io.BytesIO(raw)) as im:
            if im.width<300 or im.height<160 or im.width*im.height>25_000_000:return None
            im.verify()
        with Image.open(io.BytesIO(raw)) as im:
            picture=im.convert("RGB")
            picture.thumbnail((768,768))
            grayscale=list(picture.convert("L").resize((9,8)).getdata())
            bits=sum((grayscale[i*9+j]>grayscale[i*9+j+1])<<(i*8+j) for i in range(8) for j in range(8))
            answer=(picture,hashlib.sha256(raw).hexdigest(),bits)
    except Exception:
        pass
    finally:_IMAGE_CACHE[url]=answer
    return answer

LABELS={"floorplan":"an overhead RV floor plan diagram with drawn beds, walls and labels",
        "exterior":"a photograph of the outside of a fifth wheel or travel trailer RV, with the whole vehicle visible",
        "interior":"a photograph of the inside of an RV, showing the furnished living room, kitchen, bedroom or bathroom",
        "other":"a dealership logo, sales graphic, close-up of a mechanical part, vehicle badge, or unrelated image"}

def classify(pictures):
    global _MODEL
    if not pictures:return []
    try:
        import torch
        from transformers import CLIPModel,CLIPProcessor
        if _MODEL is None:
            name="openai/clip-vit-base-patch32"
            revision="bfc19449bc6f18c54292b85378cbccc3ad91a24e"
            _MODEL=(CLIPModel.from_pretrained(name,revision=revision,use_safetensors=True).eval(),CLIPProcessor.from_pretrained(name,revision=revision))
        model,processor=_MODEL
        with torch.inference_mode():
            inputs=processor(text=list(LABELS.values()),images=pictures,return_tensors="pt",padding=True)
            rows=model(**inputs).logits_per_image.softmax(dim=1).tolist()
        results=[]
        for scores in rows:
            ranked=sorted(enumerate(scores),key=lambda p:p[1],reverse=True)
            i,p=ranked[0]
            results.append((list(LABELS)[i],p) if p>=.62 and p-ranked[1][1]>=.18 else ("other",p))
        return results
    except Exception as e:
        print("Photo classifier unavailable:",type(e).__name__)
        return [("other",0)]*len(pictures)

def gallery(x,candidates,catalog=None):
    year=re.search(r"\b(?:19|20)\d{2}\b",x["title"])
    if not year:return {}
    identity_key=year.group()+"|"+x["model"]
    result={};fingerprints=[]
    def accept(kind,url,source,origin,method,blob,confidence=None):
        if kind not in KINDS or kind in result or not blob:return
        picture,digest,bits=blob
        if any(digest==old_digest or (bits^old_bits).bit_count()<=5 for old_digest,old_bits in fingerprints):return
        fingerprints.append((digest,bits))
        result[kind]={"url":url,"source":source,"origin":origin,"checked":STAMP,"sha256":digest,"classification":method}
        if confidence is not None:result[kind]["classification_confidence"]=round(confidence,3)
    # First use explicit category labels tied to the exact unit and verified bytes.
    unlabelled=[]
    for q in candidates:
        u,a=q["url"],q["alt"]
        src=q.get("source",x["url"]);origin="seller" if src==x["url"] and not q.get("reference_only") else "reference"
        kind="floorplan" if re.search(r"floor[\s_-]*plan|unit_tech_drawing",a+" "+u,re.I) else "interior" if re.search(r"interior|living.area|kitchen area|bedroom|bunkhouse|dinette",a,re.I) else "exterior" if re.search(r"exterior|campside|front view|rear view|\bbackside\b",a,re.I) else None
        if kind and kind not in result:accept(kind,u,src,origin,"explicit source label",image_bytes(u))
        elif not kind:unlabelled.append((u,src,origin))
    # Numbered photos are classified by image content, never assumed to be exterior/interior.
    for start in range(0,min(len(unlabelled),18),6):
        if all(k in result for k in KINDS):break
        valid=[(u,src,origin,image_bytes(u)) for u,src,origin in unlabelled[start:start+6]]
        valid=[(u,src,origin,v) for u,src,origin,v in valid if v]
        for (u,src,origin,v),(kind,score) in zip(valid,classify([v[0] for _,_,_,v in valid])):
            accept(kind,u,src,origin,"visual category model",v,score)
    # Same-year model references come from exact-identity pages, never the listing of another trim.
    if catalog and not all(k in result for k in KINDS):
        entry=catalog.get(identity_key,{})
        # Previously verified photos are model-year reference images, never unit condition.
        # Require byte identity and the original source before reusing classification.
        for kind,item in entry.get("verified_reference",{}).items():
            if kind in result or kind not in KINDS:continue
            if not item.get("source") or not item.get("url") or not item.get("classification"):continue
            blob=image_bytes(item["url"])
            if blob and blob[1]==item.get("sha256"):
                accept(kind,item["url"],item["source"],"reference",item["classification"],blob,item.get("classification_confidence"))
        for src in entry.get("source_pages",[])[:3] if not entry.get("managed_sources") else []:
            if src==x["url"]:continue
            extra=source_images(x,"","",[],source=src)
            if not extra:continue
            ref=gallery(x,extra,None)
            for kind,item in ref.items():
                if kind not in result:
                    accept(kind,item["url"],item["source"],"reference",item["classification"],image_bytes(item["url"]),item.get("classification_confidence"))
            if all(k in result for k in KINDS):break
    # Use previously reviewed exact-year examples only for missing categories.
    for kind,(u,source) in REVIEWED.get(identity_key,{}).items():
        if kind not in result:accept(kind,u,source,"reference","manually reviewed exact model/year",image_bytes(u))
    return result

def apply_evidence(x,parsed,method):
    x["full_page_checked"]=STAMP
    x["full_page_method"]=method
    x["stock_number"]=parsed["stock"]
    x["layout"]=parsed["layout"]
    x["layout_source"]=x["url"]
    direct_fresh=x.get("availability_evidence")=="seller_page" and fresh(x.get("availability_checked"),1)
    if not (direct_fresh and parsed["availability"]=="unconfirmed"):
        x["availability"]=parsed["availability"]
        x["availability_checked"]=STAMP
        x["availability_evidence"]="seller_page" if method=="direct" else "seller_page_extract"
    if parsed["availability"]=="unavailable":
        x["availability"]="unavailable"
        x["publish_ready"]=False
        return
    if str(parsed.get("price_quote") or "").startswith("Conflicting"):
        x.update(price=None,price_evidence="conflict",price_quote=parsed["price_quote"],publish_ready=False)
        return
    if parsed["price"]:
        if x.get("price_evidence")=="seller_page" and x.get("price_method") not in ("tavily_full_page","tavily_search_full") and fresh(x.get("price_checked"),1) and x.get("price")!=parsed["price"]:
            x["price_evidence"]="conflict";x["price_conflict"]=[x.get("price"),parsed["price"]];return
        x.update(price=parsed["price"],price_evidence="seller_page",price_method=method,price_checked=STAMP,price_quote=parsed["price_quote"])
        history=x.setdefault("verified_history",[])
        if not history or history[-1]["price"]!=x["price"]:
            history.append({"date":STAMP,"price":x["price"],"source":x["url"],"method":method})
    elif not (x.get("price_evidence")=="seller_page" and fresh(x.get("price_checked"),1)):
        x["price"]=None;x["price_evidence"]="unknown"

def main():
    d=json.loads(PATH.read_text())
    for model,title,url in SEEDS:
        x=d["leads"].setdefault(url,{"model":model,"title":title,"url":url,"snippet":"","history":[],"first_seen":STAMP,"last_seen":STAMP})
        x["individual"]=True
    candidates=[]
    for x in d["leads"].values():
        x["publish_ready"]=False
        if x.get("availability")=="unavailable" or x.get("indexed_status")=="unavailable" or "369533" in x.get("url",""):continue
        if x.get("model")=="Discovery" or not identity(x,x.get("title","")):continue
        if re.search(r"\b(?:rvs for sale|campers for sale|inventory|price range|floorplans|specifications|model info|values|forum)\b",x.get("title",""),re.I):continue
        if not re.search(r"\b(?:used|pre[- ]owned)\b",x.get("title","")+" "+x.get("snippet",""),re.I):continue
        candidates.append(x)
    candidates.sort(key=lambda x:(x["url"] not in SEED_URLS,not(0<(x.get("price") or 0)<=35000),x.get("full_page_checked",""),x.get("url","")))
    # 15 URLs / batch costs at most 3 reserved credits. Avoid repeatedly querying on code-only pushes.
    slot=NOW.strftime("%Y-%m-%d")+str(NOW.hour//12)
    targets=[x for x in candidates if not fresh(x.get("full_page_checked"),10)][:15]
    try:cached=json.loads(Path("/tmp/rv-scout-source-cache.json").read_text())
    except (OSError,ValueError):cached={}
    extracted={x["url"]:cached[x["url"]] for x in targets if x["url"] in cached}
    missing=[x["url"] for x in targets if x["url"] not in extracted or x["url"] in SEED_URLS]
    if d.get("full_extract_slot")!=slot or not d.get("full_extract_v1"):
        d["full_extract_slot"]=slot;d["full_extract_v1"]=True
        extracted.update(extract_batch(d,missing))
    counts={"sources_requested":len(targets),"sources_extracted":len(extracted),"price_and_layout":0,"missing_images":0,"complete":0,"confirmed_complete":0,"complete_under_budget":0}
    for x in candidates:
        data=extracted.get(x["url"])
        if data:
            raw=data.get("raw_content") or ""
            if not isinstance(raw,str):continue
            parsed=listing_sections(x,raw,data.get("title") or "")
            if parsed:
                x["individual"]=True
                # Never overwrite fresher direct seller evidence with an ambiguous extracted status.
                if x.get("availability")!="unavailable":
                    apply_evidence(x,parsed,data.get("method","tavily_full_page"))
                    if parsed["availability"]=="unavailable":continue
                    if parsed["price"] and parsed["layout"]["status"]=="match":
                        x["gallery_candidates"]=source_images(x,parsed["core"],parsed["stock"],data.get("images"))
        if x.get("availability")=="unavailable" or x.get("price_evidence")!="seller_page" or not fresh(x.get("price_checked")) or x.get("layout",{}).get("status")!="match":continue
        counts["price_and_layout"]+=1
        # Limit expensive visual work to within-budget offers, then a few near-budget ones.
        if not 0<x.get("price",0)<=35000:continue
        source=x.get("gallery_candidates",[])
        # Existing typed seller images remain useful if their exact source is checked.
        if not source:
            source=source_images(x,"",x.get("stock_number",""),[])
        g=gallery(x,source,d.get("reference_catalog",{}))
        if not all(k in g for k in KINDS):
            counts["missing_images"]+=1
            continue
        x["verified_gallery"]=g;x["publish_ready"]=True
        counts["complete"]+=1
        if x.get("price",0)<=35000:counts["complete_under_budget"]+=1
        if x.get("availability")=="advertised_available" and fresh(x.get("availability_checked")):counts["confirmed_complete"]+=1
    d["quality_gate"]={"checked":STAMP,**counts,"sources_unresolved":max(0,counts["sources_requested"]-counts["sources_extracted"]),"missing_current_price":sum(x.get("price_evidence")!="seller_page" for x in candidates)}
    PATH.write_text(json.dumps(d,indent=2))
    print("Full-page research report:",json.dumps(d["quality_gate"]))

if __name__=="__main__":
    main()
