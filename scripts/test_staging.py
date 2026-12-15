import json,unittest
from unittest.mock import patch
import evidence_pipeline as e, research_full as q, pilot_gallery as pg, direct_pages
from test_evidence_pipeline import unit

class Staging(unittest.TestCase):
    def setUp(self):
        self.x=unit(e.TRACKED[0],111)
        self.title=self.x["title"]
    def test_boundary(self):
        self.assertFalse(q.identity(self.x,self.title.replace("356QB","356QBX")))
        self.assertTrue(q.identity(self.x,self.title.replace("356QB","356-QB")))
    def test_room(self):
        for s in ["Private bedroom. Two full bathrooms. W/D prep.","Two bedrooms. Two full baths. W/D prep | No"]:
            self.assertNotEqual(q.layout(s)["status"],"match")
    def test_truncate(self):
        self.assertIsNone(q.listing_sections(self.x,"# "+self.title+"\nSimilar RVs\nStock #STK111"))
    def test_html(self):
        html=f"<title>{self.title}</title><main><h1>{self.title}</h1><div>STK: STK111</div><p>Dealer price: $35,000</p><p>In stock</p><h2>Description</h2>Front private bedroom. Private rear bunkhouse. W/D prep.<table><tr><td>Full Baths</td><td>2</td></tr></table></main>"
        with patch.object(q,"safe",return_value=True),patch.object(q,"allowed",return_value=True),patch.object(q,"get",return_value=html):
            data,err=direct_pages.fetch(self.x["url"])
        self.assertIsNone(err)
        parsed=e.parse_offer(self.x,data["markdown"],html,self.title)
        self.assertEqual((parsed["price"],parsed["layout"]["status"],parsed["availability"]),(35000,"match","advertised_available"))
    def test_photos(self):
        obj={"@type":"Product","url":self.x["url"],"sku":"STK111","name":self.title,"image":[{"contentUrl":"/a.jpg","caption":"Exterior"},{"url":"/b.jpg","caption":"2020 Salem Hemisphere 356QB"}]}
        html='<script type="application/ld+json">'+json.dumps(obj)+'</script>'
        self.assertEqual(len(pg.product_photos(self.x,html,"STK111")),1)
        self.assertFalse(pg.product_photos(self.x,html,"STK222"))
    def test_architecture_only(self):
        body=self.title+"\nTwo bedrooms. Two full bathrooms. Washer/dryer prep."
        facts=e.reference_specs(self.x,self.title,body)
        self.assertEqual(e.combine_layout(facts)["status"],"unknown")
        self.assertEqual(e.combine_layout(facts,q.layout("W/D prep"))["status"],"match")
        self.assertFalse(e.reference_specs(self.x,self.title,body+" 395BH"))
    def test_seed_alias(self):
        self.assertFalse(e.holdout_pool([dict(self.x,url=q.SEEDS[0][2]+"?utm_source=copy")]))
    def test_access(self):
        with patch.object(q,"safe",return_value=True),patch.object(q,"allowed",return_value=False),patch.object(q,"get") as get:
            self.assertEqual(direct_pages.fetch(self.x["url"])[1],"access_unavailable")
            get.assert_not_called()
    def test_credit_rollover(self):
        import quota
        day=q.NOW.replace(day=2).isoformat()
        current={"data":{"billingPeriodStart":day,"planCredits":1000,"remainingCredits":969}}
        history={"success":True,"periods":[{"startDate":q.NOW.replace(day=1).isoformat(),"endDate":day,"totalCredits":810}]}
        with patch.object(quota,"read",side_effect=[current,history]):
            with self.assertRaises(RuntimeError):quota.check("firecrawl",10)
    def test_inventory(self):
        path="/product/used-2019-forest-river-salem-hemisphere-356qb-123-5"
        raw=f"[Photo]({path}) [Second]({path}?utm_source=a) [Other](https://bad.example{path})"
        links=list(e.inventory_links(self.x['url'],raw))
        self.assertEqual(len(links),1)
        self.assertEqual(links[0]["model"],e.TRACKED[0])
        self.assertNotIn("price",links[0])
    def test_access_history(self):
        self.x.update(last_evidence_error="page_status_403",full_page_checked=q.STAMP)
        self.assertEqual(e.excluded_hosts([self.x]),{"dealer.example"})
        self.assertFalse(e.eligible(dict(self.x,url="https://www.youtube.com/watch?v=123")))
    def test_reference_attribution(self):
        pics=[{"alt":self.title,"url":"https://img.example/a.jpg"},{"alt":self.title+" Stock #BAD","url":"https://img.example/b.jpg"}]
        bound=pg.bound_photos(self.x,pics,"","STK111")
        self.assertEqual(len(bound),1)
        with patch.object(q,"image_bytes",return_value=(None,"abc",42)),patch.object(q,"classify",return_value=[("interior",.91)]):
            self.assertEqual(q.gallery(self.x,bound)["interior"]["origin"],"reference")
    def test_quota_dates(self):
        import quota
        self.assertEqual(quota.timestamp("2026-12-01"),quota.timestamp("2026-12-01T00:00:00Z"))
    def test_offer_conflict_on_query(self):
        x=dict(self.x,url="https://dealer.example/inventory?id=111")
        obj={"@type":"Product","sku":"STK111","url":"https://dealer.example/inventory?id=222","name":x["title"]}
        html='<script type="application/ld+json">'+json.dumps(obj)+'</script>'
        self.assertIsNone(e.exact_product(x,html))
    def test_status(self):
        for status in ("Pending sale","Out of stock","Status: Pending"):
            raw=f"# {self.title}\nStock # STK111\n{status}\nIn stock"
            self.assertEqual(q.listing_sections(self.x,raw)["availability"],"unavailable")
    def test_different_host_alias(self):
        a="https://www.dealer.example/rv/1/?utm_source=test"
        b="https://m.dealer.example/rv/1#main"
        self.assertEqual(e.listing_key(a),e.listing_key(b))
    def test_reference_title(self):
        data={"metadata":{"title":"Used 2019 Salem Hemisphere 356QB"}}
        self.assertFalse(pg.reference_photos(self.x,"https://other.example/",data))
    def test_sold_prefix(self):
        self.assertFalse(e.eligible(dict(self.x,snippet="SOLD! - Used 2021 Salem Hemisphere 356QB")))
        self.assertFalse(e.sold_notice("Sold by a local dealer"))
        raw="# "+self.title+"\nStock # STK111\nAvailable now"
        self.assertEqual(e.parse_offer(self.x,raw,"","SOLD! - "+self.title)["availability"],"unavailable")
    def test_www_redirect(self):
        from urllib.error import HTTPError
        url=self.x["url"]
        for destination,success in [(url.replace("://","://www."),True),(url+"/other",False)]:
            exc=HTTPError(url,301,"Moved",{"Location":destination},None)
            with patch.object(q,"safe",return_value=True),patch.object(q,"allowed",return_value=True),patch.object(q,"get",side_effect=[exc,"<title>Page</title><main>Test</main>"]) as get:
                result,err=direct_pages.fetch(url)
                self.assertEqual(bool(result),success)
                self.assertEqual(get.call_count,2 if success else 1)
    def test_marketplace_unit(self):
        x=dict(self.x,url="https://www.rvusa.com/unit-111")
        name=self.title.removeprefix("Used ")
        raw=f"# {name}\n## Used Fifth Wheel in Clayton, Delaware, 19938\nUsed {name} available in Clayton, Delaware\n### Unit Specs\nStock #STK111\nPrice $44,000\nSale Price $33,000\n### Similar Units From Dealer\nSale Price $23,000"
        result=e.parse_offer(x,raw,"",name)
        self.assertEqual((result["price"],result["availability"]),(33000,"advertised_available"))
        self.assertEqual(e.parse_offer(x,raw.replace("available in","not available in"),"",name)["availability"],"unavailable")
        self.assertIsNone(e.parse_offer(x,raw.replace("Used Fifth","New Fifth"),"",name))
    def test_publication_guards(self):
        import check_publication as pub
        import os
        with patch.dict(os.environ,{"REQUIRE_REAL_MATCH":"1"}):
            with self.assertRaisesRegex(AssertionError,"No actual"):
                pub.check({"leads":{},"credits":{}})
        with self.assertRaisesRegex(AssertionError,"Firecrawl cap"):
            pub.check({"leads":{},"credits":{},"firecrawl_credits":{"month":851}})
        with self.assertRaisesRegex(AssertionError,"Credit cap"):
            pub.check({"leads":{},"credits":{"month":901}})
    def test_repeat_catalog_digest(self):
        item={"url":"https://media.example/1.png","source":"https://dealer.example/item","classification":"visual category model","sha256":"abc"}
        catalog={e.identity_key(self.x):{"verified_reference":{"interior":item,"exterior":item}}}
        with patch.object(q,"image_bytes",return_value=(None,"abc",23)),patch.object(q,"REVIEWED",{}):
            self.assertEqual(len(q.gallery(self.x,[],catalog)),1)
    def test_marketplace_prices(self):
        body="### Unit Specs\nPrice\n## $66,700.00\nSale Price\n## $35,000.00\n### Similar Units\nSale Price $9,999"
        self.assertEqual(e.unit_specs_price(body)[0],35000)
        self.assertIsNone(e.unit_specs_price(body.replace("### Similar Units",""))[0])
        self.assertIsNone(e.unit_specs_price("Unit Specs\nPrice $6,700/mo\nMSRP $32,000")[0])
    def test_corroborated_price(self):
        core="Used RV\n$39,500.00\nStock #12345\nPrice\n$55,000.00\nSale Price\n$39,500.00\nSimilar listings\nSale Price\n$25,000.00"
        self.assertEqual(e.corroborated_sale_price(core,"12345"),39500)
        self.assertIsNone(e.corroborated_sale_price(core.replace("39,500","25,000",1),"12345"))
        self.assertIsNone(e.corroborated_sale_price(core,"99999"))
    def test_budget_cents_not_rounded_down(self):
        self.assertIsNone(q.offer_price("Sale Price: $35,000.99")[0])
        self.assertEqual(q.offer_price("Sale Price: $35,000.00")[0],35000)
    def test_changed_listing_query_rejected(self):
        import benchmark_firecrawl as pilot
        from io import BytesIO
        page={"success":True,"data":{"metadata":{"url":"https://dealer.example/detail?id=2"}}}
        with patch.object(pilot.urllib.request,"urlopen",return_value=BytesIO(json.dumps(page).encode())):
            self.assertEqual(pilot.scrape("https://dealer.example/detail?id=1","")[1],"redirect_or_missing_identity")
    def priced_product(self,current,other,kind,raw=""):
        spec={"@type":"UnitPriceSpecification","price":other,"priceCurrency":"USD"}
        if kind:spec["priceType"]=kind
        offer={"@type":"Offer","price":current,"priceCurrency":"USD","availability":"https://schema.org/InStock","priceSpecification":spec}
        node={"@type":"Product","sku":"STK111","name":self.title,"url":self.x["url"],"offers":offer}
        html='<script type="application/ld+json">'+json.dumps(node)+'</script>'
        return e.parse_offer(self.x,raw,html,self.title)
    def test_struck_amounts(self):
        for sale,former in [(46995,66700),(44899,48500),(40000,77700),(39500,55000),(50000,61200),(35000,49999)]:
            raw=f"# {self.title}\nStock # STK111\nSale Price\n${sale:,}.00"
            result=self.priced_product(f"{sale}.00",f"{former}.00","https://schema.org/StrikethroughPrice",raw)
            self.assertEqual(result["price"],sale)
    def test_only_historical(self):
        for kind in ("StrikethroughPrice","https://schema.org/ListPrice","MSRP","InvoicePrice","UnknownPrice"):
            self.assertIsNone(self.priced_product(None,25999,kind)["price"])
    def test_current_conflict_remains_blocked(self):
        for kind in (None,"https://schema.org/SalePrice"):
            self.assertIsNone(self.priced_product(36500,32500,kind)["price"])
        raw=f"# {self.title}\nStock # STK111\nSale Price $33,000"
        self.assertIsNone(self.priced_product(36000,44000,"StrikethroughPrice",raw)["price"])
    def test_discount_cannot_qualify_a_member_only_price(self):
        self.assertFalse(e.current_price_field({"validForMemberTier":"VIP"}))
    def test_new_title_blocks_used_body(self):
        raw=f"# {self.title}\nStock # STK111\nSale Price $33,000"
        self.assertIsNone(e.parse_offer(self.x,raw,"",self.title.replace("Used","New")))
    def test_repeated_sale_price_conflict(self):
        raw=f"# {self.title}\nStock # STK111\nSale Price $33,000\nSale Price $37,000"
        result=self.priced_product(33000,39500,"StrikethroughPrice",raw)
        self.assertIsNone(result["price"])
        self.x.update(price=33000,price_checked=q.STAMP,price_evidence="seller_page",publish_ready=True)
        q.apply_evidence(self.x,result,"direct")
        self.assertEqual(self.x["price_evidence"],"conflict")
        self.assertFalse(self.x["publish_ready"])
    def test_conditional_price(self):
        for label in ("Member price $23,000","Sale Price $24,000 with dealer financing","Price $34,999 after trade-in"):
            self.assertIsNone(q.offer_price(label)[0])
    def test_decisions_are_separate_from_missing_evidence(self):
        from firecrawl_inventory import outcome_counts
        rows=[{"error":e} for e in ("over_budget","unavailable","layout_mismatch","price_unresolved","layout_unknown","page_status_403")]
        self.assertEqual(outcome_counts(rows+[{"publish_ready":True}]),
                         dict(sources_requested=7,sources_excluded=3,sources_unresolved=3,over_budget=1))

class SellerDiscovery(unittest.TestCase):
    def test_year_first_links(self):
        url="https://dealer.example/listing/2021-Forest+River-Salem+Hemisphere+356QB-123456"
        title="Used 2021 Salem Hemisphere 356QB"
        def links(t,u=url):
            return list(e.inventory_links("https://dealer.example/search",f"[{t}]({u})"))
        self.assertTrue(e.eligible(links(title)[0]))
        self.assertNotIn("availability",links(title)[0])
        for bad in ("Sold "+title,title[5:],title.replace("2021","2022"),title.replace("356QB","395BH")):
            self.assertFalse(links(bad))
        self.assertFalse(links(title,url[:-6]))
    def test_nested_currency(self):
        x=unit(e.TRACKED[0],111)
        def price(currency=None,spec_currency="USD"):
            offer={"price":10000,"priceSpecification":{"price":35000,"priceCurrency":spec_currency}}
            if currency:offer["priceCurrency"]=currency
            obj={"@type":"Product","name":x["title"],"url":x["url"],"sku":"STK111","offers":offer}
            html='<script type="application/ld+json">'+json.dumps(obj)+'</script>'
            return e.parse_offer(x,"",html,x["title"])["price"]
        self.assertEqual(price(),35000)
        self.assertIsNone(price("CAD"))
        self.assertIsNone(price(spec_currency=None))
        self.assertIsNone(price("USD"))
