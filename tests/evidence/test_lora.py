import json
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools/lora"))
import archive, crawler, epg, validate

class TestEvidence(unittest.TestCase):
    def test_scope(self):
        self.assertTrue(crawler.allowed("https://lora.ch/"))
        for url in ["http://lora.ch/", "https://lora.ch.evil.test/", "https://lora.ch:8000/", "https://user@lora.ch/"]:
            self.assertFalse(crawler.allowed(url))
    def test_archive(self):
        rows = archive.index(b"<rss><channel><item><title>Jesse Jay</title><guid>1</guid></item><item><title>Other</title></item></channel></rss>", "https://example.org/feed")
        self.assertEqual(len(rows), 1)
        self.assertIsNone(rows[0]["sha256"])
    def test_epg(self):
        xml = b'<tv><programme channel="lora" start="20261211000000 +0100" stop="20261211060000 +0100"><title>Blue Dimension</title></programme></tv>'
        a = datetime(2026,12,10,23,tzinfo=timezone.utc)
        b = datetime(2026,12,11,5,tzinfo=timezone.utc)
        self.assertEqual(len(epg.find(xml,a,b,"lora")),1)
        self.assertEqual(epg.find(xml,a,b,"other"),[])
    def test_ledger(self):
        data=json.loads(Path("evidence/lora/lora-evidence.json").read_text())
        validate.validate(data)
        data["epg"]["status"]="EPG_CONFIRMED"
        with self.assertRaises(ValueError):
            validate.validate(data)
if __name__ == "__main__":
    unittest.main()
