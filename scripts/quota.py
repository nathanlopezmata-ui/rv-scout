"""Read provider totals, including staging. Never print responses or credentials."""
import json, os, urllib.request
from datetime import datetime, timezone

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args):
        return None

def read(url,env):
    request=urllib.request.Request(url,headers={"Authorization":"Bearer "+os.environ[env]})
    with urllib.request.build_opener(NoRedirect).open(request,timeout=20) as response:
        return json.load(response)

def timestamp(value):
    dt=datetime.fromisoformat(value)
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)

def usage(provider):
    if provider=="tavily":
        body=read("https://api.tavily.com/usage","TAVILY_API_KEY")
        a=body["account"]
        used=max(int(body["key"]["usage"]),int(a["plan_usage"])+int(a.get("paygo_usage") or 0))
        return used,min(900,int(a["plan_limit"]))
    data=read("https://api.firecrawl.dev/v2/team/credit-usage","FIRECRAWL_API_KEY")["data"]
    total=int(data["planCredits"])
    start=data.get("billingPeriodStart")
    remaining=int(data["remainingCredits"])
    if not start or not 0<=remaining<=total:raise ValueError("unknown period")
    used=total-remaining
    month=datetime.now(timezone.utc).replace(day=1,hour=0,minute=0,second=0,microsecond=0)
    if timestamp(start)>month:
        history=read("https://api.firecrawl.dev/v2/team/credit-usage/historical","FIRECRAWL_API_KEY")
        if isinstance(history.get("data"),dict) and "periods" in history["data"]:
            history["periods"]=history["data"]["periods"]
        if not history["success"] or not isinstance(history["periods"],list):raise ValueError("missing history")
        # Include the entire previous overlapping period. Count any ambiguous
        # overlaps twice rather than miss activity outside the current plan.
        prior=0
        for period in history["periods"]:
            # Include undated rows conservatively, including any lifetime bucket.
            end=timestamp(period["endDate"]) if period.get("endDate") else datetime.now(timezone.utc)
            begin=timestamp(period["startDate"]) if period.get("startDate") else month
            fields=("totalCredits","creditsUsed","totalCreditsUsed","credits","creditUsage","usedCredits")
            amounts=[int(period[k]) for k in fields if k in period and type(period[k]) is int]
            if not amounts:
                print("Unknown historical counter", [k for k in period if k.isalpha() and k.lower().endswith(("usage","credits","used","count","total","amount")) and len(k)<25])
                raise ValueError("unknown historical counter")
            amount=max(amounts)
            if amount<0 or begin>end:raise ValueError("bad credit period")
            if end<month:continue
            if begin==timestamp(start):used=max(used,amount)
            else:prior+=amount
        used+=prior
    return used,min(850,used+remaining)

def check(provider,reserve=0):
    used,limit=usage(provider)
    if not 0<=used or used+reserve>limit:
        raise RuntimeError("Insufficient verified quota")
    return used,limit

if __name__=="__main__":
    for name in ("tavily","firecrawl"):
        try:
            used,limit=check(name)
            print(name,"used",used,"capped headroom",limit-used)
        except Exception as exc:
            print(name,"usage unverified",type(exc).__name__)
