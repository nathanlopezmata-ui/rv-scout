"""Two-page Firecrawl photo diagnosis. No production writes."""
import hashlib,io,json,os,re,time
from pathlib import Path
from urllib.parse import urljoin,urlsplit
from urllib.request import Request
from urllib.error import HTTPError
from PIL import Image
from bs4 import BeautifulSoup
import research_full as q
import benchmark_firecrawl as pilot
from enrich import Metadata,nodes,image_values

TARGETS=(q.SEEDS[0],q.SEEDS[2])
IMG=re.compile(r"(?i)\.(?:jpe?g|png|webp|avif)(?:[?#].*)?$")
REJECT=re.compile(r"logo|placeholder|no[-_]?image|favicon|sprite|banner|spacer|/white\.gif|/blank\.gif|/sold",re.I)
def image_urls(value,base):
    for v in value if isinstance(value,list) else [value]:
        if not isinstance(v,str):continue
        # srcset and embedded URL attributes; only image paths, never scripts.
        for token in re.split(r"\s+|,(?=\s*(?:https?:|//|/))",v.strip()):
            token=token.strip("'\",")
            if not token or not IMG.search(token):continue
            if not token.startswith(("https://","//","/")):continue
            u=urljoin(base,token)
            if urlsplit(u).scheme=="https" and not REJECT.search(urlsplit(u).path):yield u

def collect(x,raw,html,stock):
    candidates={};diag=[]
    def add(u,alt,how):
        candidates.setdefault(u,{"url":u,"alt":alt,"scope":how,"source":x["url"]})
    for item in pilot.collect(x,raw,html,stock):
        add(item["url"],item["alt"],"prior parser")
    soup=BeautifulSoup(html,"html.parser")
    def exact(label):
        return q.identity(x,label) and q.stock_from(label)==stock
    for tag in soup.find_all(["img","a","source"]):
        label=" ".join(str(tag.get(k,"")) for k in ("alt","title","aria-label","data-alt","data-title","data-caption"))
        if not exact(label):continue
        # Only the matching element and its immediate anchor/picture wrapper.
        scoped=[tag]
        parent=tag.parent
        if parent and parent.name in ("a","picture"):
            scoped.append(parent)
            if parent.name=="picture":scoped+=parent.find_all("source",recursive=False)
        attrs=set()
        for node in scoped:
            for k,v in node.attrs.items():
                if k in ("class","id","style","alt","title","aria-label"):continue
                for u in image_urls(v,x["url"]):
                    attrs.add(k);add(u,label,"stock-bound attribute "+k)
        if len(diag)<40:diag.append({"label":label[:200],"attribute_names":sorted(tag.attrs.keys()),"image_attributes":sorted(attrs)})
    p=Metadata();p.feed(html)
    structured=[]
    for block in p.blocks:
        try:obj=json.loads(block)
        except (ValueError,TypeError):continue
        for n in nodes(obj):
            name=str(n.get("name",""))
            sku=str(n.get("sku") or n.get("productID") or n.get("mpn") or "").upper()
            if not q.identity(x,name) or sku!=stock:continue
            offers=n.get("offers",[])
            for o in offers if isinstance(offers,list) else [offers]:
                if isinstance(o,dict):
                    structured.append({"availability":str(o.get("availability","")).split("/")[-1],"price":o.get("price")})
            for v in image_values(n.get("image",[])):
                for u in image_urls(v,x["url"]):
                    add(u,name+" Stock #"+stock,"stock-bound structured image")
    return list(candidates.values())[:40],diag,structured

def diagnose_download(u,details,cache):
    if u in cache:return cache[u]
    out=None;current=u
    try:
        for i in range(4):
            if not q.safe(current):
                details[u]={"reason":"unsafe_or_unresolved_url"};return None
            if not q.allowed(current):
                details[u]={"reason":"robots_not_permitted_or_unavailable","host":urlsplit(current).hostname};return None
            try:
                req=Request(current,headers={"User-Agent":q.AGENT,"Accept":"image/*"})
                with q.OPENER.open(req,timeout=10) as res:
                    ct=res.headers.get("Content-Type","")
                    if not ct.lower().startswith("image/"):
                        details[u]={"reason":"not_image_content_type","type":ct};return None
                    data=res.read(8_000_001)
                break
            except HTTPError as e:
                if e.code in (301,302,303,307,308) and e.headers.get("Location") and i<3:
                    current=urljoin(current,e.headers["Location"]);continue
                details[u]={"reason":"http_"+str(e.code)};return None
        if len(data)>8_000_000:
            details[u]={"reason":"too_large"};return None
        with Image.open(io.BytesIO(data)) as im:
            w,h=im.size
            if w<300 or h<160 or w*h>25_000_000:
                details[u]={"reason":"image_dimensions","width":w,"height":h};return None
            im.verify()
        with Image.open(io.BytesIO(data)) as im:
            picture=im.convert("RGB");picture.thumbnail((768,768))
            pixels=list(picture.convert("L").resize((9,8)).getdata())
            bits=sum((pixels[i*9+j]>pixels[i*9+j+1])<<(i*8+j) for i in range(8) for j in range(8))
        out=(picture,hashlib.sha256(data).hexdigest(),bits)
        details[u]={"reason":"decoded","width":w,"height":h}
        return out
    except Exception as e:
        details[u]={"reason":type(e).__name__};return None
    finally:cache[u]=out

def main():
    key=os.environ.get("FIRECRAWL_API_KEY","")
    if not key:raise SystemExit("Firecrawl secret missing")
    report=[]
    out=Path("gallery-diagnostics.json")
    original=q.image_bytes
    try:
        for model,title,url in TARGETS:
            row={"title":title,"url":url};report.append(row)
            data,error=pilot.scrape(url,key)
            if error:row["error"]=error;continue
            raw=data.get("markdown") or "";html=data.get("rawHtml") or ""
            x={"model":model,"title":title,"url":url}
            parsed=q.listing_sections(x,raw,(data.get("metadata") or {}).get("title",""))
            if not parsed or pilot.sold_badge(raw,html):
                row["error"]="sold_or_identity_unresolved";continue
            row.update(price=parsed["price"],layout=parsed["layout"],availability=parsed["availability"])
            candidates,attrs,structured=collect(x,parsed["core"],html,parsed["stock"])
            row.update(candidate_count=len(candidates),matched_attributes=attrs,structured_offers=structured)
            # A directly identified structured offer is stronger evidence than a generic contact button.
            if parsed["availability"]!="unavailable":
                statuses={str(o["availability"]).lower() for o in structured}
                if statuses & {"soldout","outofstock","discontinued"}:row["availability"]="unavailable"
                elif statuses & {"instock","limitedavailability"}:row["availability"]="advertised_available"
            details={};cache={}
            q.REVIEWED={}
            q.image_bytes=lambda u:diagnose_download(u,details,cache)
            row["gallery"]=q.gallery(x,candidates)
            row["downloads"]=[{"url":u,**v} for u,v in details.items()]
            print(json.dumps({"title":title,"price":row["price"],"availability":row["availability"],"candidates":len(candidates),"gallery_categories":list(row["gallery"]),"download_reasons":{k:sum(v["reason"]==k for v in details.values()) for k in {v["reason"] for v in details.values()}}}),flush=True)
            out.write_text(json.dumps(report,indent=2))
            time.sleep(6.2)
    finally:
        q.image_bytes=original;out.write_text(json.dumps(report,indent=2))
    # Diagnose photo recovery separately from inventory availability; never release from this workflow.
    if not any(set(x.get("gallery",{}))==set(q.KINDS) for x in report):
        raise SystemExit("No complete gallery yet. Diagnostic report retained.")
if __name__=="__main__":main()

def product_photos(x,html,stock):
    """Use only images on the unique, URL/stock-bound product itself."""
    from evidence_pipeline import exact_product
    match=exact_product(x,html,stock)
    if not match:return []
    _,node=match
    result={}
    images=node.get("image") or []
    for img in images if isinstance(images,list) else [images]:
        caption=str(img.get("caption") or img.get("name") or "") if isinstance(img,dict) else ""
        if q.stock_from(caption) and q.stock_from(caption)!=match[0]:continue
        if re.search(r"\b20\d\d\b",caption) and not q.identity(x,caption):continue
        if re.search(r"\b\d{2,4}[A-Z]{2,8}\b",caption) and not q.identity(x,caption):continue
        for value in image_values(img):
            for u in image_urls(value,x["url"]):
                result[u]={"url":u,"source":x["url"],"scope":"exact product","alt":caption}
    return list(result.values())[:30]

def bound_photos(x,candidates,html,stock):
    """Stock-free exact-year labels can only supply references."""
    by_url={}
    for c in candidates:
        label=c.get("alt","")
        if not q.identity(x,label) or len(set(re.findall(r"\b20\d\d\b",label)))!=1:continue
        other=q.stock_from(label)
        if other and stock and other!=stock:continue
        by_url[c["url"]]={**c,"reference_only":not stock or other!=stock}
    for c in product_photos(x,html,stock):
        by_url[c["url"]]=c
    return list(by_url.values())

def reference_photos(x,src,data):
    title=(data.get("metadata") or {}).get("title") or ""
    if not q.identity(x,title) or len(set(re.findall(r"\b20\d\d\b",title)))!=1:return []
    ref={**x,"url":src,"title":title}
    raw=data.get("markdown") or ""
    html=data.get("rawHtml") or ""
    photos,_,_=collect(ref,raw,html,"")
    return bound_photos(ref,photos,html,"")
