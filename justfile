ARCHIFY := env_var_or_default("ARCHIFY", "/home/vimkim/.agents/skills/archify")

[private]
default:
    @just --list

# Install Python dependencies with uv
sync:
    uv sync

# Fetch ~2,200 US common stocks into SQLite OLTP and Parquet OLAP
ingest:
    uv run skewness-horizon ingest --limit 2200

# Fetch 100 US common stocks for a quick local smoke run
ingest-sample:
    uv run skewness-horizon ingest --limit 100

# Run DuckDB OLAP analysis, Monte Carlo proof, and regime tests
analyze:
    uv run skewness-horizon analyze

# Render 2026 verification figures into reports/figures/
plot:
    uv run skewness-horizon plot

# Run systems scaling benchmark and render breakdown chart
benchmark:
    uv run skewness-horizon benchmark

# Run OLAP analysis and regenerate all figures
reproduce:
    uv run skewness-horizon analyze
    uv run skewness-horizon plot

# Show SQLite catalog and Parquet OLAP dataset status
status:
    uv run skewness-horizon status

# Run unit and integration tests
test:
    uv run pytest -q

# Run ruff linter
lint:
    uv run ruff check src tests utils

# Format Python source and tests
fmt:
    uv run ruff format src tests utils

# Verify archived-2017-mcgill checksums and git snapshot tag
verify-archive:
    uv run python utils/verify-archive.py

# Mark archived-2017-mcgill read-only (run on main checkout after merge)
lock-archive:
    chmod -R a-w archived-2017-mcgill

# Regenerate light/dark Archify README SVGs
readme-diagrams:
    ARCHIFY={{ ARCHIFY }} bash utils/render-readme-diagrams.sh

# Run lint, tests, and archive integrity checks
check:
    uv run ruff check src tests utils
    uv run pytest -q
    uv run python utils/verify-archive.py
