import unittest
from unittest.mock import patch
from PIL import Image
import research_full as q

X={"model":"Forest River Sierra 381RBOK","title":"Used 2017 Forest River RV Sierra 381RBOK | Brainerd, MN | #20114A","url":"https://example.com/rv/20114A"}
SAMPLE="""# Used 2017 Forest River RV Sierra 381RBOK
Stock # 20114A
Brainerd, MN
* Our Price: $29,995
* List Price: $32,200
Payments From: $258 /mo
## Ask the Product Expert
This tool does not guarantee availability.
#### Specifications
Washer/Dryer Available | Yes
#### Description
Two full baths. Front master bedroom. Rear area contains a private bunkhouse.
#### Features
Other models have different features.
"""
class EvidenceTests(unittest.TestCase):
    def test_asking_price_not_msrp(self):
        self.assertEqual(q.offer_price("MSRP $50,000. Our Price: $29,995. List Price: $32,200. $258/mo")[0],29995)
        self.assertEqual(q.offer_price("List Price: $27,900")[0],27900)
        self.assertIsNone(q.offer_price("MSRP $35,000. Estimated payment $250/mo")[0])
        self.assertIsNone(q.offer_price("Sale Price $20,000. Sale Price $21,000.")[0])
    def test_real_page_structure(self):
        a=q.listing_sections(X,SAMPLE)
        self.assertEqual(a["price"],29995)
        self.assertEqual(a["stock"],"20114A")
        self.assertEqual(a["layout"]["status"],"match")
        self.assertEqual(a["availability"],"unconfirmed")
    def test_identity_and_status(self):
        self.assertIsNone(q.listing_sections(X,SAMPLE.replace("2017","2018")))
        self.assertIsNone(q.listing_sections(X,SAMPLE.replace("20114A","20115A")))
        self.assertIsNone(q.listing_sections(X,"# Used RV inventory\nPrice $25,000"))
        self.assertEqual(q.listing_sections(X,SAMPLE.replace("Brainerd, MN","Brainerd, MN\nSale pending"))["availability"],"unavailable")
        self.assertEqual(q.listing_sections(X,SAMPLE.replace("Brainerd, MN","Brainerd, MN\nIn stock"))["availability"],"advertised_available")
    def test_layout(self):
        self.assertEqual(q.layout("One bedroom, one bathroom, no washer")["status"],"mismatch")
        self.assertEqual(q.layout("Two full baths. Master bedroom. Sofa bed. Washer/dryer prep.")["status"],"unknown")
        self.assertEqual(q.layout("Two full bathrooms. Front master bedroom. Private, walk-through rear bunkhouse. Washer/dryer combo installed.")["status"],"match")
        self.assertEqual(q.layout("Two full baths. Front master bedroom. Private bunkhouse.")["status"],"unknown")
        self.assertEqual(q.layout("Two full baths. Front master bedroom. Private bunkhouse. Washer/dryer prep. Full Bathrooms | 1")["status"],"mismatch")
        self.assertEqual(q.layout("Two full baths. Front master bedroom. Private bunkhouse. Washer/dryer prep. Bedrooms: 1")["status"],"mismatch")
        self.assertEqual(q.layout("Full Bathrooms: 2. Front master bedroom. Private bunkhouse. Washer/dryer prep.")["status"],"match")
    def test_source_images(self):
        raw="""![Image #1 - Used 2017 Forest River Sierra 381RBOK - Stock #20114A](https://example.com/unit_photo_1.jpg)
![Image #2 - Used 2017 Forest River Sierra 381RBOK - Stock #20115A](https://example.com/unit_photo_wrongstock.jpg)
![Used 2018 Forest River Sierra 381RBOK - Stock #20114A](https://example.com/unit_photo_wrongyear.jpg)
![Used 2017 Forest River Sierra 381RBOK - Stock #20114A](https://example.com/white.gif)"""
        with patch.object(q,"allowed",return_value=False):
            items=q.source_images(X,raw,"20114A",[])
        self.assertEqual([i["url"] for i in items],["https://example.com/unit_photo_1.jpg"])
    def test_lazy_gallery_markup(self):
        g=q.GalleryHTML()
        g.feed('<a href="https://example.com/full.jpg"><img src="white.gif" data-src="https://example.com/real.jpg" alt="Used 2017 Forest River Sierra 381RBOK - Stock #20114A"></a>')
        self.assertIn(("Used 2017 Forest River Sierra 381RBOK - Stock #20114A","https://example.com/real.jpg"),g.items)
        self.assertIn(("Used 2017 Forest River Sierra 381RBOK - Stock #20114A","https://example.com/full.jpg"),g.items)
    def test_gallery_quality_gate(self):
        photo=Image.new("RGB",(320,200))
        blobs={"https://example.com/floor.jpg":(photo,"a",0),
               "https://example.com/ext.jpg":(photo,"b",0xFFFF0000FFFF0000),
               "https://example.com/int.jpg":(photo,"c",0xAAAAAAAAAAAAAAAA)}
        candidates=[{"url":u,"alt":"floorplan" if "floor" in u else "exterior" if "ext" in u else "interior"} for u in blobs]
        with patch.object(q,"image_bytes",side_effect=lambda u:blobs.get(u)),patch.object(q,"REVIEWED",{}):
            g=q.gallery(X,candidates)
            self.assertEqual(set(g),set(q.KINDS))
            self.assertEqual(len(q.gallery(X,candidates[:2])),2)
            blobs["https://example.com/int.jpg"]=blobs["https://example.com/ext.jpg"]
            self.assertEqual(len(q.gallery(X,candidates)),2)
    def test_numbered_photos_use_vision(self):
        picture=Image.new("RGB",(320,200))
        blobs={"https://example.com/1.jpg":(picture,"1",0),"https://example.com/2.jpg":(picture,"2",0xFFFFFFFFFFFFFFFF)}
        candidates=[{"url":u,"alt":"Image #1 used fifth wheel"} for u in blobs]
        with patch.object(q,"image_bytes",side_effect=lambda u:blobs.get(u)),patch.object(q,"classify",return_value=[("exterior",.9),("interior",.9)]),patch.object(q,"REVIEWED",{}):
            self.assertEqual(set(q.gallery(X,candidates)),{"exterior","interior"})
    def test_conflict_not_published(self):
        x={**X,"price":25000,"price_evidence":"seller_page","price_method":"direct","price_checked":q.STAMP}
        q.apply_evidence(x,q.listing_sections(X,SAMPLE),"tavily_full_page")
        self.assertEqual(x["price_evidence"],"conflict")
if __name__=="__main__":
    unittest.main(verbosity=2)
