"""Index supplied public RSS metadata without downloading copyrighted audio."""
import argparse, hashlib, json, re
from pathlib import Path
import defusedxml.ElementTree as ET
PATTERN = re.compile(r"\bjesse\s+j(?:ay)?\b|galaxy\s+space\s+night|blue\s+dimension", re.I)
def index(raw, source):
    rows = []
    for item in ET.fromstring(raw).findall("./channel/item"):
        title = item.findtext("title", "")
        description = item.findtext("description", "")
        if not PATTERN.search(title + " " + description):
            continue
        guid = item.findtext("guid") or item.findtext("link") or title
        enclosure = item.find("enclosure")
        rows.append({"id":hashlib.sha256((source+"\n"+guid).encode()).hexdigest(),"title":title,"source":source,"published_raw":item.findtext("pubDate"),"episode_url":item.findtext("link"),"media_url":enclosure.get("url") if enclosure is not None else None,"sha256":None,"status":"METADATA_ONLY"})
    return rows
if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("rss", type=Path)
    p.add_argument("--source", required=True)
    a = p.parse_args()
    with a.rss.open("rb") as f:
        raw = f.read(10_000_001)
    if len(raw) > 10_000_000:
        raise ValueError("size cap")
    print(json.dumps(index(raw, a.source), indent=2))
