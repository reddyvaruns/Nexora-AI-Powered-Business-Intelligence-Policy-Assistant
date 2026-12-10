"""result_analyzer.py - compact statistical profile of a query result (JSON-safe)."""
import re

import pandas as pd


def _n(x):
    return None if pd.isna(x) else round(float(x), 2)


def metric_columns(numeric: list) -> list:
    """Numeric columns that are real measures (drops id-like columns when possible)."""
    return [
        c for c in numeric
        if not re.search(r"(^|_)(id|key|code|number|year|date)$", str(c).lower())
    ]


def analyze(df: pd.DataFrame) -> dict:
    profile = {"rows": int(len(df)), "columns": [str(c) for c in df.columns]}
    if df.empty:
        profile["empty"] = True
        return profile

    numeric = df.select_dtypes("number").columns.tolist()
    dates = df.select_dtypes("datetime").columns.tolist()
    cats = [c for c in df.columns if c not in numeric and c not in dates]
    profile["null_cells"] = int(df.isna().sum().sum())

    if numeric:
        profile["numeric"] = {
            str(c): {
                "min": _n(df[c].min()),
                "max": _n(df[c].max()),
                "mean": _n(df[c].mean()),
                "sum": _n(df[c].sum()),
            }
            for c in numeric
        }
    if cats:
        profile["categorical"] = {
            str(c): {
                "unique": int(df[c].astype(str).nunique()),
                "top": {str(k): int(v) for k, v in df[c].astype(str).value_counts().head(5).items()},
            }
            for c in cats
        }
    if dates:
        profile["dates"] = {
            str(c): {"start": str(df[c].min()), "end": str(df[c].max())} for c in dates
        }

    measures = metric_columns(numeric) if numeric else []

    if dates and measures and len(df) >= 2:  # trend over time
        d, m = dates[0], measures[0]
        ordered = df.sort_values(d)[[d, m]].dropna().reset_index(drop=True)
        if len(ordered) >= 2:
            first, last = ordered[m].iloc[0], ordered[m].iloc[-1]
            peak = ordered.loc[ordered[m].idxmax()]
            trend = {
                "date_column": str(d),
                "metric": str(m),
                "first": _n(first),
                "last": _n(last),
                "peak_date": str(peak[d]),
                "peak_value": _n(peak[m]),
            }
            if first != 0:
                trend["change_pct"] = _n((last - first) / abs(first) * 100)
            profile["trend"] = trend

    if cats and measures and len(df) > 1:  # concentration
        c, m = cats[0], measures[0]
        values = df[m].dropna()
        if (values >= 0).all() and values.sum() > 0:
            top = df.nlargest(3, m)
            profile["top_contributors"] = {
                "by": str(c),
                "metric": str(m),
                "items": {str(r[c]): _n(r[m]) for _, r in top.iterrows()},
                "share_of_total_pct": _n(top[m].sum() / values.sum() * 100),
            }
    return profile
