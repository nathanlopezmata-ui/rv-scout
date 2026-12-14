"""Read-only staging diagnostic. Log price field structure, never page bodies."""
import json
import re
import direct_pages
import evidence_pipeline as ep
import research_full as q

def audit(x):
    data,err=direct_pages.fetch(x["url"])
    if err:return {"error":err}
    title=data["metadata"]["title"]
    raw=data["markdown"]
    parsed=ep.parse_offer(x,raw,data["rawHtml"],title)
    if not parsed:return {"error":"unbound"}
    core=parsed["core"]
    fields=[]
    for i,line in enumerate(core.splitlines()):
        if re.search(r"(?i)^(?:#+ *)?(?:sale price|price|stock|unit specs|specifications|similar|related|payment|msrp|financing|description|dealer details|estimated payments|\$[0-9])",line):
            fields.append([i,re.sub(r"[^A-Za-z0-9#$., |:-]","",line)[:38]])
        if len(fields)>=20:break
    return dict(price=parsed["price"],reason=parsed["price_quote"],stock=parsed["stock"],
                specs=ep.unit_specs_price(core),display=ep.corroborated_sale_price(core,parsed["stock"]),fields=fields)

if __name__=="__main__":
    leads=list(json.loads(q.PATH.read_text())["leads"].values())
    blocked=ep.excluded_hosts(leads)
    for x in [v for v in leads if ep.dealer_host(v["url"])=="rvusa.com" and v.get("last_verification_result")=="price_unresolved" and ep.eligible(v)][:5]:
        if ep.dealer_host(x["url"]) in blocked:break
        result=audit(x)
        print("AUDIT",json.dumps(result),flush=True)
        if result.get("error") in ("access_unavailable","page_status_403","page_status_429","page_status_401"):break
