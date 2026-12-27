"""Render a standalone HTML report: expected vs actual, per entry.

No dependencies, no server: the CLI writes one self-contained .html
file you can open in a browser or attach to a CI run.
"""
import html
import json

from .glossary import LEARN_MORE, MORE_READING, glossify
from .knowledge import STAGES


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


def _owner(finding):
    """Who probably fixes this: you, the API team, or the environment."""
    cat = (finding.get("category") or "").lower()
    if cat in ("contract", "request"):
        return ("Your code", "owner-you")
    if cat in ("auth", "environment", "network", "cors"):
        return ("Setup / environment", "owner-env")
    if cat in ("server", "response", "upstream"):
        return ("API side", "owner-api")
    return ("Start here", "owner-you")


def _plain_english(result):
    """One sentence a beginner can repeat back: the aha line."""
    violations = result["violations"]
    findings = result.get("findings", [])
    endpoint = result["endpoint"]
    if not violations and not findings:
        return (f"{endpoint} worked as expected. "
                "Nothing to fix here.")
    if findings:
        first = findings[0]
        return (f"{endpoint}: {first['title'].rstrip('.')}. "
                f"{first['expectation']}")
    v = violations[0]
    more = (f" Plus {len(violations) - 1} more below."
            if len(violations) > 1 else "")
    return (f"{endpoint} sent `{v.field}` as {v.actual}, but the "
            f"contract expects {v.expected}.{more}")


def _verdict(results, matched, total_entries, total_violations):
    """The top banner: health score + the one thing to fix first."""
    checked = max(matched, 1)
    clean = sum(1 for r in results
                if not r["violations"] and not r.get("findings"))
    attention = sum(1 for r in results
                    if not r["violations"] and r.get("findings"))
    score = round(100 * clean / checked) if matched else 0
    if total_violations == 0 and attention:
        headline = (f"{attention} call"
                    f"{'s' if attention != 1 else ''} need"
                    f"{'s' if attention == 1 else ''} attention")
        first = next(r for r in results if r.get("findings"))
        sub = ("No contract violations, but something is off. "
               "Start here: " + _plain_english(first))
        cls = "verdict-warn"
    elif total_violations == 0 and matched:
        headline = "Everything looks healthy"
        sub = ("Every call checked did what was expected. "
               "This is what healthy integration traffic looks like.")
        cls = "verdict-ok"
    elif not matched:
        headline = "Nothing matched the contract"
        sub = ("No captured call hit an endpoint in the spec. That "
               "usually means wrong host, wrong version, or the "
               "browser blocked the call before it left — see the "
               "diagnosis below.")
        cls = "verdict-bad"
    else:
        headline = (f"{total_violations} thing"
                    f"{'s' if total_violations != 1 else ''} broke "
                    "the contract")
        first_bad = next(r for r in results if r["violations"])
        sub = ("Fix first: " + _plain_english(first_bad))
        cls = "verdict-bad" if score < 50 else "verdict-warn"
    return f"""
<div class="verdict {cls}">
  <div class="score"><div class="score-num">{clean}/{checked}</div>
    <div class="score-label">calls clean</div></div>
  <div><h2 class="verdict-head">{_esc(headline)}</h2>
  <p class="verdict-sub">{glossify(sub)}</p></div>
</div>"""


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


# One line of senior-dev wisdom per problem family: the thing a
# senior says to a junior before they start changing code.
_SENIOR_NOTE = {
    "contract": "When the shape is wrong, compare your payload "
                "against the spec field by field before touching "
                "logic. Nine times out of ten it is a rename, a "
                "type, or a version mismatch.",
    "auth": "401 means 'who are you', 403 means 'not you'. "
            "Different problems, different fixes — never debug "
            "them the same way.",
    "environment": "If it works in one place and not another, "
                   "the code is rarely the difference. Compare "
                   "URLs, keys, and config between environments "
                   "first.",
}


def _journey_html(finding) -> str:
    """The trip picture: a track with stations. Green = passed,
    red = stopped here, grey = never reached."""
    stage = finding.get("stage")
    if stage is None:
        return ""
    cells = []
    for i, name in enumerate(STAGES):
        if i < stage:
            cls, mark = "j-ok", "&#10003;"
        elif i == stage:
            cls, mark = "j-bad", "&#10007;"
        else:
            cls, mark = "j-never", str(i + 1)
        cells.append(
            f'<div class="j-station {cls}">'
            f'<span class="j-dot">{mark}</span>'
            f'<span class="j-name">{name}</span></div>')
    pct = round(100 * stage / (len(STAGES) - 1))
    never = STAGES[stage + 1:]
    note = ""
    if never:
        note = (f'<p class="j-note">Stopped at '
                f'<strong>{STAGES[stage]}</strong> — '
                f'{" and ".join(never)} never happened. '
                f'Whatever is wrong, it is not in there.</p>')
    return (f'<div class="journey" style="--j-pct:{pct}%">'
            + "".join(cells) + "</div>" + note +
            '<p class="j-caption">Typical order — servers '
            'do not all check in the same sequence.</p>')


def _findings_html(findings) -> str:
    """Diagnosis, the way a senior walks a junior through it:
    what happened, the usual cause, what to do — in that order,
    and nothing else unless they ask for more."""
    if not findings:
        return ""
    blocks = []
    for f in findings:
        owner, owner_cls = _owner(f)
        causes = f["likely_causes"]
        usual = glossify(causes[0]) if causes else ""
        others = "".join(f"<li>{glossify(c)}</li>"
                         for c in causes[1:])
        others_html = (
            f"<details><summary>Other possibilities</summary>"
            f"<ul>{others}</ul></details>" if others else "")
        steps = list(f["checks"][:2]) + [f["fix"]]
        steps_html = "".join(
            f"<li>{glossify(step)}</li>" for step in steps)
        note = _SENIOR_NOTE.get((f["category"] or "").lower(), "")
        note_html = (f'<p class="senior-note">{glossify(note)}</p>'
                     if note else "")
        blocks.append(f"""
    <div class="finding">
      <h4>{glossify(f['title'])}
        <span class="badge {owner_cls}">{owner}</span></h4>
      {_journey_html(f)}
      <p class="what">{glossify(f['expectation'])}</p>
      {f'<p class="why-rule">{glossify(f["why"])}</p>' if f.get("why") else ""}
      <p class="usual"><strong>Usually it's this:</strong> {usual}</p>
      {others_html}
      <p class="do-label">Do this</p>
      <ol class="do-steps">{steps_html}</ol>
      {note_html}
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
    clean = sum(1 for r in results
                if not r["violations"] and not r.get("findings"))

    sections = []
    for r in results:
        violations = r["violations"]
        findings = r.get("findings", [])
        if violations:
            status_cls = "fail"
            status_text = f"{len(violations)} violation(s)"
        elif findings:
            status_cls = "warn"
            status_text = "needs attention"
        else:
            status_cls = "ok"
            status_text = "clean"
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
  <div class="aha"><span class="aha-label">What happened</span>
    {glossify(_plain_english(r))}</div>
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
  .badge.warn {{ background: #fff3d6; color: #7a5200; }}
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
  .cols {{ display: grid; grid-template-columns: minmax(0,1fr) minmax(0,1fr); gap: 1rem; }}
  @media (max-width: 700px) {{ .cols {{ grid-template-columns: 1fr; }} }}
  pre {{ background: #14141f; color: #e8e8f0; border-radius: 8px;
         padding: .9rem; overflow: auto; font-size: .85rem;
         line-height: 1.45; max-height: 420px;
         white-space: pre-wrap; word-break: break-word; }}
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

  .verdict {{ display: flex; gap: 1.25rem; align-items: center;
             border-radius: 14px; padding: 1.1rem 1.25rem;
             margin: 1rem 0; border: 1px solid #e2e2ea;
             background: #fff; }}
  .verdict-ok {{ border-left: 6px solid #1d9e4b; }}
  .verdict-warn {{ border-left: 6px solid #e8a13a; }}
  .verdict-bad {{ border-left: 6px solid #d93a3a; }}
  .score {{ text-align: center; min-width: 84px; }}
  .score-num {{ font-size: 2.6rem; font-weight: 800; line-height: 1; }}
  .verdict-ok .score-num {{ color: #146c2e; }}
  .verdict-warn .score-num {{ color: #b56a00; }}
  .verdict-bad .score-num {{ color: #a11313; }}
  .score-label {{ color: #666; font-size: .78rem;
                 text-transform: uppercase; letter-spacing: .04em; }}
  .verdict-head {{ margin: 0 0 .3rem; font-size: 1.25rem; }}
  .verdict-sub {{ margin: 0; color: #444; font-size: .95rem;
                 line-height: 1.5; }}
  .aha {{ background: #f4f4ff; border: 1px solid #dcdcff;
         border-radius: 10px; padding: .8rem 1rem; margin: .75rem 0;
         font-size: .97rem; line-height: 1.55; }}
  .aha-label {{ display: block; font-size: .72rem; font-weight: 700;
               text-transform: uppercase; letter-spacing: .06em;
               color: #5555b8; margin-bottom: .25rem; }}
  .badge.owner-you {{ background: #fff3d6; color: #7a5200; }}
  .badge.owner-api {{ background: #e3f0ff; color: #14509e; }}
  .badge.owner-env {{ background: #ffe9f3; color: #9e1460; }}
  @media (max-width: 600px) {{
    .verdict {{ flex-direction: column; align-items: flex-start; }}
    .cards {{ flex-direction: column; }} }}

  .finding .what {{ font-size: .97rem; line-height: 1.55; }}
  .journey {{ position: relative; display: flex;
              justify-content: space-between;
              margin: 1rem .4rem .4rem; }}
  .journey::before {{ content: ""; position: absolute;
              left: 10%; right: 10%; top: 13px; height: 3px;
              border-radius: 2px; background: #e4e4ec; }}
  .journey::after {{ content: ""; position: absolute;
              left: 10%; top: 13px; height: 3px;
              border-radius: 2px; background: #1d9e4b;
              width: calc(var(--j-pct) * .8); }}
  .j-station {{ position: relative; z-index: 1; flex: 1;
              display: flex; flex-direction: column;
              align-items: center; gap: .35rem;
              text-align: center; }}
  .j-dot {{ width: 26px; height: 26px; border-radius: 50%;
              display: flex; align-items: center;
              justify-content: center; font-size: .8rem;
              font-weight: 700; background: #fff;
              border: 2px solid #d8d8e2; color: #aaa; }}
  .j-ok .j-dot {{ background: #1d9e4b; border-color: #1d9e4b;
              color: #fff; }}
  .j-bad .j-dot {{ background: #d93a3a; border-color: #d93a3a;
              color: #fff; width: 30px; height: 30px;
              font-size: .95rem; margin-top: -2px;
              box-shadow: 0 0 0 5px #fde4e4; }}
  .j-name {{ font-size: .78rem; color: #555; }}
  .j-bad .j-name {{ color: #a11313; font-weight: 700; }}
  .j-never .j-name {{ color: #b5b5c0;
              text-decoration: line-through; }}
  .j-note {{ font-size: .88rem; color: #555;
              text-align: center; margin: .2rem 0 .6rem; }}
  .j-caption {{ font-size: .75rem; color: #aaa;
              text-align: center; margin: 0 0 .6rem; }}
  .why-rule {{ color: #555; font-size: .9rem;
              line-height: 1.55; border-left: 2px solid #dcdcff;
              padding-left: .7rem; margin: .5rem 0; }}
  .finding .usual {{ background: #fff8e8; border-radius: 8px;
                    padding: .55rem .8rem; font-size: .93rem; }}
  .finding details {{ margin: .4rem 0; font-size: .9rem;
                     color: #555; }}
  .finding summary {{ cursor: pointer; color: #5555b8; }}
  .do-label {{ font-size: .72rem; font-weight: 700;
              text-transform: uppercase; letter-spacing: .06em;
              color: #146c2e; margin: .7rem 0 .2rem; }}
  .do-steps {{ margin: .2rem 0 .5rem; padding-left: 1.3rem;
              font-size: .93rem; line-height: 1.55; }}
  .do-steps li:last-child {{ font-weight: 600; }}
  .senior-note {{ border-left: 3px solid #e8a13a;
                 background: #fffdf5; padding: .5rem .8rem;
                 font-size: .9rem; color: #5a4a1a;
                 border-radius: 0 8px 8px 0; }}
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
{_verdict(results, matched, total_entries, total_violations)}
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
