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
    remaining=int(data["remainingCredits"])
    if not start or not 0<=remaining<=total:raise ValueError("unknown period")
    used=total-remaining
    month=datetime.now(timezone.utc).replace(day=1,hour=0,minute=0,second=0,microsecond=0)
    if datetime.fromisoformat(start)>month:
        history=read("https://api.firecrawl.dev/v2/team/credit-usage/historical","FIRECRAWL_API_KEY")
        if isinstance(history.get("data"),dict) and "periods" in history["data"]:
            history["periods"]=history["data"]["periods"]
        print("Historical fields present",*[key for key in ("success","data","periods") if key in history])
        if not history["success"] or not isinstance(history["periods"],list):raise ValueError("missing history")
        # Include the entire previous overlapping period. Count any ambiguous
        # overlaps twice rather than miss activity outside the current plan.
        prior=0
        for period in history["periods"]:
            end=datetime.fromisoformat(period["endDate"])
            begin=datetime.fromisoformat(period["startDate"])
            amount=int(period["totalCredits"])
            if amount<0 or begin>end:raise ValueError("bad credit period")
            if end<month:continue
            if begin==datetime.fromisoformat(start):used=max(used,amount)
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
            print(name,"usage unverified",type(exc).__name__,str(exc) if isinstance(exc,KeyError) and str(exc).strip("\x27") in ("periods","totalCredits","startDate","endDate","success") else "")
