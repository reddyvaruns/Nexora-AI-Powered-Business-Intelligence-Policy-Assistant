"""Create locally stored PDF and Excel reports from completed orchestration results."""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import json
import math
import os
from pathlib import Path
import re
import time
import uuid
from xml.sax.saxutils import escape

from monitoring.events import record_event

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_REPORT_DIR = PROJECT_ROOT / "data" / "generated_reports"
REPORT_HISTORY = PROJECT_ROOT / "outputs" / "report_history.jsonl"
NUMBER_TOKEN = re.compile(r"(?<![\w.])[-+]?\d[\d,]*(?:\.\d+)?%?(?![\w.])")
CITATION_TOKEN = re.compile(r"\[(\d+)\]")


class ReportValidationError(ValueError):
    """Raised when a report is not backed by completed, validated tool output."""


def _json_safe(value):
    if isinstance(value, (datetime,)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    if hasattr(value, "item"):
        try:
            return value.item()
        except Exception:
            pass
    raise TypeError(f"Unsupported report value: {type(value).__name__}")


def _plain(value) -> str:
    text = str(value if value is not None else "")
    return text.encode("latin-1", errors="replace").decode("latin-1")


def _numeric_values(value, output: set[Decimal]) -> None:
    if isinstance(value, bool) or value is None:
        return
    if isinstance(value, (int, float, Decimal)):
        try:
            number = Decimal(str(value))
            if number.is_finite():
                output.add(number.normalize())
        except InvalidOperation:
            return
    elif isinstance(value, dict):
        for child in value.values():
            _numeric_values(child, output)
    elif isinstance(value, list):
        for child in value:
            _numeric_values(child, output)


def _has_numeric_support(value: Decimal, source_values: set[Decimal], percent: bool) -> bool:
    possibilities = {value}
    if percent:
        possibilities.add(value / Decimal(100))
    return any(candidate.normalize() in source_values for candidate in possibilities)


def _verify_findings(text: str, evidence: dict) -> tuple[str, list[str]]:
    """Keep only finding lines whose numeric claims occur in raw SQL evidence."""
    source_values: set[Decimal] = set()
    analysis = evidence.get("analysis", {})
    numeric = analysis.get("numeric", {}) if isinstance(analysis, dict) else {}
    measure_names = {str(name) for name in numeric if not re.search(r"(?:^|_)(?:id|key|code|number|year|date)$", str(name).lower())}
    rows = evidence.get("rows", [])
    if measure_names:
        _numeric_values([{name: row.get(name) for name in measure_names} for row in rows if isinstance(row, dict)], source_values)
    else:
        measured_rows = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            measured_rows.append({
                name: value for name, value in row.items()
                if not re.search(r"(?:^|_)(?:id|key|code|number|year|date)$", str(name).lower())
            })
        _numeric_values(measured_rows, source_values)
    if isinstance(analysis, dict):
        # Use numeric statistics derived from the query result, not incidental
        # metadata such as the number of rows or null cells.
        vetted_analysis = {key: analysis.get(key) for key in ("trend", "top_contributors")}
        vetted_analysis["numeric"] = {key: value for key, value in numeric.items() if key in measure_names}
        _numeric_values(vetted_analysis, source_values)
    warnings: list[str] = []
    kept: list[str] = []
    for line in (text or "").splitlines():
        # Citation numbers identify sources; they are validated separately.
        without_citations = CITATION_TOKEN.sub("", line)
        unsupported = []
        for token in NUMBER_TOKEN.findall(without_citations):
            is_percent = token.endswith("%")
            cleaned = token.rstrip("%").replace(",", "")
            try:
                number = Decimal(cleaned)
            except InvalidOperation:
                continue
            if not _has_numeric_support(number, source_values, is_percent):
                unsupported.append(token)
        if unsupported:
            warnings.append(f"Excluded a finding with unsupported numeric claim(s): {', '.join(unsupported)}")
        elif line.strip():
            kept.append(line)
    if not kept and text.strip():
        kept = ["The generated findings contained numeric claims that could not be verified against the returned SQL evidence; see the Business Data sheet for source values."]
    return "\n".join(kept), warnings


def _validated_citations(trace: dict, rag: dict) -> list[dict]:
    answer = rag.get("answer", "") if isinstance(rag, dict) else ""
    citations = trace.get("citations") or (rag.get("sources", []) if isinstance(rag, dict) else [])
    indexed = {}
    for position, item in enumerate(citations, start=1):
        if not isinstance(item, dict):
            continue
        try:
            index = int(item.get("citation_index", position))
        except (TypeError, ValueError):
            continue
        if item.get("source") and item.get("page") is not None:
            indexed[index] = item
    references = [int(v) for v in CITATION_TOKEN.findall(answer)]
    missing = [value for value in references if value not in indexed]
    if missing:
        raise ReportValidationError(f"Policy citation(s) {sorted(set(missing))} do not match retrieved source metadata.")
    return [indexed[value] for value in dict.fromkeys(references)]


def _recommendations(sql: dict | None, citations: list[dict], web_sources: list[dict]) -> str:
    """Offer a conservative next step tied to the verified result type."""
    if sql:
        analysis = sql.get("analysis") or {}
        metrics = analysis.get("numeric", {}) if isinstance(analysis, dict) else {}
        metric_names = [name for name in metrics if not re.search(r"(?:^|_)(?:id|key|code|number|year|date)$", str(name).lower())]
        rows, columns = sql.get("rows", []), sql.get("columns", [])
        if not columns and rows and isinstance(rows[0], dict):
            columns = list(rows[0])
        metric = next((name for name in metric_names if name in columns), None)
        if metric is None:
            metric = next((name for name in columns if rows and isinstance(rows[0].get(name), (int, float)) and not isinstance(rows[0].get(name), bool) and not re.search(r"(?:^|_)(?:id|key|code|number|year|date)$", str(name).lower())), None)
        category = next((name for name in columns if name != metric and rows and isinstance(rows[0].get(name), str) and not re.search(r"(?:^|_)(?:id|key|code|number|year|date)$", str(name).lower())), None)
        if metric and category:
            try:
                top_row = max((row for row in rows if isinstance(row.get(metric), (int, float))), key=lambda row: row[metric])
                label = _plain(top_row.get(category, "the top result"))[:100]
                return f"Review {label} with the relevant business owner to understand its observed position for {metric.replace('_', ' ')}. This result shows a ranking and does not establish its cause."
            except (ValueError, TypeError):
                pass
        return "Validate the returned figures with the source data owner before making operational decisions."
    if citations:
        return "Use the cited policy pages when discussing this policy question; confirm interpretation with the policy owner if the case is ambiguous."
    if web_sources:
        return "Cross-check external research with an authoritative source before applying it to company decisions."
    return "Review the source output with the relevant owner before acting on it."


def prepare_report(trace: dict, title: str | None = None) -> dict:
    """Validate source outputs and build a preview payload without writing files."""
    if not isinstance(trace, dict):
        raise ReportValidationError("A structured orchestration result is required.")
    results = trace.get("tool_results") or {}
    sql = results.get("sql")
    status = trace.get("execution_status")
    email_draft = results.get("email")
    pending_business_email = (
        status == "awaiting_approval"
        and isinstance(sql, dict)
        and sql.get("success")
        and isinstance(email_draft, dict)
        and email_draft.get("status") == "pending"
    )
    if status != "completed" and not pending_business_email:
        raise ReportValidationError("Reports require a completed analysis or a successful analysis with an email draft awaiting approval.")
    if sql is not None and (not isinstance(sql, dict) or not sql.get("success")):
        raise ReportValidationError("The business-insights tool did not return a successful validated SQL result.")
    if sql is not None:
        rows = sql.get("rows", [])
        columns = sql.get("columns", list(rows[0].keys()) if rows and isinstance(rows[0], dict) else [])
        if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
            raise ReportValidationError("SQL rows must be a structured list of records.")
        if set().union(*(set(row) for row in rows)) - set(columns):
            raise ReportValidationError("The SQL output contains columns that are not declared in its result schema.")
    else:
        rows, columns = [], []

    rag = results.get("rag")
    citations = _validated_citations(trace, rag or {})
    findings = (sql.get("insights") or "") if sql else ""
    warnings = []
    if sql:
        findings, warnings = _verify_findings(findings, sql)
    web_sources = [s for s in results.get("web_sources", []) if isinstance(s, dict) and s.get("url")]
    sources = []
    if sql:
        sources.append({"type": "PostgreSQL", "name": "Validated read-only SQL result", "detail": sql.get("row_count", len(rows))})
    sources.extend({"type": "Policy", "name": c.get("source"), "detail": f"Page {c.get('page')}"} for c in citations)
    sources.extend({"type": "Web", "name": s.get("title", s["url"]), "detail": s["url"]} for s in web_sources)
    if not sources:
        sources.append({"type": "Orchestrator", "name": "Completed tool output", "detail": trace.get("intent", "general")})

    final_text = trace.get("final_response", "")
    policy_summary = (rag or {}).get("answer", "")
    if sql:
        summary = findings or "The BI query completed; review the source results in the Business Data section."
    else:
        summary = policy_summary or results.get("summary", "") or final_text
    if not summary:
        summary = "The orchestration completed without a narrative summary. Refer to the source data below."
    return {
        "report_id": uuid.uuid4().hex,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "title": _plain(title or "Nexora Business Report")[:120],
        "business_question": _plain(trace.get("query", "")),
        "executive_summary": _plain(summary),
        "policy_summary": _plain(policy_summary),
        "key_findings": _plain(findings),
        "recommendations": _recommendations(sql, citations, web_sources),
        "methodology": "The report uses completed tool outputs from the LangGraph workflow. BI results came from validated, read-only SQL against allowlisted tables; policy citations are checked against retrieved source metadata. No additional metrics were calculated for the report.",
        "assumptions": ["Only values returned by the source SQL query are included.", "Policy references are included only when their source and page metadata were returned by retrieval."],
        "data_sources": sources,
        "citations": [{"source": _plain(c["source"]), "page": c["page"], "citation_index": c.get("citation_index")} for c in citations],
        "sql": sql.get("sql") if sql else None,
        "sql_row_count": sql.get("row_count", len(rows)) if sql else 0,
        "sql_truncated": bool(sql.get("truncated")) if sql else False,
        "columns": columns,
        "rows": rows,
        "chart_path": sql.get("chart_path") if sql else None,
        "warnings": warnings,
        "numeric_claims_verified": not bool(warnings),
    }


def _pdf_path_is_safe(value) -> Path | None:
    if not value:
        return None
    candidate = (PROJECT_ROOT / str(value)).resolve() if not Path(value).is_absolute() else Path(value).resolve()
    try:
        candidate.relative_to(PROJECT_ROOT.resolve())
    except ValueError:
        return None
    return candidate if candidate.is_file() and candidate.suffix.lower() in {".png", ".jpg", ".jpeg"} else None


def _build_pdf(report: dict, path: Path) -> None:
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_LEFT
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import inch
    from reportlab.platypus import Image, LongTable, PageBreak, Paragraph, SimpleDocTemplate, Spacer, TableStyle

    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(name="NexoraBody", parent=styles["BodyText"], alignment=TA_LEFT, leading=14, spaceAfter=6))
    story = [Paragraph(escape(report["title"]), styles["Title"]),
             Paragraph(f"Generated {escape(report['created_at'])}", styles["Italic"]), Spacer(1, 10)]
    sections = [
        ("Executive summary", report["executive_summary"]),
        ("Business question", report["business_question"]),
        ("Key findings", report["key_findings"] or "No separate BI findings were returned."),
    ]
    if report["policy_summary"]:
        sections.append(("Policy findings", report["policy_summary"]))
    sections.extend([
        ("Recommendations", report["recommendations"]),
        ("Methodology", report["methodology"]),
        ("Assumptions", "\n".join(f"- {item}" for item in report["assumptions"])),
    ])
    for heading, text in sections:
        story.extend([Paragraph(escape(heading), styles["Heading2"]), Paragraph(escape(_plain(text)).replace("\n", "<br/>"), styles["NexoraBody"])])
    if report["warnings"]:
        story.append(Paragraph("Validation warnings", styles["Heading2"]))
        story.append(Paragraph(escape("\n".join(report["warnings"])).replace("\n", "<br/>"), styles["NexoraBody"]))
    story.append(Paragraph("Data sources", styles["Heading2"]))
    source_rows = [["Type", "Name", "Detail"]] + [[_plain(s["type"]), _plain(s["name"]), _plain(s["detail"])] for s in report["data_sources"]]
    source_table = LongTable(source_rows, repeatRows=1, colWidths=[1.0 * inch, 2.5 * inch, 3.3 * inch])
    source_table.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#183B56")), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white), ("GRID", (0, 0), (-1, -1), 0.4, colors.grey), ("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 6), ("RIGHTPADDING", (0, 0), (-1, -1), 6), ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]))
    story.append(source_table)
    if report["citations"]:
        story.append(Paragraph("Policy citations", styles["Heading2"]))
        for citation in report["citations"]:
            story.append(Paragraph(escape(f"{citation['source']} - page {citation['page']}"), styles["NexoraBody"]))
    if report["rows"] and report["columns"]:
        story.append(PageBreak())
        story.append(Paragraph("Business data (first 25 returned rows)", styles["Heading2"]))
        col_count = len(report["columns"])
        cell_width = 6.8 * inch / max(1, col_count)
        table_data = [[_plain(c) for c in report["columns"]]]
        for row in report["rows"][:25]:
            table_data.append([Paragraph(escape(_plain(row.get(c, "")))[:500], styles["BodyText"]) for c in report["columns"]])
        data_table = LongTable(table_data, repeatRows=1, colWidths=[cell_width] * col_count)
        data_table.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#183B56")), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white), ("GRID", (0, 0), (-1, -1), 0.25, colors.lightgrey), ("VALIGN", (0, 0), (-1, -1), "TOP"), ("FONTSIZE", (0, 0), (-1, -1), 7), ("LEFTPADDING", (0, 0), (-1, -1), 5), ("RIGHTPADDING", (0, 0), (-1, -1), 5), ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]))
        story.extend([data_table, Spacer(1, 8), Paragraph(f"{report['sql_row_count']} row(s) returned; {len(report['rows'])} source row(s) included in the report data.", styles["Italic"])])
    chart = _pdf_path_is_safe(report.get("chart_path"))
    if chart:
        story.extend([Paragraph("Source chart", styles["Heading2"]), Image(str(chart), width=6.5 * inch, height=3.5 * inch, kind="proportional")])
    doc = SimpleDocTemplate(str(path), pagesize=letter, rightMargin=0.65 * inch, leftMargin=0.65 * inch, topMargin=0.65 * inch, bottomMargin=0.65 * inch, title=report["title"], author="Nexora")
    def decorate_page(canvas, document):
        canvas.saveState()
        canvas.setFillColor(colors.HexColor("#617487"))
        canvas.setFont("Helvetica", 8)
        canvas.drawString(document.leftMargin, 0.35 * inch, "Nexora - Generated from verified tool results")
        canvas.drawRightString(letter[0] - document.rightMargin, 0.35 * inch, f"Page {document.page}")
        if document.page > 1:
            canvas.drawString(document.leftMargin, letter[1] - 0.4 * inch, _plain(report["title"])[:100])
            canvas.setStrokeColor(colors.HexColor("#D6DEE5"))
            canvas.line(document.leftMargin, letter[1] - 0.47 * inch, letter[0] - document.rightMargin, letter[1] - 0.47 * inch)
        canvas.restoreState()

    doc.build(story, onFirstPage=decorate_page, onLaterPages=decorate_page)


def _excel_cell(value):
    if isinstance(value, str) and value.startswith(("=", "+", "-", "@")):
        return "'" + value
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def _build_excel(report: dict, path: Path) -> None:
    from openpyxl import Workbook
    from openpyxl.chart import BarChart, Reference
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    summary = wb.active
    summary.title = "Report"
    summary_rows = [
        ("Title", report["title"]), ("Business question", report["business_question"]),
        ("Executive summary", report["executive_summary"]), ("Key findings", report["key_findings"]),
        ("Recommendations", report["recommendations"]), ("Methodology", report["methodology"]),
        ("Created at (UTC)", report["created_at"]), ("Source rows", report["sql_row_count"]),
        ("SQL result truncated", report["sql_truncated"]), ("Numeric claims verified", report["numeric_claims_verified"]),
    ]
    if report["policy_summary"]:
        summary_rows.insert(4, ("Policy findings", report["policy_summary"]))
    summary.append(["Section", "Content"])
    for row in summary_rows:
        summary.append([_excel_cell(value) for value in row])
    summary.append(["Assumptions", ""])
    for assumption in report["assumptions"]:
        summary.append(["", _excel_cell(assumption)])
    for warning in report["warnings"]:
        summary.append(["Validation warning", _excel_cell(warning)])

    data = wb.create_sheet("Business Data")
    if report["columns"]:
        data.append([_excel_cell(column) for column in report["columns"]])
        for record in report["rows"]:
            data.append([_excel_cell(record.get(column)) for column in report["columns"]])
    else:
        data.append(["No SQL table returned"])
    data.freeze_panes = "A2"
    if data.max_row > 1 and data.max_column:
        data.auto_filter.ref = data.dimensions

    sources = wb.create_sheet("Sources")
    sources.append(["Type", "Name", "Detail"])
    for source in report["data_sources"]:
        sources.append([_excel_cell(source["type"]), _excel_cell(source["name"]), _excel_cell(source["detail"])])
    if report["citations"]:
        sources.append(["Policy citation", "Source", "Page"])
        for citation in report["citations"]:
            sources.append(["Policy", _excel_cell(citation["source"]), citation["page"]])

    if report["sql"]:
        query = wb.create_sheet("SQL Evidence")
        query.append(["Validated SQL", report["sql"]])
        query.append(["Read-only result rows", report["sql_row_count"]])
        query.append(["Truncated", report["sql_truncated"]])
        query.append(["Numeric findings verified", report["numeric_claims_verified"]])

    for sheet in wb.worksheets:
        sheet.freeze_panes = sheet.freeze_panes or "A2"
        for cell in sheet[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="183B56")
        for column_cells in sheet.columns:
            letter = get_column_letter(column_cells[0].column)
            width = min(60, max(12, max((len(str(c.value or "")) for c in column_cells[:100]), default=12) + 2))
            sheet.column_dimensions[letter].width = width
        for row in sheet.iter_rows():
            for cell in row:
                cell.alignment = Alignment(vertical="top", wrap_text=True)
    if report["rows"] and len(report["columns"]) >= 2:
        numeric_col = next((i + 1 for i, column in enumerate(report["columns"]) if any(isinstance(row.get(column), (int, float)) and not isinstance(row.get(column), bool) for row in report["rows"])), None)
        if numeric_col:
            chart = BarChart()
            chart.title = "Source result overview"
            chart.y_axis.title = str(report["columns"][numeric_col - 1])
            chart.x_axis.title = str(report["columns"][0])
            chart.add_data(Reference(data, min_col=numeric_col, min_row=1, max_row=min(data.max_row, 21)), titles_from_data=True)
            chart.set_categories(Reference(data, min_col=1, min_row=2, max_row=min(data.max_row, 21)))
            chart.height = 8
            chart.width = 16
            wb.create_sheet("Chart").add_chart(chart, "A1")
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)


def generate_report(trace: dict, title: str | None = None, output_dir: str | Path | None = None) -> dict:
    """Validate, render and record PDF/Excel outputs from one orchestration trace."""
    started = time.perf_counter()
    report = None
    try:
        report = prepare_report(trace, title)
        target = Path(output_dir) if output_dir else DEFAULT_REPORT_DIR
        target.mkdir(parents=True, exist_ok=True)
        stem = f"nexora_report_{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}_{report['report_id'][:8]}"
        pdf_path, excel_path = target / f"{stem}.pdf", target / f"{stem}.xlsx"
        _build_pdf(report, pdf_path)
        _build_excel(report, excel_path)
        record = {"report_id": report["report_id"], "title": report["title"], "created_at": report["created_at"], "pdf_path": str(pdf_path), "excel_path": str(excel_path), "question": report["business_question"]}
        REPORT_HISTORY.parent.mkdir(parents=True, exist_ok=True)
        with REPORT_HISTORY.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, default=_json_safe, ensure_ascii=False) + "\n")
        record_event("report_generation", success=True, report_id=report["report_id"], duration_ms=round((time.perf_counter() - started) * 1000), numeric_claims_verified=report["numeric_claims_verified"], citations=len(report["citations"]), sql_rows=report["sql_row_count"])
        return {"preview": report, **record}
    except Exception as exc:
        record_event("report_generation", success=False, report_id=report.get("report_id") if report else None, duration_ms=round((time.perf_counter() - started) * 1000), error_type=type(exc).__name__)
        raise


def list_reports(limit: int = 50) -> list[dict]:
    if limit < 1 or limit > 200:
        raise ValueError("limit must be between 1 and 200")
    if not REPORT_HISTORY.exists():
        return []
    items = []
    for line in REPORT_HISTORY.read_text(encoding="utf-8").splitlines()[-limit:]:
        try:
            item = json.loads(line)
        except json.JSONDecodeError:
            continue
        paths = []
        try:
            for field, extension in (("pdf_path", ".pdf"), ("excel_path", ".xlsx")):
                path = Path(item[field]).resolve()
                path.relative_to(DEFAULT_REPORT_DIR.resolve())
                if path.suffix.lower() != extension or not path.is_file():
                    raise ValueError("Invalid report path")
                paths.append(path)
        except (KeyError, ValueError, OSError):
            continue
        items.append(item)
    return list(reversed(items))
