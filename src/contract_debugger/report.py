"""Render a standalone HTML report: expected vs actual, per entry.

No dependencies, no server: the CLI writes one self-contained .html
file you can open in a browser or attach to a CI run.
"""
import html
import json

from .glossary import LEARN_MORE, MORE_READING, glossify


def _esc(value) -> str:
    return html.escape(str(value))


def _payload_html(payload, violations) -> str:
    """Pretty JSON with violating field lines highlighted."""
    if payload is None:
        return '<p class="muted">No JSON body.</p>'
    bad_leaves = {v.field.split(".")[-1].strip("[]0123456789")
                  for v in violations}
    lines = json.dumps(payload, indent=2).splitlines()
    out = []
    for line in lines:
        stripped = line.strip()
        key = stripped.split('"')[1] if stripped.startswith('"') else None
        cls = ' class="bad"' if key in bad_leaves else ""
        out.append(f"<span{cls}>{_esc(line)}</span>")
    return "<pre>" + "\n".join(out) + "</pre>"


def _violation_rows(violations) -> str:
    rows = []
    for v in violations:
        rows.append(
            "<tr>"
            f"<td>{_esc(v.location)}</td>"
            f"<td><code>{_esc(v.field)}</code></td>"
            f"<td>{_esc(v.kind)}</td>"
            f"<td>{_esc(v.expected)}</td>"
            f"<td>{_esc(v.actual)}</td>"
            "</tr>")
    return "\n".join(rows)


def _findings_html(findings) -> str:
    if not findings:
        return ""
    blocks = []
    for f in findings:
        causes = "".join(f"<li>{glossify(c)}</li>"
                         for c in f["likely_causes"])
        checks = "".join(f"<li>{glossify(c)}</li>" for c in f["checks"])
        blocks.append(f"""
    <div class="finding">
      <h4>{glossify(f['title'])}
        <span class="badge cat">{_esc(f['category'])}</span></h4>
      <p><strong>What the API expects:</strong> {glossify(f['expectation'])}</p>
      <p><strong>Likely causes</strong></p><ul>{causes}</ul>
      <p><strong>Check next</strong></p><ul>{checks}</ul>
      <p><strong>Fix:</strong> {glossify(f['fix'])}</p>
    </div>""")
    return '<h3>Diagnosis</h3>' + "".join(blocks)


def _patterns_html(patterns) -> str:
    if not patterns:
        return ""
    blocks = []
    for p in patterns:
        blocks.append(
            '<div class="finding">'
            f"<h4>{glossify(p['title'])}</h4>"
            f"<p><strong>Evidence:</strong> {glossify(p['evidence'])}</p>"
            f"<p><strong>What it means:</strong> "
            f"{glossify(p['meaning'])}</p>"
            f"<p><strong>Fix:</strong> {glossify(p['fix'])}</p>"
            "</div>")
    return ('<section class="entry"><h2>Session patterns</h2>'
            "<p class=\"muted\">What the sequence of calls reveals "
            "that no single entry can.</p>"
            + "".join(blocks) + "</section>")


def render_html(title: str, results: list, total_entries: int,
                matched_count=None, patterns=None) -> str:
    """results: list of dicts with endpoint, url, status, request_json,
    response_json, violations."""
    matched = matched_count if matched_count is not None \
        else len(results)
    total_violations = sum(len(r["violations"]) for r in results)
    clean = sum(1 for r in results if not r["violations"])

    sections = []
    for r in results:
        violations = r["violations"]
        status_cls = "ok" if not violations else "fail"
        status_text = "clean" if not violations else \
            f"{len(violations)} violation(s)"
        req_v = [v for v in violations if v.location == "request"]
        res_v = [v for v in violations if v.location == "response"]
        table = ""
        if violations:
            table = (
                "<table><thead><tr><th>Where</th><th>Field</th>"
                "<th>Kind</th><th>Expected</th><th>Actual</th></tr>"
                f"</thead><tbody>{_violation_rows(violations)}"
                "</tbody></table>")
        sections.append(f"""
<section>
  <h2>{_esc(r['endpoint'])}
    <span class="badge {status_cls}">{status_text}</span></h2>
  <p class="muted">{_esc(r['url'])} &middot; HTTP {_esc(r['status'])}</p>
  {table}
  {_findings_html(r.get('findings', []))}
  <div class="cols">
    <div><h3>Request</h3>{_payload_html(r['request_json'], req_v)}</div>
    <div><h3>Response</h3>{_payload_html(r['response_json'], res_v)}</div>
  </div>
</section>""")

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>{_esc(title)} — contract report</title>
<style>
  body {{ font-family: -apple-system, "Segoe UI", sans-serif;
         margin: 2rem auto; max-width: 960px; padding: 0 1rem;
         color: #1a1a2e; background: #fafafa; }}
  h1 {{ font-size: 1.5rem; }}
  .cards {{ display: flex; gap: 1rem; margin: 1rem 0; }}
  .card {{ background: #fff; border: 1px solid #e2e2ea;
           border-radius: 10px; padding: 1rem 1.25rem; flex: 1; }}
  .card .num {{ font-size: 1.8rem; font-weight: 700; }}
  .card .label {{ color: #666; font-size: .85rem; }}
  section {{ background: #fff; border: 1px solid #e2e2ea;
             border-radius: 10px; padding: 1rem 1.25rem;
             margin: 1rem 0; }}
  .badge {{ font-size: .8rem; padding: .15rem .6rem;
            border-radius: 999px; vertical-align: middle; }}
  .badge.ok {{ background: #e3f6e8; color: #146c2e; }}
  .badge.fail {{ background: #fde4e4; color: #a11313; }}
  .badge.cat {{ background: #e8e8f8; color: #33337a;
                text-transform: uppercase; font-size: .68rem; }}
  .finding {{ border-left: 3px solid #6a6ae0; padding: .25rem 0
              .25rem 1rem; margin: .9rem 0; }}
  .finding h4 {{ margin: .3rem 0; }}
  .finding p {{ margin: .35rem 0; font-size: .93rem; }}
  .finding ul {{ margin: .25rem 0 .5rem; padding-left: 1.2rem;
                 font-size: .93rem; }}
  .muted {{ color: #777; font-size: .9rem; }}
  table {{ border-collapse: collapse; width: 100%; margin: .75rem 0; }}
  th, td {{ text-align: left; padding: .4rem .6rem;
            border-bottom: 1px solid #eee; font-size: .92rem; }}
  .cols {{ display: grid; grid-template-columns: 1fr 1fr; gap: 1rem; }}
  @media (max-width: 700px) {{ .cols {{ grid-template-columns: 1fr; }} }}
  pre {{ background: #14141f; color: #e8e8f0; border-radius: 8px;
         padding: .9rem; overflow-x: auto; font-size: .85rem;
         line-height: 1.45; }}
  pre span {{ display: block; }}
  pre span.bad {{ background: rgba(255, 80, 80, .25);
                  border-radius: 3px; }}
  .gloss {{ border-bottom: 1.5px dotted #6a6ae0; cursor: help;
            position: relative; }}
  .gloss-tip {{ display: none; position: absolute; left: 0;
                bottom: 1.4em; z-index: 10; width: 320px;
                background: #14141f; color: #f0f0f8;
                border-radius: 10px; padding: .8rem .9rem;
                font-size: .88rem; line-height: 1.5;
                font-weight: 400; text-align: left;
                box-shadow: 0 8px 24px rgba(0,0,0,.25); }}
  .gloss-tip code {{ display: block; background: #23233a;
                     border-radius: 6px; padding: .5rem .6rem;
                     font-size: .8rem; white-space: normal; }}
  .gloss:hover .gloss-tip, .gloss:focus .gloss-tip {{
                display: block; }}
</style>
</head>
<body>
<h1>{_esc(title)} — contract report</h1>
<p class="muted">Dotted-underlined words have plain-English explanations — hover or tap them.</p>
<div class="cards">
  <div class="card"><div class="num">{matched}</div>
    <div class="label">entries matched (of {total_entries})</div></div>
  <div class="card"><div class="num">{total_violations}</div>
    <div class="label">contract violations</div></div>
  <div class="card"><div class="num">{clean}</div>
    <div class="label">clean entries</div></div>
</div>
{_patterns_html(patterns or [])}
{''.join(sections) if sections else
 '<p class="muted">No entries matched any endpoint in the spec.</p>'}
<section class="entry">
<h2>Learning API integrations?</h2>
<p class="muted">Good starting points for the concepts in this
report. Hover any dotted-underlined word above for a plain-English
explanation, then go deeper here:</p>
<ul>
{''.join(f'<li><a href="{_esc(url)}" target="_blank" '
         f'rel="noopener">{_esc(label)}</a></li>'
         for label, url in list(LEARN_MORE.values()) + MORE_READING)}
</ul>
</section>
</body>
</html>
"""
