"""Central filesystem paths and constants for the skewness-horizon pipeline."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Paths:
    """Resolved project paths anchored at a repository root."""

    root: Path

    @classmethod
    def from_root(cls, root: Path | None = None) -> Paths:
        """Resolve paths from an explicit root or auto-detect the repo root."""
        if root is not None:
            return cls(root=root.resolve())
        cwd = Path.cwd().resolve()
        for candidate in (cwd, *cwd.parents):
            if (candidate / "pyproject.toml").is_file():
                return cls(root=candidate)
        return cls(root=Path(__file__).resolve().parents[2])

    @property
    def archive_dir(self) -> Path:
        return self.root / "archived-2017-mcgill"

    @property
    def data_dir(self) -> Path:
        return self.root / "data"

    @property
    def oltp_db(self) -> Path:
        return self.data_dir / "oltp" / "catalog.sqlite"

    @property
    def batches_dir(self) -> Path:
        return self.data_dir / "olap" / "batches"

    @property
    def prices_parquet(self) -> Path:
        return self.data_dir / "olap" / "prices.parquet"

    @property
    def analytics_duckdb(self) -> Path:
        return self.data_dir / "olap" / "analytics.duckdb"

    @property
    def reports_dir(self) -> Path:
        return self.root / "reports"

    @property
    def figures_dir(self) -> Path:
        return self.reports_dir / "figures"

    @property
    def results_json(self) -> Path:
        return self.reports_dir / "results_2026.json"

    @property
    def benchmark_json(self) -> Path:
        return self.reports_dir / "benchmark_2026.json"

    def ensure_dirs(self) -> None:
        """Create writable runtime directories if they do not exist."""
        self.oltp_db.parent.mkdir(parents=True, exist_ok=True)
        self.batches_dir.mkdir(parents=True, exist_ok=True)
        self.figures_dir.mkdir(parents=True, exist_ok=True)
