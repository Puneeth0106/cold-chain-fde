# Delivery plan

Three distinct work dates. At most four opened workflow PRs including closed PRs. PRs are not a quota. No publication until source redistribution scope is resolved.

1. Day 1, December 25: verify archive and selected source integrity, inspect source rights and GitHub duplicates, preserve indexes on incompatible configuration, bound readiness polling, defer initialization and verify actual parsers. Local foundation; zero PRs.
2. Day 2, December 26 or later: inspect incremental ingestion failures, cache publication and deletion semantics. Reproduce real defects and bundle fixes with regressions and docs. Examine agent SQL and outbound data boundaries before runtime use.
3. Day 3, later distinct date: runtime/integration/container checks where possible, final project docs, warranted implementation diagram and handoff. No live-service claims without direct evidence.

## Day 1 evidence

Controlled execution of the original provisioning section showed that a mismatched index was deleted and recreated, and that an unready existing index was attached immediately. The new startup preserves incompatible indexes, rejects wrong metrics and incomplete metadata, waits for explicit readiness and stops at a deadline. Provider failures propagate without replacement. Index data clients, embedding models and cache creation occur only after successful setup.

Tests cover non-destructive lifecycle transitions with fake provider adapters and a deterministic clock, import safety, downstream startup gating, and actual Markdown/text/CSV/XLSX parsers with synthetic fixtures. No production credentials, sample cargo data or original policy are used.

## Pending limits

- Polling deadlines cannot cancel an in-flight SDK request; the SDK has its own transport timeout and retry behavior. No live Pinecone or SDK endpoint compatibility test.
- Existing ingestion can delete documents before replacements succeed. Cache bookkeeping, failed deletion retry, empty parses, concurrent writes and cross-service consistency are deferred to Day 2. Do not run it on valuable indexes yet.
- SQL tool prefix checks do not establish safe read-only SQL execution. TLS settings, ODBC runtime, database grants and destructive legacy table replacement need review.
- Agent imports still initialize providers. Graph routing, tool cycles, checkpoint isolation, UI audit writes and model/provider dependencies remain unverified.
- No live SQL Server, OpenAI, Pinecone, HuggingFace, Ollama, weather API, full application, container, deployment, hosted CI or PDF parser fixture validation.
- Source, policy and dataset redistribution permission unresolved. Repository target absent at audit; no branches, commits or PRs existed there to inspect.
