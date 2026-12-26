# SOP ingestion verification

## Managed state and update order

Run `python -m scripts.ingest_sop_pinecone` from the project root. The approved input directory `data/policy/` must exist. Its supported immediate children are Markdown, text, PDF, CSV and XLSX, with case-insensitive extensions. Nested folders are not scanned. An existing empty directory requests removal of tracked sources. A missing directory raises an error before vector writes or deletes.

The ingestion journal at `data/cache/ingestion_hash_cache.json` binds one index, default namespace and embedding model. OPENAI explicitly uses `text-embedding-ada-002` with 1536 dimensions. LOCAL uses the configured model and the existing 1024-dimension contract. Actual embedding output dimensions remain a provider concern. Model, target or journal format changes require a reviewed migration.

For each changed source:

1. Read the source bytes, calculate SHA-256 and parse a temporary copy of those exact bytes.
2. Reject empty or failed parses while retaining the prior journal and vectors.
3. Generate deterministic vector IDs from source name, content digest and chunk position. Atomically save all intended IDs in the pending journal before remote writes.
4. Upsert all replacement batches, at most 100 documents each.
5. Delete only tracked old or abandoned IDs, in batches of at most 100. No broad metadata deletion is used.
6. Commit the content digest and current IDs only after all remote operations return successfully.

A failed batch can leave partial new vectors visible alongside old vectors. Every intended ID remains journaled for retry. Repeating the same bytes reuses the same IDs. Changing or reverting content after failure removes abandoned IDs after the new upload succeeds. A removed source is forgotten only after deleting its committed and pending IDs. Other successful files can still commit while failed files remain retryable. Any file failure raises `IngestionFailed`, giving the CLI a nonzero exit.

## Journal ownership and migration

Retain the journal with its managed index. A POSIX file lock rejects a second local writer using the same journal path. Atomic temporary-file replacement preserves the previous journal on a failed write. The lock file remains in place to avoid different processes locking different inodes.

Legacy hash-only caches, invalid JSON, malformed entries and target/model mismatches fail closed. No automatic migration or remote inventory reconciliation is implemented. Use a fresh, empty managed index for a first ingestion, or perform a separately reviewed migration that preserves the original journal and remote data. Removing a legacy journal does not migrate or remove its vectors. Lost journals, existing unmanaged vectors, a different Pinecone account using the same index name, and manual remote changes cannot be reconciled by a hash cache.

The lock is local to the shared filesystem path. It cannot coordinate another machine or another journal path. Do not run distributed writers. The journal and Pinecone are separate systems; this protocol offers retry bookkeeping, not a transaction, immediate query consistency, reader isolation or power-loss guarantees. Provider success responses and deterministic-ID upserts are assumed. No attempt is made to roll back partial writes, and no live Pinecone compatibility or consistency check has been performed.

## Offline evidence

Three original-code failure cases were reproduced with controlled adapters: empty parses marked successful, failed deletions forgotten when another source changes, and old vectors deleted before a failed replacement upload.

The offline suite exercises the real text parser through a stateful vector adapter, batch failures after partial remote writes, cleanup retry, removed sources, abandoned generations, reversion, hash/parse snapshots, cache write failures, target mismatch, corruption and local writer exclusion. Existing real Markdown, CSV and XLSX parser tests remain included. All fixtures are synthetic. These tests perform no provider requests or model downloads.

## SQL and outbound boundary review

Static review found a SELECT-prefix check in `src/agent_tools.py`. It does not establish read-only SQL safety, constrain the query to the named view, or replace database grants. Both SQL connection paths disable TLS encryption and trust the server certificate. The legacy loader runs on import and uses `if_exists='replace'`. Do not run it on valuable data. No SQL Server, SQL grant or ODBC behavior was tested.

Agent imports initialize embeddings and retrieval clients. Telemetry results and retrieved SOP text can enter model context. Retrieval queries and embeddings can be sent to hosted providers; the weather tool sends coordinates to Open-Meteo. The reported congestion index is a heuristic based on wind, not observed traffic. Review approved data destinations, database grants, transport configuration and model/tool boundaries before any real fleet data or credentials are used. Agent/UI/runtime hardening remains a later segment.
