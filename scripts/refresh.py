import os, json, datetime, re, urllib.request
from pathlib import Path
from urllib.parse import urlsplit

path = Path("site/inventory.json")
data = json.loads(path.read_text())
key = os.environ["TAVILY_API_KEY"]

models = [
    "Salem Hemisphere 356QB",
    "Wildwood Heritage Glen 356QB",
    "Coachmen Chaparral 367BH",
    "Palomino Puma 39DBT",
    "Forest River Sierra 381RBOK",
    "Keystone Avalanche 395BH",
    "Heartland Milestone 386BH",
    "Forest River Sabre 38DBQ",
    "Forest River Sandpiper 383RBLOK",
    "Keystone Avalanche 396BH"
]

now = datetime.datetime.now(datetime.timezone.utc)
month = now.strftime("%Y-%m")
stamp = now.isoformat()
slot = now.strftime("%Y-%m-%d") + str(now.hour // 12)
data["credits"].setdefault(month, 0)

def save():
    path.write_text(json.dumps(data, indent=2))

if slot in data["slots"]:
    raise SystemExit(0)

data["slots"].append(slot)
data["slots"] = data["slots"][-70:]

queries = [(m, f'used "{m}" RV individual listing stock number sale price dealer photos')
           for m in models]
queries += [
    ("Discovery", "used fifth wheel two full bathrooms two bedrooms washer dryer hookups under $30000 for sale"),
    ("Discovery", "used RV two full baths loft laundry prep under $30000 dealer"),
    ("Discovery", "used fifth wheel two full bathrooms private bunkhouse washer dryer prep individual RV listing stock price"),
    ("Discovery", "used destination trailer two full bathrooms two bedrooms washer dryer hookups individual listing"),
    ("Discovery", "used fifth wheel two full baths bunkhouse under $30000 RV dealer stock number photos")
]

for model, query in queries:
    if data["credits"][month] >= 900:
        break
    data["credits"][month] += 1
    save()

    try:
        request = urllib.request.Request(
            "https://api.tavily.com/search",
            data=json.dumps({
                "query": query,
                "search_depth": "basic",
                "auto_parameters": False,
                "max_results": 20,
                "include_answer": False,
                "include_raw_content": False
            }).encode(),
            headers={
                "Authorization": "Bearer " + key,
                "Content-Type": "application/json"
            }
        )
        with urllib.request.urlopen(request, timeout=45) as response:
            results = json.load(response)["results"]

        for result in results:
            url = result.get("url", "")
            if urlsplit(url).scheme not in ("https", "http"):
                continue
            title = result.get("title", "")
            snippet = result.get("content", "")
            if model != "Discovery" and model.split()[-1].lower() not in (title + snippet).lower():
                continue
            if not re.search(r"used|for sale|dealer|inventory|sale price",
                             title + snippet, re.I):
                continue
            amounts = {int(x.replace(",", "")) for x in
                       re.findall(r"\$\s*([\d,]+)", title + " " + snippet)}
            amounts = {x for x in amounts if 5000 <= x <= 200000}
            price = next(iter(amounts)) if len(amounts) == 1 else None
            old = data["leads"].get(url, {"history": [], "first_seen": stamp})
            history = old["history"]
            if price and (not history or history[-1]["price"] != price):
                history.append({"date": stamp, "price": price})
            old.update({
                "model": model,
                "title": title,
                "snippet": snippet,
                "price": price,
                "url": url,
                "last_seen": stamp
            })
            data["leads"][url] = old

    except urllib.error.HTTPError as error:
        print("Search HTTP error:", error.code)
        if error.code in (401, 403, 429, 432, 433):
            break
    except Exception as error:
        print(type(error).__name__)

    save()

data["updated"] = stamp
save()