"""insight_generator.py - business insights grounded in the query result (Groq)."""
import json
import re

import pandas as pd

from .sql_generator import chat
from .result_analyzer import metric_columns

SAMPLE_ROWS = 20

SYSTEM_PROMPT = """You are a business-intelligence analyst. Using ONLY the query result provided:
- If the result is a single value, answer in one sentence.
- Otherwise give 3-5 concise bullet insights (largest/smallest, trends, concentration, notable gaps), quoting exact numbers from the data.
- Never invent numbers, causes or context that are not in the data.
- Do not speculate about causes, demand, strategy, or business impact. State only observable data patterns.
- If the result was truncated at the row limit, say totals may be incomplete.
- End with one follow-up question using only columns present in the result."""

def _deterministic_summary(
    question: str, df: pd.DataFrame, profile: dict, truncated: bool
) -> str | None:
    numeric_types = df.select_dtypes("number").columns.tolist()
    numeric = metric_columns(numeric_types)
    dates = df.select_dtypes("datetime").columns.tolist()
    categories = [c for c in df.columns if c not in numeric_types and c not in dates]
    if not numeric:
        return "The query returned no numeric business measure to compare."
    if len(numeric) == 1 and not categories:
        if len(df) == 1 and pd.notna(df[numeric[0]].iloc[0]):
            return f"{numeric[0].replace('_', ' ').capitalize()}: **{df[numeric[0]].iloc[0]:,.2f}**."
        return None
    if len(numeric) != 1 or not categories:
        return None

    category, metric = categories[0], numeric[0]
    lowest_requested = bool(re.search(r"\b(lowest|least|smallest|minimum|min)\b", question, re.I))
    ordered = df.dropna(subset=[category, metric]).sort_values(metric, ascending=lowest_requested)
    if ordered.empty:
        return "The query returned no non-null values to compare."
    rows = ordered.head(3)
    label = str(metric).replace("_", " ")
    rank_label = "lowest" if lowest_requested else "highest"
    bullets = [
        f"- **{row[category]}** had the {rank_label} {label}: **{row[metric]:,.2f}**."
        for _, row in rows.head(1).iterrows()
    ]
    if len(rows) > 1:
        bullets.extend(
            f"- **{row[category]}**: **{row[metric]:,.2f}**."
            for _, row in rows.iloc[1:].iterrows()
        )
    if not truncated and len(ordered) > 1 and not lowest_requested:
        bullets.append(f"- **{ordered.iloc[-1][category]}** had the lowest {label}.")
    if truncated:
        bullets.append("- Results reached the row limit; totals may be incomplete.")
    return "\n".join(bullets)


def generate_insights(
    question: str, sql: str, df: pd.DataFrame, profile: dict, truncated: bool = False
) -> str:
    if df.empty:
        return "The query returned no rows. Try broadening the filters or the date range."
    deterministic = _deterministic_summary(question, df, profile, truncated)
    if deterministic:
        return deterministic
    user = (
        f"Question: {question}\n\nSQL:\n{sql}\n\n"
        f"Total rows: {len(df)}{' (TRUNCATED at row limit)' if truncated else ''}\n\n"
        f"Profile:\n{json.dumps(profile, default=str)}\n\n"
        f"First {SAMPLE_ROWS} rows (CSV):\n{df.head(SAMPLE_ROWS).to_csv(index=False)}"
    )
    return chat(
        [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": user}],
        temperature=0.2,
    )
