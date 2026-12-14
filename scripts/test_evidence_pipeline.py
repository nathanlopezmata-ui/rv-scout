import json,unittest
from unittest.mock import patch
import evidence_pipeline as ep
import research_full as q

def unit(model,i,host="dealer.example",price=27000):
    return {"url":f"https://{host}/used/{i}","title":f"Used 2021 {model} #STK{i}","model":model,"price":price}
def html_product(x,price=27000,availability="InStock",sku="STK123"):
    return '<script type="application/ld+json">'+json.dumps({"@type":"Product","name":x["title"],"sku":sku,"url":x["url"],"description":"Two full baths. Front master bedroom. Private rear bunkhouse. Washer/dryer prep.","offers":{"@type":"Offer","price":price,"priceCurrency":"USD","availability":"https://schema.org/"+availability}})+'</script>'

class PipelineTests(unittest.TestCase):
    def test_rotates_across_all_models(self):
        leads=[unit(m,i*10+j,"dealer"+str(j)+".example") for i,m in enumerate(ep.TRACKED) for j in range(3)]
        targets=ep.choose_targets(leads,12)
        self.assertEqual(len(targets),12)
        self.assertEqual({x["model"] for x in targets},set(ep.TRACKED))
        self.assertGreater(len({x["url"].split("/")[2] for x in targets}),1)
    def test_no_fresh_repeat(self):
        a=unit(ep.TRACKED[0],1);b=unit(ep.TRACKED[0],2)
        a["full_page_checked"]=q.STAMP
        self.assertEqual(ep.choose_targets([a,b]),[b])
    def test_discovery_new_model(self):
        x=unit("Grand Design Solitude 391DL",123)
        x["model"]="Discovery"
        self.assertEqual(ep.infer_model(x["title"]),"Grand Design Solitude 391DL")
        self.assertEqual(ep.choose_targets([x]),[x])
        self.assertEqual(x["model"],"Grand Design Solitude 391DL")
        self.assertIsNone(ep.infer_model("2021 Forest River RV inventory"))
    def test_structured_offer_without_markdown_format(self):
        x=unit("Coachmen Chaparral 367BH",123)
        r=ep.parse_offer(x,"",html_product(x),x["title"])
        self.assertEqual(r["price"],27000)
        self.assertEqual(r["availability"],"advertised_available")
        self.assertEqual(r["layout"]["status"],"match")
    def test_structured_sold_and_wrong_stock(self):
        x=unit("Heartland Milestone 386BH",123)
        self.assertEqual(ep.parse_offer(x,"",html_product(x,availability="SoldOut"),x["title"])["availability"],"unavailable")
        self.assertIsNone(ep.parse_offer(x,"",html_product(x,sku="WRONG"),x["title"]))
        self.assertIsNone(ep.parse_offer(x,"",html_product(x),x["title"].replace("2021","2020")))
    def test_conflicting_prices_withheld(self):
        x=unit("Coachmen Chaparral 367BH",123)
        raw="# "+x["title"]+"\nStock # STK123\nOur Price: $25,000\n## Description\nTwo full baths. Front master bedroom. Private rear bunkhouse. Washer/dryer prep."
        self.assertIsNone(ep.parse_offer(x,raw,html_product(x),x["title"])["price"])
    def test_reference_year_model_isolation(self):
        x=unit("Forest River Sabre 38DBQ",123)
        y=unit(x["model"],456);z=unit(x["model"],789);z["title"]=z["title"].replace("2021","2020")
        for a in (y,z):a.update(stock_number="A",price_evidence="seller_page")
        self.assertEqual(ep.reference_sources(x,{},[x,y,z]),[y["url"]])
    def test_cache_requires_same_bytes(self):
        x=unit("Keystone Avalanche 395BH",123)
        url="https://photo.example/a.jpg";src="https://source.example/reference"
        cat={ep.identity_key(x):{"verified_reference":{"floorplan":{"url":url,"source":src,"sha256":"expected","classification":"reviewed"}}}}
        with patch.object(q,"image_bytes",return_value=(None,"different",0)),patch.object(q,"REVIEWED",{}):
            self.assertEqual(q.gallery(x,[],cat),{})
        with patch.object(q,"image_bytes",return_value=(None,"expected",0)),patch.object(q,"REVIEWED",{}):
            self.assertEqual(q.gallery(x,[],cat)["floorplan"]["origin"],"reference")

if __name__=="__main__":unittest.main(verbosity=2)
