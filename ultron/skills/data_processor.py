"""Data Processing skill for ULTRON using pandas, numpy, and matplotlib."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import matplotlib
import pandas as pd

matplotlib.use("Agg")
import matplotlib.pyplot as plt


def _load_dataframe(path: Path) -> pd.DataFrame:
    ext = path.suffix.lower()
    if ext == ".csv":
        try:
            return pd.read_csv(path)
        except UnicodeDecodeError:
            return pd.read_csv(path, encoding="latin1", encoding_errors="replace")
    if ext == ".tsv":
        try:
            return pd.read_csv(path, sep="\t")
        except UnicodeDecodeError:
            return pd.read_csv(path, sep="\t", encoding="latin1", encoding_errors="replace")
    if ext in (".xlsx", ".xls"):
        return pd.read_excel(path)
    if ext == ".json":
        raw_txt = path.read_text(encoding="utf-8", errors="replace").strip()
        if not raw_txt:
            raise ValueError("JSON dataset file is empty.")
        raw = json.loads(raw_txt)
        if isinstance(raw, dict):
            return pd.json_normalize(raw)
        if isinstance(raw, list):
            return pd.DataFrame(raw)
        raise ValueError("JSON dataset must be an object or array of records.")
    if ext == ".jsonl":
        return pd.read_json(path, lines=True)
    raise ValueError(f"Unsupported structured dataset extension: '{ext}'")


def profile_dataset(file_path: str, output_dir: str) -> dict[str, Any]:
    """Analyze a dataset (CSV/TSV/JSON/Excel) or text file and optionally generate a summary chart."""
    if not file_path or not isinstance(file_path, str) or not file_path.strip():
        return {"ok": False, "message": "File path is required."}
    p = Path(file_path.strip().strip('"').strip("'")).expanduser()
    if not p.is_file():
        return {"ok": False, "message": f"File not found: {p}"}

    if p.suffix.lower() in {".txt", ".log", ".md"}:
        text = p.read_text(encoding="utf-8", errors="replace")
        lines = text.splitlines()
        words = len(text.split())
        return {
            "ok": True,
            "kind": "text",
            "file": str(p),
            "lines": len(lines),
            "words": words,
            "chars": len(text),
            "preview": "\n".join(lines[:10]),
        }

    try:
        df = _load_dataframe(p)
    except Exception as exc:
        return {"ok": False, "message": f"Could not load '{p.name}': {exc}"}

    rows, cols = df.shape
    null_counts = {str(k): int(v) for k, v in df.isna().sum().items() if int(v) > 0}
    dtypes = {str(k): str(v) for k, v in df.dtypes.items()}

    numeric_cols = df.select_dtypes(include="number").columns.tolist()
    numeric_summary: dict[str, dict[str, float]] = {}
    if numeric_cols and rows > 0:
        desc = df[numeric_cols].replace([float("inf"), float("-inf")], float("nan")).describe().round(3)

        def _safe_num(val: Any) -> float:
            try:
                f_v = float(val)
                return f_v if pd.notna(f_v) and abs(f_v) != float("inf") else 0.0
            except (TypeError, ValueError):
                return 0.0

        for col in numeric_cols[:8]:
            numeric_summary[str(col)] = {
                "mean": _safe_num(desc.loc["mean", col]) if "mean" in desc.index else 0.0,
                "min": _safe_num(desc.loc["min", col]) if "min" in desc.index else 0.0,
                "max": _safe_num(desc.loc["max", col]) if "max" in desc.index else 0.0,
                "std": _safe_num(desc.loc["std", col]) if "std" in desc.index else 0.0,
            }

    chart_path = ""
    finite_series = (
        pd.to_numeric(df[numeric_cols[0]], errors="coerce")
        .replace([float("inf"), float("-inf")], pd.NA)
        .dropna()
        if numeric_cols and rows > 0
        else pd.Series(dtype=float)
    )
    has_finite_numeric = bool(numeric_cols and rows > 0 and finite_series.shape[0] > 0)
    if has_finite_numeric:
        out_dir = Path(output_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        chart_file = out_dir / f"{p.stem}_summary.png"
        try:
            fig, ax = plt.subplots(figsize=(7, 4))
            col0 = numeric_cols[0]
            finite_series.head(50).plot(kind="hist" if rows > 10 else "bar", ax=ax, color="#00d4ff", edgecolor="#0f172a")
            ax.set_title(f"{p.name} — {col0}")
            ax.set_facecolor("#0f172a")
            fig.patch.set_facecolor("#0f172a")
            ax.tick_params(colors="#e2e8f0")
            ax.title.set_color("#e2e8f0")
            ax.xaxis.label.set_color("#e2e8f0")
            ax.yaxis.label.set_color("#e2e8f0")
            fig.tight_layout()
            fig.savefig(chart_file, dpi=130)
            plt.close(fig)
            chart_path = str(chart_file)
        except Exception:
            plt.close("all")

    if rows > 0:
        try:
            dup_count = int(df.duplicated().sum())
        except TypeError:
            dup_count = int(df.astype(str).duplicated().sum())
    else:
        dup_count = 0

    return {
        "ok": True,
        "kind": "tabular",
        "file": str(p),
        "rows": rows,
        "columns": cols,
        "duplicate_rows": dup_count,
        "column_names": [str(c) for c in df.columns],
        "dtypes": dtypes,
        "missing_values": null_counts,
        "numeric_summary": numeric_summary,
        "sample_rows": df.head(5).astype(object).where(pd.notna(df.head(5)), None).to_dict(orient="records"),
        "chart_path": chart_path,
    }


def convert_dataset(source_path: str, target_format: str, output_dir: str) -> dict[str, Any]:
    """Convert a dataset between CSV, JSON, and Excel formats."""
    if not source_path or not isinstance(source_path, str) or not source_path.strip():
        return {"ok": False, "message": "Source file path is required."}
    src = Path(source_path.strip().strip('"').strip("'")).expanduser()
    if not src.is_file():
        return {"ok": False, "message": f"Source file not found: {src}"}

    fmt = target_format.lower().strip().lstrip(".")
    if fmt not in {"csv", "json", "xlsx"}:
        return {"ok": False, "message": f"Unsupported target format '{target_format}'. Use csv, json, or xlsx."}

    try:
        df = _load_dataframe(src)
        out_dir = Path(output_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        dest = out_dir / f"{src.stem}_converted.{fmt}"
        if fmt == "csv":
            df.to_csv(dest, index=False, encoding="utf-8")
        elif fmt == "json":
            df.to_json(dest, orient="records", indent=2)
        else:
            df.to_excel(dest, index=False)
        return {
            "ok": True,
            "source": str(src),
            "output_file": str(dest),
            "rows": len(df),
            "columns": len(df.columns),
            "message": f"Converted {src.name} ({len(df)} rows) -> {dest}",
        }
    except Exception as exc:
        return {"ok": False, "message": f"Conversion failed: {exc}"}
