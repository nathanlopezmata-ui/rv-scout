"""Publish only complete RV offers with current seller evidence and loadable sourced images."""
import hashlib
import io
import json
import re
import urllib.request
from urllib.parse import urlsplit, urljoin
from PIL import Image
from enrich import PATH, NOW, Metadata, get, allowed, safe, OPENER, AGENT, fresh, exact_identity, typed_images

KINDS=("floorplan","exterior","interior")
MAX_BYTES=8_000_000
Image.MAX_IMAGE_PIXELS=25_000_000

# Previously researched model references are candidates, not automatically approved.
REFERENCES={
 "2022|Salem Hemisphere 356QB":{
 "floorplan":("https://assets-cdn.interactcp.com/interactrv/unit_tech_drawing/unit_tech_drawing_202209130244296216510191.png?modified=0428202519374618","https://www.bluecompassrv.com/product/used-2022-forest-river-rv-salem-hemisphere-356qb-3321637-5"),
 "exterior":("https://images.squarespace-cdn.com/content/v1/694af445fa52f77eebe580ab/1767763019440-EX8NLCRLEGC4MCDSUAF0/TFRV02-2022%2BSalem%2BHemisphere%2B356QB-1.jpg","https://www.teshuafarmsrvs.com/rentals/2022-salem-hemisphere-356qb"),
 "interior":("https://images.squarespace-cdn.com/content/v1/694af445fa52f77eebe580ab/1767743289276-10NJ5CMQ0OP7EHPASLZL/TFRV02-2022%2BSalem%2BHemisphere%2B356QB-7.JPG","https://www.teshuafarmsrvs.com/rentals/2022-salem-hemisphere-356qb")},
 "2017|Forest River Sierra 381RBOK":{
 "floorplan":("https://assets-cdn.interactcp.com/interactrv/unit_tech_drawing/unit_tech_drawing_201706270911576158452617.jpg?modified=0428202519374618","https://www.hilltopcamper.com/product/used-2017-forest-river-rv-sierra-381rbok-3780478-5"),
 "exterior":("https://d1gn2w3at35yty.cloudfront.net/media/unit_media/11706836/141.jpg","https://berrylandcampers.com/trailers/fifth-wheel/forest-river/forest-river/sierra/N044424/overview"),
 "interior":("https://assets-cdn.interactcp.com/interactrv/images/unit_photo_20160708063307440199371.JPG","https://www.hilltopcamper.com/product/used-2017-forest-river-rv-sierra-381rbok-3780478-5")}
}
PAGES={}
IMAGES={}
def page(url):
    if url not in PAGES:
        try:
            PAGES[url]=get(url,3_000_000) if allowed(url) else ""
        except Exception:
            PAGES[url]=""
    return PAGES[url]

def normalized_url(url):
    p=urlsplit(url)
    return (p.hostname,p.path)

def corroborated(x,url,source,kind):
    """Require a model-identifiable source page that actually references the image."""
    html=page(source)
    if not html: return False
    p=Metadata();p.feed(html)
    if not exact_identity(x," ".join(p.page_title)): return False
    target=normalized_url(url)
    typed=typed_images(html,source,x)
    if kind in typed and normalized_url(typed[kind])==target: return True
    # For pre-researched references, require an actual matching image URL on its source.
    return any(normalized_url(urljoin(source,src))==target for _,src in p.images)

def validate_image(url):
    if url in IMAGES: return IMAGES[url]
    result=None
    try:
        if not safe(url) or not allowed(url): return None
        if re.search(r"logo|placeholder|no[-_]?image|default[-_]?image|favicon|sprite|banner|spacer",urlsplit(url).path,re.I): return None
        req=urllib.request.Request(url,headers={"User-Agent":AGENT,"Accept":"image/avif,image/webp,image/png,image/jpeg,image/*"})
        with OPENER.open(req,timeout=10) as response:
            if not response.headers.get("Content-Type","").lower().startswith("image/"): return None
            raw=response.read(MAX_BYTES+1)
        if len(raw)>MAX_BYTES: return None
        with Image.open(io.BytesIO(raw)) as im:
            width,height=im.size
            if width<300 or height<160: return None
            im.verify()
        with Image.open(io.BytesIO(raw)) as im:
            im.load()
            # A low-resolution perceptual fingerprint also catches the same image at different sizes.
            pixels=im.convert("L").resize((9,8))
            values=list(pixels.getdata())
            bits=sum((values[i*9+j]>values[i*9+j+1])<<(i*8+j) for i in range(8) for j in range(8))
        result={"width":width,"height":height,"sha256":hashlib.sha256(raw).hexdigest(),"fingerprint":format(bits,"016x")}
    except Exception:
        pass
    finally:
        IMAGES[url]=result
    return result

def current_price(x):
    v=x.get("price")
    return isinstance(v,(int,float)) and not isinstance(v,bool) and 5000<=v<=200000 and x.get("price_evidence")=="seller_page" and fresh(x.get("price_checked"))

def availability(x):
    return x.get("availability")=="advertised_available" and x.get("availability_evidence")=="seller_page" and fresh(x.get("availability_checked"))

def eligible(x):
    return x.get("individual") is True and current_price(x) and x.get("layout",{}).get("status")=="match" and x.get("availability")!="unavailable" and x.get("indexed_status")!="unavailable" and not re.search(r"generalrv\.com/.*-369533(?:[/?#]|$)",x.get("url",""),re.I)

def build_gallery(x,catalog):
    yr=re.search(r"\b(?:19|20)\d{2}\b",x.get("title",""))
    if not yr: return {}
    identity=yr.group()+"|"+x["model"]
    result={}
    for kind in KINDS:
        options=[]
        seller=x.get("typed_photos",{}).get(kind)
        if seller: options.append((seller,x["url"],"seller",False))
        ref=REFERENCES.get(identity,{}).get(kind)
        if ref: options.append((*ref,"reference",True))
        indexed=catalog.get(identity,{}).get(kind,{})
        # Search-generated descriptions alone cannot prove identity or photo category.
        if indexed.get("url") and indexed.get("source") and indexed["source"]!=indexed["url"]:
            options.append((indexed["url"],indexed["source"],"reference",False))
        # Search for photos on pages identifying this exact model and year.
        entry=catalog.get(identity,{})
        for source in list(dict.fromkeys([x["url"]]+entry.get("source_pages",[])))[:6]:
            html=page(source)
            if not html: continue
            p=Metadata();p.feed(html)
            if not exact_identity(x," ".join(p.page_title)): continue
            typed=typed_images(html,source,x)
            origin="seller" if source==x["url"] else "reference"
            if typed.get(kind): options.append((typed[kind],source,origin,False))
            # A search description must agree with the model/year and the image
            # must appear on an independently identifiable model page.
            for hit in entry.get("image_candidates",{}).get(kind,[])[:6]:
                u=hit.get("url","")
                if not exact_identity(x,hit.get("description","")): continue
                if any(normalized_url(urljoin(source,src))==normalized_url(u) for _,src in p.images):
                    options.append((u,source,origin,True))
        for url,source,origin,reviewed in options:
            if not isinstance(url,str) or not isinstance(source,str): continue
            if reviewed:
                if not corroborated(x,url,source,kind): continue
            elif origin=="seller":
                html=page(source)
                # Reclassify using current seller markup; never trust a stale typed image.
                if not html or typed_images(html,source,x).get(kind)!=url: continue
            else:
                html=page(source)
                if not html or typed_images(html,source,x).get(kind)!=url: continue
            details=validate_image(url)
            if not details: continue
            if any(details["sha256"]==v["sha256"] or (int(details["fingerprint"],16)^int(v["fingerprint"],16)).bit_count()<=5 for v in result.values()): continue
            result[kind]={"url":url,"source":source,"origin":origin,"checked":NOW.isoformat(),**details}
            break
    return result

def main():
    d=json.loads(PATH.read_text())
    ready=0
    counts={"missing_current_price":0,"missing_layout":0,"missing_images":0,"complete":0}
    catalog=d.get("reference_catalog",{})
    for x in d["leads"].values():
        x.pop("verified_gallery",None)
        x["publish_ready"]=False
        if not x.get("individual") or x.get("availability")=="unavailable": continue
        if not current_price(x):
            counts["missing_current_price"]+=1;continue
        if not eligible(x):
            counts["missing_layout"]+=1;continue
        gallery=build_gallery(x,catalog)
        if not all(k in gallery for k in KINDS):
            counts["missing_images"]+=1;continue
        x["verified_gallery"]=gallery
        x["publish_ready"]=True
        counts["complete"]+=1
        if availability(x): ready+=1
    d["quality_gate"]={"checked":NOW.isoformat(),"confirmed_complete":ready,**counts}
    PATH.write_text(json.dumps(d,indent=2))
    print("Publication checks:",json.dumps(d["quality_gate"]))

if __name__=="__main__":
    assert not current_price({"price":29999,"price_evidence":"indexed"})
    assert not eligible({"individual":True,"price":29999,"price_evidence":"seller_page","price_checked":NOW.isoformat(),"layout":{"status":"unknown"}})
    assert not eligible({"individual":True,"price":29999,"price_evidence":"seller_page","price_checked":NOW.isoformat(),"layout":{"status":"match"},"availability":"unavailable"})
    main()
