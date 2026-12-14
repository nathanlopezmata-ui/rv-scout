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

def usage(provider):
    if provider=="tavily":
        body=read("https://api.tavily.com/usage","TAVILY_API_KEY")
        a=body["account"]
        used=max(int(body["key"]["usage"]),int(a["plan_usage"])+int(a.get("paygo_usage") or 0))
        return used,min(900,int(a["plan_limit"]))
    data=read("https://api.firecrawl.dev/v2/team/credit-usage","FIRECRAWL_API_KEY")["data"]
    total=int(data["planCredits"])
    start=data.get("billingPeriodStart")
    print("Firecrawl plan",total,"remaining",int(data["remainingCredits"]),"period start",str(start)[:10] if start and str(start)[:4].isdigit() else "unspecified")
    if start and datetime.fromisoformat(start)>datetime.now(timezone.utc).replace(day=1,hour=0,minute=0,second=0,microsecond=0):
        raise ValueError("partial month")
    return total-int(data["remainingCredits"]),min(850,total)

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
