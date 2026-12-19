# LoRa evidence module (v0.1.0)
Provisional metadata transcribed from the prior audit, not independently reverified in this change. No current broadcast or audio authenticity claim. 97.5 MHz is a branding motif. No internal runbook data.

Run from repository root:
- python3 tools/lora/validate.py
- python3 -m unittest discover -s tests/evidence -v
- python3 tools/lora/crawler.py --limit 50
- python3 tools/lora/epg.py public.xml CHANNEL_ID
- python3 tools/lora/archive.py public.rss --source HTTPS_SOURCE_URL

Crawler is bounded, HTTPS allowlisted, robots-aware and stops on redirects; inaccessible robots files fail closed. It records response hashes but not original audio hashes. XMLTV and RSS adapters require locally supplied public exports; actual LoRa EPG endpoint remains unknown. Neo4j schema and parameterized import are supplied, not executed. DCO and live verification remain release gates.

Dependency: defusedxml==0.7.1. XML parsing runs via defusedxml.ElementTree instead of the stdlib (Semgrep rule python.lang.security.use-defused-xml). Install: python3 -m pip install defusedxml==0.7.1
