# Cold Chain Logistics AI Assistant

An Academy FDE prototype that combines a SQL Server fleet view, weather lookup and Pinecone SOP retrieval through a LangGraph dispatcher console.

![Cold Chain architecture](docs/images/architecture.png)

## Local verification

Python 3.12:

```sh
python -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-verification.txt
python -m unittest discover -s tests -v
```

These checks need no credentials, database, model download or external requests. They exercise real Markdown, text, CSV and XLSX parsing, plus controlled Pinecone lifecycle and stateful ingestion adapters. They cover partial uploads, deletion retries, content changes, cache persistence and local writer exclusion.

## SOP ingestion startup

`python -m scripts.ingest_sop_pinecone` is the supported ingestion entry point from the project root. Importing the module performs no provider calls, model loading or cache writes. Before embeddings or data clients are created, startup checks the requested dimension and cosine metric. An incompatible existing index raises an error and is preserved. A missing index is created once. Readiness polling has a 60 second deadline and SDK requests have a separate 10 second transport timeout. Choose another index or perform a separately reviewed migration for incompatible data.

Live ingestion additionally needs the dependencies in `requirements.txt`, `PINECONE_API_KEY`, optional OpenAI credentials for `Embeddings_model=OPENAI`, and approved policy documents under `data/policy/`. The default LOCAL mode uses `BAAI/bge-m3` and needs model weights. Full provider and local-model dependency installation has not been verified. No configured environment, policy sample, raw dataset or ingestion cache is included in this working copy.

Incremental ingestion uses a local journal and uploads replacements before deleting tracked old IDs. Empty parses and remote failures remain retryable. Legacy caches require a reviewed migration; do not discard them. First ingestion requires an empty managed target. See [ingestion verification](docs/INGESTION_VERIFICATION.md) for recovery steps, migration limits and SQL/outbound boundaries.

The SQL Server setup script expects an operator-supplied SQLCMD `AgentPassword` variable. It creates database principals and grants and must be reviewed before execution. The legacy CSV loader replaces its target table. No SQL setup or data load was executed during offline verification.

## Status and scope

The implementation includes non-destructive SOP startup and retryable incremental ingestion, with an offline parser/lifecycle/journal foundation. [Delivery handoff](docs/DELIVERY_HANDOFF.md) and [delivery plan](docs/DELIVERY_PLAN.md) tracks the segments and validation limits. Missing-configuration UI startup is checked with the actual Streamlit script. Configured SQL tools, live providers and model routing remain unverified. Ingestion has no distributed transaction or reader isolation.

## Attribution and rights

Source: Krish Naik Academy Cold Chain Logistics resources and [nimowhyca/cold-chain-logistics-FDE-Project](https://github.com/nimowhyca/cold-chain-logistics-FDE-Project). Original source attribution is retained. No redistribution license was identified in the acquired archive or upstream repository metadata. Published on the repository owner's explicit instruction. No new license is asserted for upstream material.

The upstream dataset reference is retained in `data/source/data.txt`; dataset rights are separate from source rights. Course PDFs, the example policy, dataset, runtime cache and upstream deployment workflow remain outside this working copy.
