"""Direct, robots-checked seller retrieval for staging without Firecrawl charges."""
from bs4 import BeautifulSoup
from urllib.error import HTTPError
from urllib.parse import urljoin,urlsplit
import research_full as q
import re

def fetch(url):
    try:
        if not q.safe(url) or not q.allowed(url):return None,"access_unavailable"
        try:
            html=q.get(url,4_000_000)
        except HTTPError as exc:
            if exc.code not in (301,308) or not exc.headers.get("Location"):raise
            canonical=urljoin(url,exc.headers["Location"])
            old,new=urlsplit(url),urlsplit(canonical)
            if (new.hostname or "").removeprefix("www.")!=(old.hostname or "").removeprefix("www.") or old.path.rstrip("/")!=new.path.rstrip("/") or old.query!=new.query:
                return None,"redirect_or_missing_identity"
            if not q.safe(canonical) or not q.allowed(canonical):return None,"access_unavailable"
            html=q.get(canonical,4_000_000)
        soup=BeautifulSoup(html,"html.parser")
        title=soup.title.get_text(" ",strip=True) if soup.title else ""
        for tag in soup.select("nav, footer, script, style, noscript, template, [hidden]"):
            tag.decompose()
        root=soup.find("main") or soup.body or soup
        for tag in root.select("img[alt]"):
            if re.fullmatch(r"(?i)\s*(sold!?|sale pending|pending sale)\s*",tag["alt"]):
                tag.replace_with("\n"+tag["alt"]+"\n")
        for tag in root.select("h1,h2,h3,h4,h5,h6"):
            tag.replace_with("\n## "+tag.get_text(" ",strip=True)+"\n")
        for row in root.select("tr"):
            row.replace_with("\n"+" | ".join(td.get_text(" ",strip=True) for td in row.select("th,td"))+"\n")
        for tag in root.select("div,p,li,br,section,article"):
            tag.insert_before("\n")
            tag.insert_after("\n")
        raw="\n".join(" ".join(line.split()) for line in root.get_text(" ").splitlines() if line.strip())
        return {"metadata":{"title":title},"markdown":raw,"rawHtml":html},None
    except HTTPError as e:return None,"page_status_"+str(e.code)
    except Exception as e:return None,"direct_"+type(e).__name__
