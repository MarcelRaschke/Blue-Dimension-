"""Bounded public LoRa crawl; no authentication or media download."""
import argparse, hashlib, json, time
from datetime import datetime, timezone
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit, urldefrag
from urllib.request import build_opener, HTTPRedirectHandler, Request
from urllib.robotparser import RobotFileParser
import defusedxml.ElementTree as ET

HOSTS = {"lora.ch", "www.lora.ch", "backend.lora.ch", "webradio.lora.ch", "webarchiv.lora.ch"}
UA = "DJJJ-EvidenceBot/1.0"
MAX_BYTES = 2_000_000
def allowed(url):
    p = urlsplit(url)
    return p.scheme == "https" and p.hostname in HOSTS and not p.username and not p.password and p.port in (None, 443)
class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None
def fetch(url):
    if not allowed(url):
        raise ValueError("outside scope")
    with build_opener(NoRedirect()).open(Request(url, headers={"User-Agent": UA}), timeout=15) as r:
        data = r.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise ValueError("size cap")
        return data, r.headers.get_content_type(), r.status
class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []
    def handle_starttag(self, tag, attrs):
        if tag == "a":
            href = dict(attrs).get("href")
            if href:
                self.links.append(href)
def crawl(seeds, limit=50):
    queue, seen, robots, results = list(seeds), set(), {}, []
    while queue and len(seen) < limit:
        url = urldefrag(queue.pop(0))[0]
        if url in seen or not allowed(url):
            continue
        seen.add(url)
        row = {"url": url, "checked_at": datetime.now(timezone.utc).isoformat()}
        try:
            origin = "https://" + urlsplit(url).hostname
            if origin not in robots:
                raw, _, _ = fetch(origin + "/robots.txt")
                rp = RobotFileParser()
                rp.parse(raw.decode("utf-8", "replace").splitlines())
                robots[origin] = rp
                queue.extend(rp.site_maps() or [])
                time.sleep(2)
            rp = robots[origin]
            if not rp.can_fetch(UA, url):
                raise ValueError("robots disallows")
            data, kind, status = fetch(url)
            row.update(http_status=status, sha256=hashlib.sha256(data).hexdigest(), content_type=kind)
            if kind == "text/html":
                parser = Links()
                parser.feed(data.decode("utf-8", "replace"))
                queue.extend(urljoin(url, x) for x in parser.links)
            elif "xml" in kind or url.endswith(".xml"):
                root = ET.fromstring(data)
                queue.extend(e.text for e in root.iter() if e.tag.split("}")[-1] == "loc" and e.text)
        except Exception as exc:
            row["error"] = str(exc)
        results.append(row)
        time.sleep(max(2, (robots.get("https://" + urlsplit(url).hostname).crawl_delay(UA) or 0) if "https://" + urlsplit(url).hostname in robots else 0))
    return {"coverage": "PARTIAL", "remaining_queue": len(queue), "observations": results}
if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--limit", type=int, default=50, choices=range(1, 501))
    p.add_argument("urls", nargs="*", default=["https://lora.ch/", "https://lora.ch/sitemap.xml"])
    a = p.parse_args()
    print(json.dumps(crawl(a.urls, a.limit), indent=2))
