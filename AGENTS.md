# Repository Guidance

Solo Tier 1 personal repository preserving a 2017 McGill FINE 547 undergraduate research project alongside its 2026 Python OLTP/OLAP revalidation.

## Immutable 2017 Archive

Treat `archived-2017-mcgill/` and Git tag `archive-2017-original` as read-only primary historical evidence. Keep every file inside `archived-2017-mcgill/` (including `test.txt` and macOS `Icon\r`) unchanged, and run `just verify-archive` after repository edits. Unlock permissions only if explicitly instructed to repair archive metadata, never to alter original artifacts.

## Context Pointers

- Read [docs/critique-2017.md](docs/critique-2017.md) before modifying replication logic or interpreting the 2017 MATLAB bug (`IHlimit = 10` capping at 256 days while plotting 2..10).
- Read [docs/revalidation-2026.md](docs/revalidation-2026.md) before summarizing 2026 findings, Monte Carlo proofs, or log-vs-simple return skewness behavior.
- Read [docs/retrospective-2017-2026.md](docs/retrospective-2017-2026.md) before citing systems-scaling benchmarks or the author's 2017-to-2026 engineering history.
- Read [assets/readme/source/how-it-works.json](assets/readme/source/how-it-works.json) and run `just readme-diagrams` after changing pipeline stages or file entry points.

## Runtime & Data Conventions

- Pin Python 3.12 via `.python-version` so `uv` installs prebuilt wheels for `duckdb`, `pyarrow`, `numpy`, and `scipy` rather than building from source on Python 3.15+.
- Keep OLTP state (`data/oltp/catalog.sqlite` for universe discovery, resumable ingest logs, and experiment metrics) separate from OLAP storage (`data/olap/prices.parquet` and `data/olap/analytics.duckdb` for columnar returns and regime aggregation).
- Fetch free market data from NASDAQ Trader symbol directories and `yfinance`; avoid Stooq endpoints, which gate automated HTTP requests behind a JavaScript proof-of-work challenge.
- Keep raw databases and Parquet shards git-ignored under `data/`; commit reproducible outputs under `reports/results_2026.json`, `reports/benchmark_2026.json`, and `reports/figures/*.png`.
- Use `just --list` for current project commands (`just check`, `just reproduce`, `just verify-archive`).
