"""Normalize an explicitly supplied XMLTV export; never infer a broadcast."""
import argparse, json, re
from datetime import datetime, timezone
import defusedxml.ElementTree as ET

def timestamp(value):
    return datetime.strptime(value, "%Y%m%d%H%M%S %z").astimezone(timezone.utc)
def find(xml, start, end, channel):
    rows = []
    for p in ET.fromstring(xml).findall("programme"):
        if p.get("channel") != channel:
            continue
        a, b = timestamp(p.attrib["start"]), timestamp(p.attrib["stop"])
        title = p.findtext("title", "")
        if a < end and b > start and re.search(r"blue\s*dimension|galaxy\s*space\s*night", title, re.I):
            rows.append({"title":title,"start":a.isoformat(),"end":b.isoformat(),"channel":channel,"status":"METADATA_ONLY"})
    return rows
if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("xml")
    p.add_argument("channel")
    p.add_argument("--start", default="2026-12-10T23:00:00+00:00")
    p.add_argument("--end", default="2026-12-11T05:00:00+00:00")
    a = p.parse_args()
    with open(a.xml, "rb") as f:
        data = f.read(10_000_001)
    if len(data) > 10_000_000:
        raise ValueError("size cap")
    print(json.dumps({"matches":find(data, datetime.fromisoformat(a.start), datetime.fromisoformat(a.end), a.channel),"epg_status":"UNVERIFIED","note":"Source authority requires independent review"}, indent=2))
