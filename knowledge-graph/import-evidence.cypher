// Supply $records as a validated array of metadata-only records.
UNWIND $records AS row
WITH row WHERE row.status = 'METADATA_ONLY' AND row.id IS NOT NULL AND row.source IS NOT NULL
MERGE (e:LoRaEvidence {id: row.id})
ON CREATE SET e.title = row.title, e.status = row.status, e.recordedDate = row.date
MERGE (s:LoRaSource {url: row.source})
MERGE (e)-[:REFERENCES_SOURCE]->(s);
