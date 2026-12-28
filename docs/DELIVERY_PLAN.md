# Delivery plan

Three distinct work dates. At most four opened workflow PRs including closed PRs. PRs are not a quota. Public publication explicitly requested by the repository owner; upstream attribution retained and no new license asserted.

1. Day 1, December 25: verify archive and selected source integrity, inspect source rights and GitHub duplicates, preserve indexes on incompatible configuration, bound readiness polling, defer initialization and verify actual parsers. Local foundation; zero PRs.
2. Day 2, December 26: reproduce empty-parse, deletion-retry and delete-before-upsert defects. Deliver journaled exact-ID recovery, snapshot parsing, atomic cache publication and local writer exclusion with regressions and documentation. Review SQL and outbound data boundaries statically.
3. Day 3, December 28: runtime/integration/container checks where possible, final project docs, warranted implementation diagram and handoff. No live-service claims without direct evidence.

## Day 1 evidence

Controlled execution of the original provisioning section showed that a mismatched index was deleted and recreated, and that an unready existing index was attached immediately. The new startup preserves incompatible indexes, rejects wrong metrics and incomplete metadata, waits for explicit readiness and stops at a deadline. Provider failures propagate without replacement. Index data clients, embedding models and cache creation occur only after successful setup.

Tests cover non-destructive lifecycle transitions with fake provider adapters and a deterministic clock, import safety, downstream startup gating, and actual Markdown/text/CSV/XLSX parsers with synthetic fixtures. No production credentials, sample cargo data or original policy are used.

## Pending limits

- Polling deadlines cannot cancel an in-flight SDK request; the SDK has its own transport timeout and retry behavior. No live Pinecone or SDK endpoint compatibility test.
- Incremental ingestion is locally verified with controlled adapters. Partial new vectors can be visible before completion; no distributed transaction or reader isolation. Legacy caches require reviewed migration; missing journals and unmanaged vectors cannot be reconciled. Local lock coverage requires the same filesystem and cache path. See [ingestion verification](INGESTION_VERIFICATION.md).
- SQL tool prefix checks do not establish safe read-only SQL execution. TLS settings, ODBC runtime, database grants and destructive legacy table replacement need review.
- Agent imports still initialize providers. Graph routing, tool cycles, checkpoint isolation, UI audit writes and model/provider dependencies remain unverified.
- No live SQL Server, OpenAI, Pinecone, HuggingFace, Ollama, weather API, configured full application, container or deployment validation. Offline checks include a real synthetic PDF fixture.
- Source published on explicit owner instruction. Example policy and dataset remain excluded; no new upstream license is asserted.

## Day 2 evidence

Three original-code failure cases reproduced. The journal records intended IDs before network writes, retains failures and commits digests after upload and exact-ID cleanup. Regression tests exercise real text parsing, partial batches, changed/reverted retries, deletion failures, snapshot consistency, atomic replacement and single-writer exclusion. SQL and outbound behavior were reviewed statically; no real fleet data or credentials were used. Day 3 performs runtime/integration checks, a useful UI startup fix and the final handoff.
