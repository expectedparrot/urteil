from __future__ import annotations

import html as _html
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .core import (
    LabelingError,
    labeling_dir,
    latest_manifest,
    load_spec,
    read_csv_rows,
    read_json,
    spec_dataset_path,
)
from .sources import load_all_normalized_labels

_POSITIVE = {"yes", "true", "1", "positive", "correct", "match"}
_NEGATIVE = {"no", "false", "0", "negative", "incorrect", "no match"}
MAX_TABLE_ROWS = 100


def _h(text: str) -> str:
    return _html.escape(str(text))


def _label_cls(val: str) -> str:
    v = val.strip().lower()
    if v in _POSITIVE:
        return "yes"
    if v in _NEGATIVE:
        return "no"
    return "other"


def gather_report_data(root: Path) -> dict[str, Any]:
    spec: dict[str, Any] = {}
    try:
        spec = load_spec(root)
    except LabelingError:
        pass

    latest = latest_manifest(root)
    dataset = spec.get("dataset") or {}
    task = spec.get("task") or {}
    model_cfg = spec.get("model") or {}
    id_column = dataset.get("id_column")
    columns_used = dataset.get("columns_used") or []
    title_column = columns_used[0] if columns_used else None

    dataset_profile: dict[str, Any] | None = None
    ref = latest.get("dataset_profile")
    if ref:
        p = root / ref
        if p.exists():
            dataset_profile = read_json(p)

    models_cfg = spec.get("models") or []
    if not models_cfg:
        single = spec.get("model") or {}
        if single:
            models_cfg = [single]

    labels = load_all_normalized_labels(root)
    raters = list(dict.fromkeys(r["rater_id"] for r in labels if r.get("rater_id")))
    question_names = list(dict.fromkeys(r["question_name"] for r in labels if r.get("question_name")))

    distributions: dict[str, dict[str, Counter]] = defaultdict(lambda: defaultdict(Counter))
    for row in labels:
        q = row.get("question_name", "")
        rater = row.get("rater_id", "")
        val = row.get("label_value", "")
        if q and rater and val:
            distributions[q][rater][val] += 1

    label_matrix: dict[str, dict[str, str]] = defaultdict(dict)
    for row in labels:
        rid = str(row.get("row_id", ""))
        rater = row.get("rater_id", "")
        q = row.get("question_name", "")
        val = row.get("label_value", "")
        if rid:
            label_matrix[rid][f"{rater}|{q}"] = val

    original_rows: dict[str, dict[str, str]] = {}
    try:
        csv_path = spec_dataset_path(root, spec)
        _, rows = read_csv_rows(csv_path)
        if id_column:
            for row in rows:
                original_rows[str(row.get(id_column, ""))] = row
    except Exception:
        pass

    metrics_list: list[dict[str, Any]] = []
    metrics_base = labeling_dir(root) / "metrics"
    if metrics_base.exists():
        for summary_path in sorted(metrics_base.glob("*/summary.json")):
            m: dict[str, Any] = dict(read_json(summary_path))
            cp = summary_path.parent / "confusion.csv"
            if cp.exists():
                _, m["confusion_rows"] = read_csv_rows(cp)
            dp = summary_path.parent / "disagreements.csv"
            if dp.exists():
                _, m["disagreements"] = read_csv_rows(dp)
            metrics_list.append(m)

    export_coverage = None
    if latest.get("export"):
        coverage_path = root / latest["export"] / "coverage.json"
        if coverage_path.exists():
            export_coverage = read_json(coverage_path)

    runs: list[dict[str, Any]] = []
    runs_base = labeling_dir(root) / "runs"
    if runs_base.exists():
        for mp in sorted(runs_base.glob("*/manifest.json")):
            runs.append(read_json(mp))

    project_state = {
        "has_spec": (root / "labeling.yaml").exists(),
        "has_generated": bool(latest.get("generated")),
        "has_sample": bool(latest.get("sample")),
        "has_sample_run": bool(latest.get("sample_run")),
        "has_full_run": bool(latest.get("full_run")),
        "has_labels": bool(labels),
        "has_metrics": bool(metrics_list),
        "has_export": bool(latest.get("export")),
    }

    # Compute per-question all-rater agreement (unanimous)
    agreement: dict[str, float] = {}
    for q in question_names:
        row_ids_q = list({r["row_id"] for r in labels if r.get("question_name") == q})
        agree_count = 0
        for rid in row_ids_q:
            vals = {r["label_value"] for r in labels if r.get("question_name") == q and str(r.get("row_id")) == str(rid) and r.get("label_value")}
            if len(vals) <= 1:
                agree_count += 1
        agreement[q] = agree_count / len(row_ids_q) if row_ids_q else 1.0

    # Compute pairwise agreement per question: {q: {(r1, r2): rate}}
    pairwise: dict[str, dict[tuple[str, str], float]] = {}
    for q in question_names:
        pairwise[q] = {}
        for i, r1 in enumerate(raters):
            for r2 in raters[i + 1:]:
                shared = [
                    rid for rid in {r["row_id"] for r in labels if r.get("question_name") == q}
                    if f"{r1}|{q}" in label_matrix.get(str(rid), {}) and f"{r2}|{q}" in label_matrix.get(str(rid), {})
                ]
                if not shared:
                    continue
                matches = sum(
                    1 for rid in shared
                    if label_matrix[str(rid)][f"{r1}|{q}"] == label_matrix[str(rid)][f"{r2}|{q}"]
                )
                pairwise[q][(r1, r2)] = matches / len(shared)

    return {
        "spec": spec,
        "task": task,
        "model_cfg": model_cfg,
        "models_cfg": models_cfg,
        "id_column": id_column,
        "title_column": title_column,
        "columns_used": columns_used,
        "question_names": question_names,
        "dataset_profile": dataset_profile,
        "labels": labels,
        "raters": raters,
        "distributions": {q: dict(rd) for q, rd in distributions.items()},
        "label_matrix": dict(label_matrix),
        "original_rows": original_rows,
        "metrics_list": metrics_list,
        "export_coverage": export_coverage,
        "agreement": agreement,
        "pairwise": pairwise,
        "runs": runs,
        "latest": latest,
        "project_state": project_state,
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
    }


# ── HTML helpers ──────────────────────────────────────────────────────────────

_CSS = """
* { box-sizing: border-box; margin: 0; padding: 0; }
body {
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
  font-size: 15px; line-height: 1.6; color: #1a1a2e; background: #f4f6fb; padding: 2rem;
}
.page { max-width: 900px; margin: 0 auto; }
header {
  background: linear-gradient(135deg, #1a1a2e 0%, #16213e 100%);
  color: #fff; border-radius: 12px; padding: 2rem 2.5rem; margin-bottom: 1.5rem;
}
header h1 { font-size: 1.5rem; font-weight: 700; margin-bottom: 0.4rem; }
header .task-desc { font-size: 0.88rem; opacity: 0.75; margin-bottom: 0.8rem; }
.meta { display: flex; flex-wrap: wrap; gap: 1.2rem; font-size: 0.82rem; opacity: 0.8; }
.kpis {
  display: grid; grid-template-columns: repeat(auto-fit, minmax(130px, 1fr));
  gap: 1rem; margin-bottom: 1.5rem;
}
.kpi {
  background: #fff; border-radius: 10px; padding: 1rem 1.2rem; text-align: center;
  box-shadow: 0 1px 4px rgba(0,0,0,0.07);
}
.kpi .value { font-size: 2rem; font-weight: 700; line-height: 1; color: #1a1a2e; }
.kpi .value.green { color: #1a7a4a; }
.kpi .value.red   { color: #b91c1c; }
.kpi .value.amber { color: #b45309; }
.kpi .klabel { font-size: 0.72rem; text-transform: uppercase; letter-spacing: 0.05em; color: #888; margin-top: 0.3rem; }
.card {
  background: #fff; border-radius: 10px; padding: 1.5rem 2rem;
  margin-bottom: 1.5rem; box-shadow: 0 1px 4px rgba(0,0,0,0.07);
}
.card h2 {
  font-size: 0.85rem; font-weight: 700; text-transform: uppercase;
  letter-spacing: 0.07em; color: #555; margin-bottom: 1.2rem;
  padding-bottom: 0.6rem; border-bottom: 2px solid #e8ecf4;
}
.dist-bar { display: flex; border-radius: 6px; overflow: hidden; height: 26px; margin: 0.5rem 0 0.3rem; }
.dist-bar .seg {
  display: flex; align-items: center; justify-content: center;
  font-size: 0.78rem; font-weight: 600; color: #fff; min-width: 2rem;
}
.dist-bar .seg.yes    { background: #1a7a4a; }
.dist-bar .seg.no     { background: #b91c1c; }
.dist-bar .seg.other  { background: #6366f1; }
.dist-legend { display: flex; flex-wrap: wrap; gap: 1rem; font-size: 0.8rem; color: #555; margin-bottom: 1rem; }
.dist-legend .dot { display: inline-block; width: 9px; height: 9px; border-radius: 50%; margin-right: 4px; }
.dot.yes { background: #1a7a4a; } .dot.no { background: #b91c1c; } .dot.other { background: #6366f1; }
.badge {
  display: inline-block; padding: 0.12rem 0.5rem; border-radius: 20px;
  font-size: 0.76rem; font-weight: 600; white-space: nowrap;
}
.badge.yes   { background: #d1fae5; color: #065f46; }
.badge.no    { background: #fee2e2; color: #991b1b; }
.badge.other { background: #e0e7ff; color: #3730a3; }
.badge.warn  { background: #fef3c7; color: #92400e; }
table { width: 100%; border-collapse: collapse; font-size: 0.85rem; }
thead tr { background: #f4f6fb; }
th { text-align: left; padding: 0.55rem 0.75rem; font-size: 0.72rem; text-transform: uppercase; letter-spacing: 0.05em; color: #777; font-weight: 600; }
td { padding: 0.55rem 0.75rem; border-bottom: 1px solid #f0f2f8; vertical-align: middle; }
tr:last-child td { border-bottom: none; }
tr.disagree td { background: #fffbeb; }
.scroll-x { overflow-x: auto; }
.cm-table { border-collapse: collapse; font-size: 0.83rem; }
.cm-table th { padding: 0.4rem 0.7rem; font-size: 0.72rem; }
.cm-table td { padding: 0.45rem 0.8rem; text-align: center; font-weight: 600; border: 1px solid #e8ecf4; min-width: 60px; }
.cm-table .correct { background: #d1fae5; color: #065f46; }
.cm-table .wrong   { background: #fee2e2; color: #991b1b; }
.cm-table .zero    { color: #ccc; }
.metrics-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 2rem; }
.metric-row { display: flex; justify-content: space-between; padding: 0.4rem 0; border-bottom: 1px solid #f0f2f8; }
.metric-row:last-child { border-bottom: none; }
.metric-row .mname { color: #555; font-size: 0.88rem; }
.metric-row .mval  { font-weight: 700; }
.alert { border-left: 4px solid; border-radius: 0 8px 8px 0; padding: 0.8rem 1rem; margin-top: 0.8rem; font-size: 0.86rem; }
.alert.amber { border-color: #f59e0b; background: #fffbeb; color: #78350f; }
.alert.blue  { border-color: #3b82f6; background: #eff6ff; color: #1e3a5f; }
.alert.green { border-color: #10b981; background: #ecfdf5; color: #064e3b; }
ol.steps { padding-left: 1.3rem; }
ol.steps li { margin-bottom: 0.6rem; font-size: 0.88rem; }
code { background: #f1f5f9; padding: 0.1rem 0.35rem; border-radius: 4px; font-size: 0.82rem; font-family: monospace; }
footer { text-align: center; font-size: 0.75rem; color: #aaa; margin-top: 2rem; padding-top: 1rem; border-top: 1px solid #e8ecf4; }
.heatmap-wrap { overflow-x: auto; margin-bottom: 1rem; }
.heatmap { border-collapse: collapse; font-size: 0.83rem; }
.heatmap th { padding: 0.4rem 0.7rem; font-size: 0.75rem; color: #555; font-weight: 600; text-align: center; white-space: nowrap; }
.heatmap th.row-label { text-align: right; padding-right: 1rem; }
.heatmap td { padding: 0; min-width: 72px; height: 52px; text-align: center; vertical-align: middle; font-weight: 700; font-size: 0.9rem; }
.heatmap td.diag { background: #f4f6fb; color: #888; font-size: 0.72rem; font-weight: 400; }
.heatmap td.empty { background: transparent; }
"""


def _badge(val: str) -> str:
    cls = _label_cls(val)
    return f'<span class="badge {cls}">{_h(val)}</span>'


def _dist_bar(counter: Counter) -> str:
    total = sum(counter.values()) or 1
    segs = []
    for val, count in counter.most_common():
        pct = count / total * 100
        cls = _label_cls(val)
        label = f"{_h(val)} {count}" if pct > 8 else ""
        segs.append(f'<div class="seg {cls}" style="width:{pct:.1f}%">{label}</div>')
    return f'<div class="dist-bar">{"".join(segs)}</div>'


def _dist_legend(counter: Counter) -> str:
    total = sum(counter.values()) or 1
    items = []
    for val, count in counter.most_common():
        cls = _label_cls(val)
        pct = count / total * 100
        items.append(f'<span><span class="dot {cls}"></span>{_h(val)}: {count} ({pct:.0f}%)</span>')
    return f'<div class="dist-legend">{"".join(items)}</div>'


def _confusion_matrix(confusion_rows: list[dict]) -> str:
    all_labels = sorted(set(r["reference"] for r in confusion_rows) | set(r["candidate"] for r in confusion_rows))
    counts: dict[tuple[str, str], int] = {(r["reference"], r["candidate"]): int(r["count"]) for r in confusion_rows}
    rows = ['<table class="cm-table"><thead><tr><th>True \\ Pred</th>']
    for cl in all_labels:
        rows.append(f"<th>{_h(cl)}</th>")
    rows.append("</tr></thead><tbody>")
    for rl in all_labels:
        rows.append(f"<tr><th>{_h(rl)}</th>")
        for cl in all_labels:
            cnt = counts.get((rl, cl), 0)
            cls = "correct" if rl == cl else ("wrong" if cnt else "zero")
            rows.append(f'<td class="{cls}">{cnt}</td>')
        rows.append("</tr>")
    rows.append("</tbody></table>")
    return "\n".join(rows)


def _section_dataset(d: dict[str, Any]) -> str:
    profile = d["dataset_profile"]
    if not profile:
        return ""
    rows_count = profile.get("rows", "?")
    columns = profile.get("columns", [])
    missing = profile.get("missing", {})
    tl = profile.get("text_length", {})

    col_rows = []
    for col in columns:
        m = missing.get(col, 0)
        miss_pct = f"{m / rows_count * 100:.0f}%" if rows_count and isinstance(rows_count, int) else "?"
        avg_len = tl.get(col, {}).get("mean", "")
        avg_str = f"{avg_len:.0f}" if isinstance(avg_len, (int, float)) else ""
        col_rows.append(
            f"<tr><td><code>{_h(col)}</code></td><td>{_h(str(m))} ({miss_pct})</td><td>{avg_str}</td></tr>"
        )

    return f"""
<div class="card">
  <h2>Dataset Summary</h2>
  <table>
    <thead><tr><th>Column</th><th>Missing</th><th>Avg length</th></tr></thead>
    <tbody>{"".join(col_rows)}</tbody>
  </table>
</div>"""


def _section_distribution(d: dict[str, Any]) -> str:
    if not d["distributions"]:
        return ""
    parts = []
    for q in d["question_names"]:
        rater_dist = d["distributions"].get(q, {})
        if not rater_dist:
            continue
        combined: Counter = Counter()
        for c in rater_dist.values():
            combined.update(c)
        parts.append(f"<h3 style='font-size:0.95rem; font-weight:600; margin-bottom:0.5rem'>{_h(q)}</h3>")
        parts.append(_dist_bar(combined))
        parts.append(_dist_legend(combined))
        if len(rater_dist) > 1:
            rater_rows = []
            for rater, counter in sorted(rater_dist.items()):
                cells = "".join(
                    f"<td>{_badge(val)} {cnt}</td>" for val, cnt in counter.most_common()
                )
                rater_rows.append(f"<tr><td><code>{_h(rater)}</code></td>{cells}</tr>")
            all_vals = sorted({v for c in rater_dist.values() for v in c})
            headers = "".join(f"<th>{_h(v)}</th>" for v in all_vals)
            val_rows = []
            for rater, counter in sorted(rater_dist.items()):
                cells = "".join(f"<td>{counter.get(v, 0)}</td>" for v in all_vals)
                val_rows.append(f"<tr><td><code>{_h(rater)}</code></td>{cells}</tr>")
            parts.append(f"""
<table style="margin-top:0.8rem">
  <thead><tr><th>Rater</th>{headers}</tr></thead>
  <tbody>{"".join(val_rows)}</tbody>
</table>""")
        parts.append("<hr style='border:none;border-top:1px solid #eee;margin:1.2rem 0'>")

    if not parts:
        return ""
    return f"""
<div class="card">
  <h2>Label Distribution</h2>
  {"".join(parts[:-1])}
</div>"""


def _section_labels_table(d: dict[str, Any]) -> str:
    label_matrix = d["label_matrix"]
    if not label_matrix:
        return ""
    raters = d["raters"]
    q_names = d["question_names"]
    title_col = d["title_column"]
    original_rows = d["original_rows"]

    col_keys = [f"{r}|{q}" for r in raters for q in q_names]
    col_labels = [f"{r}<br><small style='font-weight:400;color:#999'>{q}</small>" for r in raters for q in q_names]

    row_ids = sorted(label_matrix.keys(), key=lambda x: (len(x), x))[:MAX_TABLE_ROWS]
    truncated = len(label_matrix) > MAX_TABLE_ROWS

    def _is_disagree(rid: str) -> bool:
        for q in q_names:
            vals = {label_matrix[rid].get(f"{r}|{q}") for r in raters if f"{r}|{q}" in label_matrix[rid]}
            vals.discard(None)
            if len(vals) > 1:
                return True
        return False

    header_extra = f"<th>{_h(title_col)}</th>" if title_col and original_rows else ""
    headers = f"<tr><th>ID</th>{header_extra}{''.join(f'<th>{h}</th>' for h in col_labels)}</tr>"

    data_rows = []
    for rid in row_ids:
        disagree = _is_disagree(rid) and len(raters) > 1
        cls = ' class="disagree"' if disagree else ""
        orig = original_rows.get(rid, {})
        title_cell = f"<td>{_h(orig.get(title_col, ''))}</td>" if title_col and original_rows else ""
        missing = '<span style="color:#ccc">—</span>'
        cells = "".join(
            f"<td>{_badge(label_matrix[rid][key]) if key in label_matrix[rid] else missing}</td>" for key in col_keys
        )
        data_rows.append(f"<tr{cls}><td>{_h(rid)}</td>{title_cell}{cells}</tr>")

    note = f'<p style="font-size:0.8rem;color:#888;margin-top:0.8rem">Showing first {MAX_TABLE_ROWS} of {len(label_matrix)} rows. Rows highlighted in amber have rater disagreement.</p>' if truncated else (
        '<p style="font-size:0.8rem;color:#888;margin-top:0.8rem">Rows highlighted in amber have rater disagreement.</p>' if len(raters) > 1 else ""
    )

    return f"""
<div class="card">
  <h2>Labels ({len(label_matrix)} rows)</h2>
  <div class="scroll-x">
    <table>
      <thead>{headers}</thead>
      <tbody>{"".join(data_rows)}</tbody>
    </table>
  </div>
  {note}
</div>"""


def _heatmap_cell_style(rate: float) -> str:
    """Interpolate background from red→amber→green and pick contrasting text."""
    if rate >= 0.9:
        r, g, b = 209, 250, 229   # green tint
        text = "#065f46"
    elif rate >= 0.75:
        r, g, b = 254, 243, 199   # amber tint
        text = "#78350f"
    elif rate >= 0.6:
        r, g, b = 255, 228, 180   # orange tint
        text = "#92400e"
    else:
        r, g, b = 254, 226, 226   # red tint
        text = "#991b1b"
    return f"background:rgb({r},{g},{b});color:{text}"


def _render_agreement_heatmap(raters: list[str], pairwise_q: dict[tuple[str, str], float]) -> str:
    """Upper-triangle agreement heatmap for one question."""
    n = len(raters)
    if n < 2:
        return ""

    header_cells = "".join(f"<th>{_h(r)}</th>" for r in raters)
    rows_html = []
    for i, r1 in enumerate(raters):
        cells = [f'<th class="row-label">{_h(r1)}</th>']
        for j, r2 in enumerate(raters):
            if j < i:
                cells.append('<td class="empty"></td>')
            elif j == i:
                cells.append('<td class="diag">—</td>')
            else:
                rate = pairwise_q.get((r1, r2)) or pairwise_q.get((r2, r1))
                if rate is None:
                    cells.append('<td class="empty" style="color:#ccc">?</td>')
                else:
                    style = _heatmap_cell_style(rate)
                    cells.append(f'<td style="{style}">{rate * 100:.0f}%</td>')
        rows_html.append(f"<tr>{''.join(cells)}</tr>")

    return f"""
<div class="heatmap-wrap">
<table class="heatmap">
  <thead><tr><th></th>{header_cells}</tr></thead>
  <tbody>{"".join(rows_html)}</tbody>
</table>
</div>"""


def _agreement_color(rate: float) -> str:
    if rate >= 0.9:
        return "green"
    if rate >= 0.7:
        return "amber"
    return "red"


def _section_model_comparison(d: dict[str, Any]) -> str:
    raters = d["raters"]
    if len(raters) < 2:
        return ""

    q_names = d["question_names"]
    label_matrix = d["label_matrix"]
    original_rows = d["original_rows"]
    title_col = d["title_column"]
    pairwise = d.get("pairwise", {})

    # Model pills
    model_pills = " ".join(f'<span class="badge other">{_h(r)}</span>' for r in raters)

    # Pairwise heatmap per question
    heatmap_sections = []
    for q in q_names:
        hm = _render_agreement_heatmap(raters, pairwise.get(q, {}))
        if hm:
            heatmap_sections.append(
                f'<h3 style="font-size:0.88rem;font-weight:600;margin-bottom:0.6rem;color:#555">'
                f'Pairwise agreement — {_h(q)}</h3>{hm}'
            )

    # Side-by-side comparison table for each question
    comparison_tables = []
    for q in q_names:
        row_ids = sorted(label_matrix.keys(), key=lambda x: (len(x), x))
        header_cells = "".join(f"<th>{_h(r)}</th>" for r in raters)
        title_th = f"<th>{_h(title_col)}</th>" if title_col and original_rows else ""

        data_rows = []
        n_disagree = 0
        for rid in row_ids:
            vals = {r: label_matrix[rid].get(f"{r}|{q}") for r in raters}
            unique_vals = {v for v in vals.values() if v}
            disagree = len(unique_vals) > 1
            if disagree:
                n_disagree += 1
            cls = ' class="disagree"' if disagree else ""
            orig = original_rows.get(rid, {})
            title_td = f"<td>{_h(orig.get(title_col, ''))}</td>" if title_col and original_rows else ""
            missing = '<span style="color:#ccc">—</span>'
            cells = "".join(f"<td>{_badge(vals[rater]) if vals[rater] else missing}</td>" for rater in raters)
            data_rows.append(f"<tr{cls}><td>{_h(rid)}</td>{title_td}{cells}</tr>")

        disagree_note = ""
        if n_disagree:
            disagree_note = f'<div class="alert amber" style="margin-top:0.8rem">{n_disagree} row{"s" if n_disagree != 1 else ""} with disagreement highlighted in amber.</div>'
        else:
            disagree_note = '<div class="alert green" style="margin-top:0.8rem">Perfect agreement — all raters agree on every row.</div>'

        comparison_tables.append(f"""
<h3 style="font-size:0.95rem;font-weight:600;margin-bottom:0.8rem">{_h(q)}</h3>
<div class="scroll-x">
<table>
  <thead><tr><th>ID</th>{title_th}{header_cells}</tr></thead>
  <tbody>{"".join(data_rows)}</tbody>
</table>
</div>
{disagree_note}""")

    heatmap_html = "".join(heatmap_sections)

    return f"""
<div class="card">
  <h2>Model Comparison</h2>
  <p style="font-size:0.85rem;color:#555;margin-bottom:1.2rem">Comparing {len(raters)} raters: {model_pills}</p>
  {heatmap_html}
  <hr style="border:none;border-top:1px solid #eee;margin:1.2rem 0">
  {"<hr style='border:none;border-top:1px solid #eee;margin:1.2rem 0'>".join(comparison_tables)}
</div>"""


def _fmt_metric(val: float | None) -> str:
    if val is None:
        return "—"
    return f"{val:.3f}"


def _section_metrics(d: dict[str, Any]) -> str:
    if not d["metrics_list"]:
        return ""
    cards = []
    for m in d["metrics_list"]:
        ref = _h(m.get("reference", ""))
        cand = _h(m.get("candidate", ""))
        q = _h(m.get("question", "") or "all questions")
        metric_rows = "".join(
            f'<div class="metric-row"><span class="mname">{name}</span><span class="mval">{_fmt_metric(m.get(key))}</span></div>'
            for name, key in [("Accuracy", "accuracy"), ("Precision", "precision"), ("Recall", "recall"), ("F1", "f1")]
        )
        n = m.get("n", "?")
        pos = _h(str(m.get("positive_label", "")))
        cm_html = _confusion_matrix(m["confusion_rows"]) if m.get("confusion_rows") else ""
        class_html = ""
        if m.get("per_class"):
            class_rows = "".join(
                f'<tr><td>{_h(row["label"])}</td><td>{row["support"]}</td>'
                + "".join(f'<td>{_fmt_metric(row[key])}</td>' for key in ("precision", "recall", "f1"))
                + "</tr>" for row in m["per_class"][:MAX_TABLE_ROWS]
            )
            average_rows = "".join(
                f'<tr><td>{_h(name)} average</td><td>{row["support"]}</td>'
                + "".join(f'<td>{_fmt_metric(row[key])}</td>' for key in ("precision", "recall", "f1"))
                + "</tr>" for name, row in m.get("averages", {}).items()
            )
            coverage = m.get("coverage", {})
            class_html = (
                '<h3>Per-class scores</h3><table><thead><tr><th>Class / average</th><th>Support</th>'
                '<th>Precision</th><th>Recall</th><th>F1</th></tr></thead>'
                f'<tbody>{class_rows}{average_rows}</tbody></table>'
                f'<p>Reference coverage: {_fmt_metric(coverage.get("reference_coverage"))}. '
                f'Undefined-score policy: {_h(m.get("zero_division", "null"))}.</p>'
                f'<p>{_h(m.get("averaging_policy", ""))}</p>'
            )
        warning_html = "".join(f'<p class="alert amber">{_h(warning)}</p>' for warning in m.get("warnings", []))
        dis_rows = m.get("disagreements", [])
        dis_html = ""
        if dis_rows:
            dis_trs = "".join(
                f'<tr><td>{_h(r.get("row_id",""))}</td><td>{_badge(r.get("reference",""))}</td><td>{_badge(r.get("candidate",""))}</td></tr>'
                for r in dis_rows[:20]
            )
            dis_html = f"""
<h3 style="font-size:0.85rem;font-weight:600;margin:1rem 0 0.5rem">Disagreements ({len(dis_rows)})</h3>
<table>
  <thead><tr><th>Row ID</th><th>Reference ({ref})</th><th>Candidate ({cand})</th></tr></thead>
  <tbody>{dis_trs}</tbody>
</table>"""
        cards.append(f"""
<h3 style="font-size:0.95rem;font-weight:600;margin-bottom:1rem">
  <code>{ref}</code> vs <code>{cand}</code> — <em>{q}</em>
  <span style="font-size:0.78rem;font-weight:400;color:#888;margin-left:0.5rem">n={n}, positive={pos}</span>
</h3>
<div class="metrics-grid">
  <div>{metric_rows}</div>
  <div><div style="font-size:0.72rem;text-transform:uppercase;letter-spacing:0.05em;color:#777;margin-bottom:0.5rem">Confusion Matrix</div>{cm_html}</div>
</div>
{class_html}
{warning_html}
{dis_html}
<hr style="border:none;border-top:1px solid #eee;margin:1.2rem 0">""")

    return f"""
<div class="card">
  <h2>Metrics</h2>
  {"".join(cards[:-1]) + (cards[-1].rsplit('<hr', 1)[0] if cards else "")}
</div>"""


def _section_runs(runs: list[dict[str, Any]]) -> str:
    if not runs:
        return ""
    rows = "".join(
        f'<tr><td><code>{_h(r.get("id",""))}</code></td>'
        f'<td><span class="badge {"yes" if r.get("kind")=="full" else "other"}">{_h(r.get("kind",""))}</span></td>'
        f'<td><code>{_h(str(r.get("results","")))}</code></td></tr>'
        for r in runs
    )
    return f"""
<div class="card">
  <h2>Run History</h2>
  <table>
    <thead><tr><th>Run ID</th><th>Kind</th><th>Results</th></tr></thead>
    <tbody>{rows}</tbody>
  </table>
</div>"""


def _section_next_steps(d: dict[str, Any]) -> str:
    ps = d["project_state"]
    steps = []
    if not ps["has_generated"]:
        steps.append("Run <code>labeling generate</code> to create EDSL job files from <code>labeling.yaml</code>.")
    if not ps["has_sample"]:
        steps.append("Run <code>labeling sample --n 20</code> to draw a random sample before a full run.")
    elif not ps["has_sample_run"]:
        steps.append("Run the sample plan and record results: <code>labeling plan sample</code> then <code>labeling record run --kind sample --results ...</code>.")
    if ps["has_sample_run"] and not ps["has_full_run"]:
        steps.append("Review the sample labels, then run the full dataset: <code>labeling plan full</code>.")
    if ps["has_full_run"] and not ps["has_labels"]:
        steps.append("Import model labels: <code>labeling labels import MODEL_NAME path/to/labels.csv</code>.")
    if ps["has_labels"] and not ps["has_metrics"]:
        steps.append("Compare raters: <code>labeling metrics classification --reference REF --candidate CAND --question Q</code>.")
    if ps["has_labels"] and not ps["has_export"]:
        steps.append("Export final labels: <code>labeling export --final-label-source RATER_ID</code>.")
    if not steps:
        steps.append("Pipeline complete. Consider adding a second question or scaling to a larger dataset.")

    items = "".join(f"<li>{s}</li>" for s in steps)
    return f"""
<div class="card">
  <h2>Next Steps</h2>
  <ol class="steps">{items}</ol>
</div>"""


def render_html_report(data: dict[str, Any]) -> str:
    spec = data["spec"]
    task = data["task"]
    models_cfg = data.get("models_cfg") or []
    model_cfg = data["model_cfg"]
    profile = data["dataset_profile"]

    task_name = task.get("name") or spec.get("version") or "Labeling Project"
    task_desc = task.get("description") or ""
    if models_cfg:
        model_name = ", ".join(m.get("name") or m.get("service") or "?" for m in models_cfg)
    else:
        model_name = model_cfg.get("name") or model_cfg.get("service") or "—"
    dataset_path = (spec.get("dataset") or {}).get("path") or "—"
    row_count = profile.get("rows", "?") if profile else "?"
    date = data["generated_at"]

    total_labels = len(data["labels"])
    n_raters = len(data["raters"])
    n_yes = sum(1 for r in data["labels"] if _label_cls(r.get("label_value", "")) == "yes")
    n_no = sum(1 for r in data["labels"] if _label_cls(r.get("label_value", "")) == "no")

    # Overall agreement KPI (average across questions, only when multi-rater)
    agreement = data.get("agreement", {})
    overall_agree = sum(agreement.values()) / len(agreement) if agreement and n_raters > 1 else None
    agree_kpi = ""
    if overall_agree is not None:
        cls = _agreement_color(overall_agree)
        agree_kpi = f'<div class="kpi"><div class="value {cls}">{overall_agree * 100:.0f}%</div><div class="klabel">All-Rater Agreement</div></div>'

    kpis = f"""
<div class="kpis">
  <div class="kpi"><div class="value">{row_count}</div><div class="klabel">Dataset Rows</div></div>
  <div class="kpi"><div class="value">{total_labels}</div><div class="klabel">Total Labels</div></div>
  <div class="kpi"><div class="value green">{n_yes}</div><div class="klabel">Positive</div></div>
  <div class="kpi"><div class="value red">{n_no}</div><div class="klabel">Negative</div></div>
  <div class="kpi"><div class="value amber">{n_raters}</div><div class="klabel">Raters</div></div>
  {agree_kpi}
</div>"""

    body = "\n".join([
        kpis,
        _section_dataset(data),
        _section_model_comparison(data),
        _section_distribution(data),
        _section_labels_table(data),
        _section_metrics(data),
        _section_runs(data["runs"]),
        _section_next_steps(data),
    ])

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{_h(task_name)} — Labeling Report</title>
<style>{_CSS}</style>
</head>
<body>
<div class="page">
<header>
  <h1>{_h(task_name)}</h1>
  <div class="task-desc">{_h(task_desc)}</div>
  <div class="meta">
    <span>📅 {_h(date)}</span>
    <span>🗂 {_h(dataset_path)}</span>
    <span>🤖 {_h(model_name)}</span>
    <span>❓ {_h(", ".join(data["question_names"]) or "—")}</span>
  </div>
</header>
{body}
<footer>Generated by research-labeling &mdash; {_h(date)}</footer>
</div>
</body>
</html>"""


# ── Markdown report ───────────────────────────────────────────────────────────

def render_markdown_report(data: dict[str, Any]) -> str:
    spec = data["spec"]
    task = data["task"]
    model_cfg = data["model_cfg"]
    profile = data["dataset_profile"]

    task_name = task.get("name") or "Labeling Project"
    task_desc = task.get("description") or ""
    model_name = model_cfg.get("name") or model_cfg.get("service") or "—"
    dataset_path = (spec.get("dataset") or {}).get("path") or "—"
    row_count = profile.get("rows", "?") if profile else "?"
    date = data["generated_at"]

    lines = [
        f"# {task_name} — Labeling Report",
        "",
        f"**Date:** {date}  ",
        f"**Dataset:** {dataset_path} ({row_count} rows)  ",
        f"**Model:** {model_name}  ",
        f"**Questions:** {', '.join(data['question_names']) or '—'}  ",
        "",
        task_desc,
        "",
        "---",
        "",
    ]

    # Distribution
    if data["distributions"]:
        lines.append("## Label Distribution")
        lines.append("")
        for q in data["question_names"]:
            rater_dist = data["distributions"].get(q, {})
            if not rater_dist:
                continue
            combined: Counter = Counter()
            for c in rater_dist.values():
                combined.update(c)
            total = sum(combined.values()) or 1
            lines.append(f"### {q}")
            lines.append("")
            lines.append("| Label | Count | % |")
            lines.append("|-------|-------|---|")
            for val, cnt in combined.most_common():
                lines.append(f"| {val} | {cnt} | {cnt/total*100:.0f}% |")
            lines.append("")
            if len(rater_dist) > 1:
                all_vals = sorted({v for c in rater_dist.values() for v in c})
                header = "| Rater | " + " | ".join(all_vals) + " |"
                sep = "|" + "---|" * (len(all_vals) + 1)
                lines.append(header)
                lines.append(sep)
                for rater, counter in sorted(rater_dist.items()):
                    row_cells = " | ".join(str(counter.get(v, 0)) for v in all_vals)
                    lines.append(f"| {rater} | {row_cells} |")
                lines.append("")

    # Labels table
    if data["label_matrix"]:
        raters = data["raters"]
        q_names = data["question_names"]
        title_col = data["title_column"]
        original_rows = data["original_rows"]
        col_keys = [f"{r}|{q}" for r in raters for q in q_names]
        col_headers = [f"{r} ({q})" for r in raters for q in q_names]

        lines.append("## Labels")
        lines.append("")
        header_parts = ["ID"] + ([title_col] if title_col and original_rows else []) + col_headers
        lines.append("| " + " | ".join(header_parts) + " |")
        lines.append("|" + "---|" * len(header_parts))
        for rid in sorted(data["label_matrix"].keys(), key=lambda x: (len(x), x))[:MAX_TABLE_ROWS]:
            orig = original_rows.get(rid, {})
            row_parts = [rid]
            if title_col and original_rows:
                row_parts.append(orig.get(title_col, ""))
            for k in col_keys:
                row_parts.append(data["label_matrix"][rid].get(k, "—"))
            lines.append("| " + " | ".join(row_parts) + " |")
        lines.append("")

    # Metrics
    if data["metrics_list"]:
        lines.append("## Metrics")
        lines.append("")
        for m in data["metrics_list"]:
            lines.append(f"### {m.get('reference')} vs {m.get('candidate')} ({m.get('question', 'all')})")
            lines.append("")
            lines.append(f"n={m.get('n','?')}, positive label: `{m.get('positive_label','?')}`")
            lines.append("")
            lines.append("| Metric | Value |")
            lines.append("|--------|-------|")
            for name, key in [("Accuracy", "accuracy"), ("Precision", "precision"), ("Recall", "recall"), ("F1", "f1")]:
                val = m.get(key)
                lines.append(f"| {name} | {f'{val:.3f}' if val is not None else '—'} |")
            lines.append("")
            if m.get("per_class"):
                lines.extend(["| Class / average | Support | Precision | Recall | F1 |", "|---|---:|---:|---:|---:|"])
                entries = [(row["label"], row) for row in m["per_class"][:MAX_TABLE_ROWS]]
                entries.extend((f"{name} average", row) for name, row in m.get("averages", {}).items())
                for name, row in entries:
                    name = str(name).replace("|", "\\|").replace("\n", " ")
                    scores = " | ".join(_fmt_metric(row[key]) for key in ("precision", "recall", "f1"))
                    lines.append(f"| {name} | {row['support']} | {scores} |")
                lines.extend(["", f"Reference coverage: {_fmt_metric(m.get('coverage', {}).get('reference_coverage'))}. Undefined-score policy: {m.get('zero_division', 'null')}.",
                              m.get("averaging_policy", ""), ""])
                lines.extend(f"- {warning}" for warning in m.get("warnings", []))
                lines.append("")
            if m.get("disagreements"):
                lines.append(f"**Disagreements ({len(m['disagreements'])}):**")
                lines.append("")
                lines.append("| Row ID | Reference | Candidate |")
                lines.append("|--------|-----------|-----------|")
                for r in m["disagreements"][:20]:
                    lines.append(f"| {r.get('row_id','')} | {r.get('reference','')} | {r.get('candidate','')} |")
                lines.append("")

    # Runs
    if data["runs"]:
        lines.append("## Run History")
        lines.append("")
        lines.append("| Run ID | Kind | Results |")
        lines.append("|--------|------|---------|")
        for r in data["runs"]:
            lines.append(f"| `{r.get('id','')}` | {r.get('kind','')} | `{r.get('results','')}` |")
        lines.append("")

    # Next steps
    ps = data["project_state"]
    steps = []
    if not ps["has_generated"]:
        steps.append("`labeling generate` — create EDSL job files")
    if not ps["has_sample"]:
        steps.append("`labeling sample --n 20` — draw a sample")
    elif not ps["has_sample_run"]:
        steps.append("Run sample plan and record results")
    if ps["has_sample_run"] and not ps["has_full_run"]:
        steps.append("`labeling plan full` — plan the full-dataset run")
    if ps["has_full_run"] and not ps["has_labels"]:
        steps.append("`labeling labels import MODEL path/to/labels.csv`")
    if ps["has_labels"] and not ps["has_metrics"]:
        steps.append("`labeling metrics classification --reference REF --candidate CAND`")
    if ps["has_labels"] and not ps["has_export"]:
        steps.append("`labeling export --final-label-source RATER_ID`")
    if not steps:
        steps.append("Pipeline complete.")

    lines.append("## Next Steps")
    lines.append("")
    for i, s in enumerate(steps, 1):
        lines.append(f"{i}. {s}")
    lines.append("")
    lines.append("---")
    lines.append(f"*Generated by research-labeling — {date}*")

    return "\n".join(lines)
