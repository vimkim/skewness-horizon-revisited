<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./assets/readme/hero-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset="./assets/readme/hero-light.svg">
    <img src="./assets/readme/hero-light.svg" width="100%" alt="skewness-horizon: 2017 McGill FINE 547 archive and 2026 OLTP/OLAP revalidation">
  </picture>
</p>

<p align="center"><strong>English</strong> · <a href="./README.ko.md">한국어</a></p>

This repository preserves my 2017 McGill University FINE 547 undergraduate research project (`archived-2017-mcgill/`) and revalidates its empirical claims in 2026 with `uv`, `just`, SQLite (OLTP), and DuckDB over ZSTD Parquet (OLAP). It tests whether individual U.S. stock log returns lose skewness at the theoretical $1/\sqrt{n}$ rate across longer investment horizons.

## How it works

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./assets/readme/how-it-works-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset="./assets/readme/how-it-works-light.svg">
    <img src="./assets/readme/how-it-works-light.svg" width="100%" alt="skewness-horizon dataflow from NASDAQ Trader and yfinance into SQLite OLTP and DuckDB OLAP">
  </picture>
</p>

`skewness-horizon` discovers U.S. common stocks from NASDAQ Trader symbol directories, stores universe metadata and resumable batch runs in SQLite, and writes adjusted daily OHLCV bars from `yfinance` into ZSTD-compressed Parquet. DuckDB computes log returns, simple returns, and 21-day market volatility regimes in SQL, then passes grouped arrays to the statistical engine for exact 2017 replication, Monte Carlo noise-trap checks, and balanced-cohort decay tests. The 2017 MATLAB code, paper PDF, and original figures stay untouched in `archived-2017-mcgill/` under SHA-256 verification.

## Quickstart

```sh
uv sync
just ingest-sample
just reproduce
```

Run `just --choose` to pick any workflow interactively (`just ingest` fetches the full ~2,200-ticker universe).

## Key findings (2017 vs 2026)

| Item | 2017 original (MATLAB) | 2026 revalidation (SQLite + DuckDB) |
|---|---|---|
| Dataset | Quandl Wiki EOD (3,194 firms, 15,153,834 rows) | NASDAQ + `yfinance` (2,192 firms, 12,906,385 rows) |
| End-to-end runtime | 140.5 min (120m prep + 20m load + 30s compute) | 10.36 s on `iusefedorabtw` (813.6x faster) |
| Exact 2017 `is1` / `is4` proportion | 48.89% / 41.95% | 50.46% / 43.76% (at 256d code limit) |
| Pure i.i.d. Normal under 2017 `is1` | Not tested | 6.20% (proves severe small-sample noise trap) |
| Balanced cohort $\lvert G_1 \rvert$ log2 slope (1d to 256d) | Not tested (theoretical i.i.d. = -0.50) | +0.0408 overlapping (+0.0575 non-overlapping) |
| Simple return median skewness (1d to 512d) | Not tested | +0.3223 to +1.2074 (97.1% positive at 512d) |

The headline direction matches 2017, but the proof changed. On its own, the 2017 proportion test could not prove that stock returns are non-i.i.d.: halving sample size at each doubling horizon makes sample-skewness standard error grow as $\sqrt{n}$ while the $1/\sqrt{n}$ signal shrinks (so even a pure i.i.d. normal process passes `is1` only 6.20% of the time), and `main.m` set `IHlimit = 10` with `NaN(1, IHlimit-1)` and `plot(2:length+1, ...)`, capping the actual horizon at 256 trading days while mislabeling it as 1024 days in `main.pdf`. Removing both flaws on a balanced 1,535-firm cohort does prove that U.S. stock log returns are non-i.i.d.: unlike pure i.i.d. draws whose signed skewness decays cleanly as $1/\sqrt{n}$, real median signed skewness more than doubles from -0.2189 (1d) to -0.5133 (32d) across well-populated horizons (Z-score 12.35 to 3.33, $\lvert G_1 \rvert$ peaking at 0.5555, +0.0408 log2 slope, +0.2562 winsorized). Meanwhile, the 2017 hypothesis that calm markets recover $1/\sqrt{n}$ decay fails (+0.0351 slope even in the lowest-volatility regime), and simple compounded returns diverge sharply positive (+1.2074 median skewness at 512 days, 97.1% positive).

<p align="center">
  <img src="./reports/figures/fig2_sampling_noise_trap.png" width="49%" alt="2017 vs 2026 vs Monte Carlo i.i.d. sampling noise trap comparison">
  <img src="./reports/figures/fig3_log_vs_simple_decay.png" width="49%" alt="Balanced cohort skewness decay vs 1/sqrt(n) and log vs simple returns">
</p>

- Original 2017 paper: [archived-2017-mcgill/main.pdf](./archived-2017-mcgill/main.pdf)
- 2017 paper and MATLAB audit (Korean): [docs/critique-2017.md](./docs/critique-2017.md)
- 2026 empirical revalidation report (Korean): [docs/revalidation-2026.md](./docs/revalidation-2026.md)
- 2017 to 2026 systems retrospective and scaling breakdown (Korean): [docs/retrospective-2017-2026.md](./docs/retrospective-2017-2026.md)

## Usage and commands

| Command | Purpose |
|---|---|
| `just ingest` | Download up to 2,200 U.S. common stocks (resumable via SQLite) |
| `just analyze` | Run DuckDB OLAP queries, Monte Carlo proof, and regime tests |
| `just plot` | Render all four figures under `reports/figures/` |
| `just benchmark` | Run systems scaling benchmark (algorithm, storage, threads) |
| `just status` | Inspect SQLite catalog counts and Parquet dataset size |
| `just verify-archive` | Check `archived-2017-mcgill/SHA256SUMS` and tag `archive-2017-original` |
| `just check` | Run `ruff`, `pytest`, and archive integrity verification |

## Archive integrity

The 2017 McGill FINE 547 files (`main.pdf`, `main.m`, `makeFirmsByTicker.m`, `double_ih.m`, original plots, `README.md`, `test.txt`, and macOS `Icon\r`) live untouched inside `archived-2017-mcgill/` and at Git tag `archive-2017-original`. Verify checksums anytime with `just verify-archive`, and read provenance notes in [archived-2017-mcgill/ARCHIVE_NOTES.md](./archived-2017-mcgill/ARCHIVE_NOTES.md).

## Development and license

Python 3.12 is pinned in `.python-version` for prebuilt `duckdb`, `pyarrow`, `numpy`, and `scipy` wheels. Run `just check` before committing changes, and run `just readme-diagrams` if you update pipeline stages in [assets/readme/source/how-it-works.json](./assets/readme/source/how-it-works.json). Source code and documentation are released under the MIT License; see [archived-2017-mcgill/ARCHIVE_NOTES.md](./archived-2017-mcgill/ARCHIVE_NOTES.md) for historical attribution.
