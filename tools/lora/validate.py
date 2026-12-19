"""Fail closed on unsupported claims in the provisional ledger."""
import json
from pathlib import Path
def validate(data):
    if data["schema_version"] != 1 or data["epg"]["status"] != "UNVERIFIED":
        raise ValueError("unexpected schema or unverified EPG promotion")
    seen = set()
    for row in data["records"]:
        if not row["id"] or row["id"] in seen or row["status"] != "METADATA_ONLY" or row["sha256"] is not None or not row["source"].startswith("https://"):
            raise ValueError("invalid evidence row")
        seen.add(row["id"])
    if not seen:
        raise ValueError("empty ledger")
if __name__ == "__main__":
    validate(json.loads(Path("evidence/lora/lora-evidence.json").read_text()))
    print("Provisional ledger valid")
