"""visualization.py - pick a sensible chart for a result and save it as PNG."""
import os
import uuid
from pathlib import Path

import matplotlib

matplotlib.use("Agg")  # headless
import matplotlib.pyplot as plt
import pandas as pd
from dotenv import load_dotenv

from .result_analyzer import metric_columns

load_dotenv()

OUT_DIR = Path(os.getenv("CHART_OUTPUT_DIR", "outputs/charts"))
MAX_CATS = 20


def _split(df: pd.DataFrame):
    numeric = df.select_dtypes("number").columns.tolist()
    dates = df.select_dtypes("datetime").columns.tolist()
    cats = [c for c in df.columns if c not in numeric and c not in dates]
    return (metric_columns(numeric) if numeric else []), dates, cats


def create_chart(df: pd.DataFrame, title: str = "") -> str | None:
    """Saves a PNG and returns its path, or None when a chart adds no value."""
    if df is None or len(df) < 2:
        return None
    metrics, dates, cats = _split(df)
    fig, ax = plt.subplots(figsize=(9, 5))
    try:
        if dates and metrics:  # trend over time
            d = dates[0]
            data = df.sort_values(d)
            marker = "o" if len(data) <= 24 else None
            if cats and len(metrics) == 1 and df[cats[0]].nunique() <= 6:
                data.pivot_table(
                    index=d, columns=cats[0], values=metrics[0], aggfunc="sum"
                ).plot(ax=ax, marker=marker)
            else:
                data.plot(x=d, y=metrics[:3], ax=ax, marker=marker)
            fig.autofmt_xdate()
        elif cats and metrics:  # comparison across categories
            c = cats[0]
            data = df
            if len(df) > MAX_CATS:
                data = df.nlargest(MAX_CATS, metrics[0])
                title = f"{title} (top {MAX_CATS})"
            horizontal = len(metrics) == 1 and data[c].astype(str).str.len().max() > 12
            data.set_index(c)[metrics[:3]].plot(kind="barh" if horizontal else "bar", ax=ax)
            if horizontal:
                ax.invert_yaxis()
            else:
                plt.setp(ax.get_xticklabels(), rotation=45, ha="right")
        elif len(metrics) >= 2:  # relationship
            df.plot.scatter(x=metrics[0], y=metrics[1], ax=ax)
        elif len(metrics) == 1 and len(df) > 5:  # distribution
            df[metrics[0]].plot.hist(bins=min(20, len(df)), ax=ax)
        else:
            return None
        ax.set_title(title[:90])
        fig.tight_layout()
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        path = OUT_DIR / f"chart_{uuid.uuid4().hex[:8]}.png"
        fig.savefig(path, dpi=150)
        return str(path)
    finally:
        plt.close(fig)
