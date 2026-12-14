"""Exercise actual dashboard JS with fixtures, then inspect the real staged inventory."""
import json, threading, io, functools, os
from datetime import datetime,timezone
from pathlib import Path
from http.server import ThreadingHTTPServer,SimpleHTTPRequestHandler
from PIL import Image
from playwright.sync_api import sync_playwright
from check_publication import check
STAMP=datetime.now(timezone.utc).isoformat()
def fixture(i,price=24000,available=True):
    url=f"https://example.com/listing/{i}"
    gallery={k:{"url":f"https://example.com/{i}/{k}.png","source":url,"origin":"seller","checked":STAMP,"classification":"fixture","sha256":str(n+1)*64} for n,k in enumerate(("floorplan","exterior","interior"))}
    return {"url":url,"title":f"Used 2017 Forest River Sierra 381RBOK #TEST{i}","model":"Forest River Sierra 381RBOK","snippet":"Fixture only","last_seen":STAMP,"first_seen":STAMP,"individual":True,"publish_ready":True,"layout":{"status":"match"},"price":price,"price_evidence":"seller_page","price_checked":STAMP,"availability":"advertised_available" if available else "unconfirmed","availability_evidence":"seller_page","availability_checked":STAMP,"verified_gallery":gallery}
def image():
    b=io.BytesIO();Image.new("RGB",(480,300),(100,150,200)).save(b,"PNG");return b.getvalue()
class Quiet(SimpleHTTPRequestHandler):
    def log_message(self,*args):pass
def nationwide(page):
    for width in (1280,390):
        page.set_viewport_size({"width":width,"height":850})
        page.locator("#nationwide").click()
        assert page.evaluate("pins.getLayers().every(p=>map.getBounds().contains(p.getLatLng())) && [[18.9,-155],[71.5,-169],[24.4,-81],[47.5,-66.8]].every(p=>map.getBounds().contains(p))")
    page.wait_for_function("!!document.querySelector('#rv-map img.leaflet-tile-loaded')",timeout=15000)

def check_city_map(browser,address):
    # Exercise real Leaflet and the city file even if seller verification finds no cards.
    # This cannot satisfy the independent inventory checks below.
    page=browser.new_page()
    units=[fixture(i) for i in range(4)]
    for u,city in zip(units,["Anchorage, AK","Anchorage, AK","Mobile, AL","Fairbanks, AK"]):
        u["seller_locations"]=[city]
    units[-1]["snippet"]="Location: Anchorage, AK"
    page.route("**/inventory.json",lambda r:r.fulfill(json={"leads":{x["url"]:x for x in units}}))
    page.route("https://example.com/**",lambda r:r.fulfill(body=image(),content_type="image/png"))
    page.goto(address,wait_until="domcontentloaded")
    page.wait_for_function("cityReady && mapReady && visible.length===4",timeout=30000)
    assert page.evaluate("pins.getLayers().length===2 && visible.filter(x=>x.loc).length===3")
    assert page.evaluate("visible.every(x=>!x.loc || (x.loc.state==='AK' ? Math.abs(x.loc.lat-61.21)<0.1 && Math.abs(x.loc.lon+149.88)<0.1 : Math.abs(x.loc.lat-30.70)<0.1 && Math.abs(x.loc.lon+88.04)<0.1))")
    page.locator("#map-fit").click()
    nationwide(page)
    page.locator("#search").fill("NO-MATCH-TEST-989898")
    assert page.evaluate("pins.getLayers().length===0")
    page.close()
    print("City fixture passed with grouped pins, conflict suppression and nationwide desktop/mobile bounds.",flush=True)

def main():
    data=json.loads(Path("site/inventory.json").read_text())
    require_real=os.environ.pop("REQUIRE_REAL_MATCH",None)
    actual=check(data)
    if require_real is not None:os.environ["REQUIRE_REAL_MATCH"]=require_real
    server=ThreadingHTTPServer(("127.0.0.1",0),functools.partial(Quiet,directory="site"))
    threading.Thread(target=server.serve_forever,daemon=True).start()
    address=f"http://127.0.0.1:{server.server_port}/"
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch(headless=True,executable_path=os.getenv("CHROMIUM_PATH"))
            page=browser.new_page()
            errors=[];page.on("pageerror",lambda e:errors.append(str(e)))
            a,b,c,d,e=[fixture(i) for i in range(1,6)]
            b["availability"]="unconfirmed"
            c["price_evidence"]="unknown"
            d["verified_gallery"].pop("interior")
            e["price"]=35001
            f=fixture(6);f["availability"]="unavailable"
            g=fixture(7)
            h=fixture(8,price=35000)
            h["verified_gallery"]["interior"]["origin"]="reference"
            sample={"updated":STAMP,"leads":{x["url"]:x for x in (a,b,c,d,e,f,g,h)}}
            page.route("**/inventory.json",lambda route:route.fulfill(json=sample))
            page.route("https://example.com/**",lambda route:route.abort() if "/7/" in route.request.url else route.fulfill(body=image(),content_type="image/png"))
            page.route("https://unpkg.com/**",lambda route:route.abort())
            page.route("https://raw.githubusercontent.com/**",lambda route:route.abort())
            page.goto(address,wait_until="domcontentloaded")
            page.wait_for_function("document.querySelector('#cards article')!==null",timeout=20000)
            assert page.locator("#cards article").count()==2
            assert page.locator("#review-cards article").count()==1
            assert page.locator("#cards article img").count()==6
            assert "$24,000" in page.locator("#cards").inner_text()
            assert "$35,000" in page.locator("#cards").inner_text()
            assert "$35,001" not in page.locator("#cards").inner_text()
            assert "same model/year reference" in page.locator("#cards").inner_text()
            assert page.locator("#cards article img").first.get_attribute("src").endswith("floorplan.png")
            page.locator("#unconfirmed").uncheck()
            assert page.locator("#review-section").is_hidden()
            page.locator("#budget").uncheck()
            assert page.locator("#cards article").count()==3
            assert not errors,errors
            print("Browser fixtures: complete, unconfirmed, unknown price, missing photo, broken image, sold and budget filters passed.")
            page.close()
            if os.getenv("REQUIRE_REAL_MATCH")=="1":
                check_city_map(browser,address)
            live=browser.new_page()
            live_errors=[];live.on("pageerror",lambda e:live_errors.append(str(e)))
            live.goto(address,wait_until="domcontentloaded")
            live.wait_for_function("!document.querySelector('#status').textContent.includes('Loading') && !document.querySelector('#status').textContent.includes('Checking listing images')",timeout=30000)
            assert not live_errors,live_errors
            assert "Inventory could not be loaded" not in live.locator("#status").inner_text()
            cards=live.locator("#cards article, #review-cards article")
            for i in range(cards.count()):
                card=cards.nth(i)
                assert card.locator("img").count()==3
                for img in card.locator("img").all():
                    img.scroll_into_view_if_needed()
                    assert img.evaluate("(i)=>i.complete && i.naturalWidth >= 300 && i.naturalHeight >= 160")
                assert "Price unverified" not in card.inner_text()
            if os.getenv("REQUIRE_REAL_MATCH")=="1":
                live.wait_for_function("mapReady && cityReady && !cityError",timeout=45000)
                print("Loaded real cards",cards.count(),"expected",len(actual),flush=True)
                assert live.locator("#cards article").count()>0,"No confirmed listing survived the browser checks"
                assert cards.count()==len(actual),"Browser withheld at least one published gallery"
                assert live.evaluate("pins.getLayers().length > 0"),"No verified locations on actual cards"
                assert live.locator("#rv-map .leaflet-container, #rv-map.leaflet-container").count()==1
                assert live.locator("#rv-map").bounding_box()["height"]>=250
                visible_count=live.evaluate("visible.filter(x=>x.loc).length")
                assert visible_count>0
                assert visible_count==live.evaluate("pins.getLayers().reduce((n,p)=>n+p.getPopup().getContent().querySelectorAll('p').length,0)")
                live.evaluate("pins.getLayers()[0].openPopup()")
                assert live.locator(".leaflet-popup-content a").count()>0
                live.locator("#map-fit").click()
                nationwide(live)
                live.locator("#search").fill("NO-MATCH-TEST-989898")
                assert live.evaluate("pins.getLayers().length")==0
                live.locator("#search").fill("")
                assert live.evaluate("pins.getLayers().length")>0
                print("Live map passed: mapped listings, grouped pins, popup, fit, nationwide and search synchronization.",visible_count)
            print("Live staged browser:",live.locator("#status").inner_text())
            print("Live staged cards under budget:",cards.count())
            if os.getenv("REQUIRE_REAL_MATCH")=="1":
                assert live.locator("#cards article").count()>0,"No confirmed card"
                assert live.evaluate("visible.some(x=>verified(x)&&x.loc)"),"No confirmed pin"
                assert cards.count()>0,"No actual under-budget listing survived live image loading. Do not deploy."
            browser.close()
    finally:server.shutdown()
if __name__=="__main__":main()
