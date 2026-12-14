"""Offline regression tests for candidate freshness and source rotation."""
import sys,unittest,json
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parent))
import evidence_pipeline as ep

def lead(model="Salem Hemisphere 356QB",host="dealer.example",stock="100"):
 return {"title":"Used 2020 Forest River Salem Hemisphere 356QB #"+stock,"model":model,"url":"https://"+host+"/product/used-2020-salem-hemisphere-356qb-"+stock,"last_seen":"2026-12-14T00:00:00+00:00"}
class FreshDiscovery(unittest.TestCase):
 def test_sold_not_recycled_by_recent_search(self):
  x=lead();x.update(availability="unavailable",last_seen="2026-12-14T02:00:00+00:00",full_page_checked="2026-12-01T00:00:00+00:00")
  with patch.object(ep.q,"fresh",return_value=False):self.assertFalse(ep.eligible(x))
 def test_redirect_holdback(self):
  x=lead();x.update(last_evidence_error="redirect_or_missing_identity",full_page_checked="2026-12-13T23:00:00+00:00")
  with patch.object(ep.q,"fresh",return_value=True):self.assertEqual(ep.choose_targets([x]),[])
 def test_new_url_eligible(self):
  x=lead(stock="200")
  with patch.object(ep.q,"fresh",return_value=False):self.assertEqual(ep.choose_targets([x]),[x])
 def test_nonproduction_dealer_endpoint_rejected(self):
  x=lead(host="aws-test.bluecompassrv.com")
  self.assertFalse(ep.eligible(x))
 def test_canonical_host_aliases(self):
  self.assertEqual(ep.dealer_host("https://www.bluecompassrv.com/product/a"),ep.dealer_host("https://bluecompassrv.com/product/b"))
  self.assertEqual(ep.dealer_host("https://m.bluecompassrv.com/product/c"),"bluecompassrv.com")
 def test_schema_org_product_url_type(self):
  x=lead(stock="100")
  data={"@type":"https://schema.org/Product","name":x["title"],"sku":"100","url":x["url"],"offers":{"price":24500,"priceCurrency":"USD","availability":"https://schema.org/InStock"}}
  raw='<script type="application/ld+json">'+json.dumps(data)+'</script>'
  self.assertIsNotNone(ep.exact_product(x,raw))
  self.assertEqual(ep.parse_offer(x,"",raw,x["title"])["price"],24500)
  data["@type"]="https://schema.org/ItemList"
  self.assertIsNone(ep.exact_product(x,'<script type="application/ld+json">'+json.dumps(data)+'</script>'))
 def test_exact_product_price_specification(self):
  x=lead(stock="100")
  product={"@type":"Product","name":x["title"],"sku":"100","url":x["url"],"offers":{"@type":"Offer","priceCurrency":"USD","availability":"https://schema.org/InStock","priceSpecification":{"@type":"https://schema.org/UnitPriceSpecification","price":24500,"priceCurrency":"USD"}}}
  raw='<script type="application/ld+json">'+json.dumps(product)+'</script>'
  self.assertEqual(ep.parse_offer(x,"",raw,x["title"])["price"],24500)
  product["offers"]["priceSpecification"]["billingDuration"]="P1M"
  raw='<script type="application/ld+json">'+json.dumps(product)+'</script>'
  self.assertIsNone(ep.parse_offer(x,"",raw,x["title"])["price"])
  product["offers"]["priceSpecification"].pop("billingDuration")
  product["offers"]["price"]=26000
  raw='<script type="application/ld+json">'+json.dumps(product)+'</script>'
  self.assertIsNone(ep.parse_offer(x,"",raw,x["title"])["price"])
 def test_budget_boundary_not_changed(self):
  self.assertEqual(ep.TRACKED[:2],("Salem Hemisphere 356QB","Wildwood Heritage Glen 356QB"))
  self.assertEqual(len(ep.TRACKED),10)
if __name__=="__main__":unittest.main(verbosity=2)
