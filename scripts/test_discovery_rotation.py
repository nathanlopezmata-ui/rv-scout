"""Offline regression tests for candidate freshness and source rotation."""
import sys,unittest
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
 def test_budget_boundary_not_changed(self):
  self.assertEqual(ep.TRACKED[:2],("Salem Hemisphere 356QB","Wildwood Heritage Glen 356QB"))
  self.assertEqual(len(ep.TRACKED),10)
if __name__=="__main__":unittest.main(verbosity=2)
