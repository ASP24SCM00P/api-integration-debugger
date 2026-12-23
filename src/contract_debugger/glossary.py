"""Hover glossary: Dumb It Down, inside the report.

Beginners hit words like "preflight" mid-diagnosis and stall.
Every glossary term in the report gets a dotted underline; hovering
(or tapping) shows a plain-English explanation — meaning first,
no word salad. Some terms carry a tiny diagram.
"""
import html
import re

GLOSSARY = {
    "preflight": (
        "Before a browser lets a page call an API on another "
        "domain with custom headers, it first sends a permission "
        "check: an OPTIONS request asking 'is this allowed?' "
        "That check is the preflight. If the API doesn't say yes, "
        "the browser blocks the real request — it never gets sent.",
        "Browser --OPTIONS (may I?)--> API\n"
        "Browser <--405, no permission-- API\n"
        "Browser: real request BLOCKED, never sent"),
    "cors": (
        "Cross-Origin Resource Sharing. Browsers block pages from "
        "calling APIs on other domains unless the API explicitly "
        "allows it with Access-Control-Allow-Origin headers. "
        "It's a browser safety rule, not an API failure — the "
        "same call from curl or a backend usually works.",
        None),
    "contract": (
        "The agreement between caller and API: which fields exist, "
        "their types, and allowed values. Here it means the "
        "OpenAPI spec. 'Contract drift' is when real traffic stops "
        "matching that agreement.",
        None),
    "openapi": (
        "A standard file format (JSON or YAML) that describes an "
        "API: its endpoints, request/response shapes, auth, and "
        "errors. It's the contract this tool checks traffic "
        "against.",
        None),
    "har": (
        "HTTP Archive: a JSON recording of network traffic — every "
        "request and response your browser made. DevTools can save "
        "one from the Network tab. This tool reads it like a "
        "flight recorder.",
        None),
    "payload": (
        "The actual data sent in a request (or returned in a "
        "response), usually JSON. Headers are the envelope; the "
        "payload is the letter inside.",
        None),
    "endpoint": (
        "One specific API address + method, like POST /pet. "
        "Think of it as one door into the API, each door expecting "
        "a specific shape of data.",
        None),
    "enum": (
        "A field that may only be one of a fixed list of values, "
        "like status: available | pending | sold. Anything else "
        "('banana') breaks the contract.",
        None),
    "oauth2": (
        "The standard 'log in and get a token' system. Your app "
        "sends the user to an auth server, gets back a token, and "
        "sends that token with API calls. Scopes say what the "
        "token is allowed to do.",
        None),
    "scope": (
        "A permission attached to a token, like write:pets. A "
        "valid token without the right scope still gets 403 — "
        "you're authenticated, just not allowed to do this.",
        None),
    "401": (
        "HTTP status meaning 'who are you?' — no valid credential "
        "arrived. Expired token, wrong-environment token, or the "
        "header never got sent.",
        None),
    "403": (
        "HTTP status meaning 'I know who you are, and no.' The "
        "credential is valid but lacks permission: wrong scope, "
        "IP blocklist, or someone else's resource.",
        None),
    "404": (
        "HTTP status meaning 'nothing here.' For APIs it's often "
        "not a missing resource but a wrong base URL or missing "
        "version prefix like /api/v3.",
        None),
    "429": (
        "HTTP status meaning 'slow down.' You exceeded the API's "
        "rate limit. The fix is backoff: wait, then retry, "
        "waiting longer each time.",
        None),
    "rate limit": (
        "A cap on how many requests you may make per minute/hour. "
        "Exceed it and the API returns 429 until the window "
        "resets.",
        None),
    "idempotent": (
        "Safe to repeat: doing it twice has the same effect as "
        "once. GET and PUT usually are; POST create usually "
        "isn't — retrying it can create duplicates.",
        None),
    "webhook": (
        "The API calls you instead of you calling it: when "
        "something happens, it POSTs an event to your URL. "
        "Debugging shifts from 'my request failed' to 'their "
        "event never arrived / arrived malformed.'",
        None),
    "csrf": (
        "Cross-Site Request Forgery: a malicious site tricks your "
        "browser into sending a request to an API you're logged "
        "into, riding your cookies. Defenses: SameSite cookies, "
        "CSRF tokens, checking Origin.",
        None),
    "access control": (
        "The rules deciding who may do what. Broken access "
        "control (OWASP #1) is when the API checks you're logged "
        "in but not that this record is yours — the classic "
        "change-the-ID-in-the-URL bug.",
        None),
    "jwt": (
        "JSON Web Token: a signed token carrying claims like who "
        "you are (sub), who issued it (iss), and when it expires "
        "(exp). Most 401s are an expired exp.",
        None),
    "waf": (
        "Web Application Firewall: a bouncer in front of the API "
        "that blocks suspicious traffic. It can return HTML "
        "challenge pages where your client expected JSON.",
        None),
    "gateway": (
        "Infrastructure sitting in front of the API — auth, "
        "routing, rate limits. When it intercepts a call, you "
        "get its response (often an HTML login page), not the "
        "API's.",
        None),
    "backoff": (
        "Retrying with increasing waits (1s, 2s, 4s...) plus a "
        "little randomness. Prevents retry storms from keeping "
        "a struggling API down.",
        None),
}

# Learn-more links shown inside glossary tooltips. Add articles
# here as you find good ones — one line per term.
LEARN_MORE = {
    "preflight": ("MDN: CORS preflight",
                  "https://developer.mozilla.org/en-US/docs/"
                  "Web/HTTP/CORS#preflighted_requests"),
    "cors": ("MDN: CORS guide",
             "https://developer.mozilla.org/en-US/docs/Web/HTTP/CORS"),
    "openapi": ("OpenAPI specification",
                "https://spec.openapis.org/oas/latest.html"),
    "oauth2": ("OAuth 2.0 simplified",
               "https://aaronparecki.com/oauth-2-simplified/"),
    "csrf": (
        "Cross-Site Request Forgery: a malicious site tricks your "
        "browser into sending a request to an API you're logged "
        "into, riding your cookies. Defenses: SameSite cookies, "
        "CSRF tokens, checking Origin.",
        None),
    "access control": (
        "The rules deciding who may do what. Broken access "
        "control (OWASP #1) is when the API checks you're logged "
        "in but not that this record is yours — the classic "
        "change-the-ID-in-the-URL bug.",
        None),
    "jwt": ("jwt.io introduction",
            "https://jwt.io/introduction"),
    "401": ("MDN: 401 Unauthorized",
            "https://developer.mozilla.org/en-US/docs/Web/HTTP/"
            "Status/401"),
    "403": ("MDN: 403 Forbidden",
            "https://developer.mozilla.org/en-US/docs/Web/HTTP/"
            "Status/403"),
    "404": ("MDN: 404 Not Found",
            "https://developer.mozilla.org/en-US/docs/Web/HTTP/"
            "Status/404"),
    "429": ("MDN: 429 Too Many Requests",
            "https://developer.mozilla.org/en-US/docs/Web/HTTP/"
            "Status/429"),
    "har": ("HAR format spec",
            "https://w3c.github.io/web-performance/specs/HAR/Overview.html"),
    "webhook": ("What are webhooks",
                "https://www.redhat.com/en/topics/automation/"
                "what-is-a-webhook"),
    "idempotent": ("MDN: Idempotent methods",
                   "https://developer.mozilla.org/en-US/docs/Web/"
                   "HTTP/Methods#idempotent_methods"),
    "csrf": ("MDN: CSRF attacks",
             "https://developer.mozilla.org/en-US/docs/Web/"
             "Security/Attacks/CSRF"),
    "access control": ("OWASP A01: Broken Access Control",
                       "https://top10.owasp.org/2021/"
                       "A01_2021-Broken_Access_Control/"),
    "403": ("OWASP A01: Broken Access Control",
            "https://top10.owasp.org/2021/"
            "A01_2021-Broken_Access_Control/"),
    "rate limit": ("Rate limiting explained",
                   "https://www.cloudflare.com/learning/bots/"
                   "what-is-rate-limiting/"),
}

# Broader reading for the report footer — not tied to one term.
MORE_READING = [
    ("How to use an API (Zapier) — gentle start for newcomers",
     "https://zapier.com/blog/how-to-use-api/"),
    ("HTTP response status codes (MDN)",
     "https://developer.mozilla.org/en-US/docs/Web/HTTP/Status"),
    ("Getting started with OpenAPI",
     "https://learn.openapis.org/"),
    ("The Beginner's Guide to API Integrations (Prismatic)",
     "https://prismatic.io/guides/api-integrations-beginners-guide/"),
    ("OpenTelemetry: signals (traces, metrics, logs)",
     "https://opentelemetry.io/docs/concepts/signals/"),
]

_TERMS = sorted(GLOSSARY, key=len, reverse=True)
_PATTERN = re.compile(
    r"\b(" + "|".join(re.escape(t) for t in _TERMS) + r")\b",
    re.IGNORECASE)


def glossify(text: str) -> str:
    """Escape text, then wrap glossary terms in hover spans."""
    escaped = html.escape(str(text))
    seen = set()

    def replace(match):
        term = match.group(0)
        key = term.lower()
        if key in seen:
            return term
        seen.add(key)
        definition, diagram = GLOSSARY[key]
        tip = html.escape(definition)
        if diagram:
            tip += "<br><br><code>" + html.escape(diagram) \
                .replace("\n", "<br>") + "</code>"
        if key in LEARN_MORE:
            label, url = LEARN_MORE[key]
            tip += (f'<br><br><a href="{html.escape(url)}" '
                    f'target="_blank" rel="noopener" '
                    f'style="color:#9db4ff">Learn more: '
                    f'{html.escape(label)}</a>')
        return (f'<span class="gloss" tabindex="0">{term}'
                f'<span class="gloss-tip">{tip}</span></span>')

    return _PATTERN.sub(replace, escaped)
