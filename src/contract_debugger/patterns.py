"""Cross-entry pattern detection.

Single entries tell you what failed. The sequence tells you why:
a token expiring mid-session, a rate limit kicking in, latency
degrading, the same field breaking on every call. These patterns
only exist across entries, so per-entry diagnosis can never see
them.
"""
from collections import Counter


def _pattern(title, evidence, meaning, fix):
    return {"title": title, "evidence": evidence,
            "meaning": meaning, "fix": fix}


def detect_patterns(entries: list, results: list) -> list:
    patterns = []
    statuses = [e.get("status") or 0 for e in entries]

    # Auth cliff: successes, then 401/403 from some point on.
    first_auth_fail = next(
        (i for i, s in enumerate(statuses) if s in (401, 403)), None)
    if first_auth_fail:
        before_ok = sum(1 for s in statuses[:first_auth_fail]
                        if 200 <= s < 300)
        after_auth = sum(1 for s in statuses[first_auth_fail:]
                         if s in (401, 403))
        if before_ok >= 1 and after_auth >= 2:
            patterns.append(_pattern(
                "Auth cliff — credential stopped working "
                "mid-session",
                f"{before_ok} successful call(s), then "
                f"{after_auth} auth failures starting at entry "
                f"{first_auth_fail + 1}.",
                "The credential was valid, then wasn't. Classic "
                "token expiry: access tokens live minutes to an "
                "hour, and nothing refreshed this one.",
                "Implement token refresh before expiry, or "
                "re-authenticate on first 401 and retry once. "
                "Check the token's exp claim against session "
                "length."))

    # Rate-limit onset.
    first_429 = next((i for i, s in enumerate(statuses)
                      if s == 429), None)
    if first_429 is not None and first_429 >= 2:
        count_429 = statuses.count(429)
        patterns.append(_pattern(
            "Rate limit kicked in",
            f"First 429 at entry {first_429 + 1} after "
            f"{first_429} calls; {count_429} total.",
            "Calls succeeded until a quota window filled. "
            "Burst traffic or a retry loop usually does this.",
            "Add backoff with jitter, cache repeat calls, and "
            "check for retry storms multiplying request volume."))

    # Same violation field repeatedly: systematic drift.
    fields = Counter()
    for r in results:
        for v in r.get("violations", []):
            if v.field != "(status)":
                fields[(v.field, v.kind)] += 1
    for (field, kind), count in fields.most_common(3):
        if count >= 3:
            patterns.append(_pattern(
                f"Systematic drift on '{field}'",
                f"Same {kind} violation on {count} entries.",
                "One field breaking the same way every time is "
                "not random data — the producer changed, or the "
                "contract did, and nobody told the other side.",
                "Find which side changed recently (deploy, spec "
                "version) and align them; add a contract test so "
                "the next change fails in CI, not production."))

    # Latency degradation: second half much slower than first.
    times = [e.get("time_ms") or 0 for e in entries]
    if len(times) >= 6:
        half = len(times) // 2
        first = sorted(times[:half])[half // 2]
        second = sorted(times[half:])[len(times[half:]) // 2]
        if first > 0 and second > first * 2 and second > 1000:
            patterns.append(_pattern(
                "Latency degrading across the session",
                f"Median response {int(first)} ms in the first "
                f"half, {int(second)} ms in the second.",
                "The API got slower as the session went on: "
                "resource exhaustion, a degrading dependency, or "
                "growing payloads.",
                "Compare payload sizes early vs late; check "
                "whether one endpoint accounts for the slowdown; "
                "set client timeouts so slow becomes failed-fast, "
                "not hung."))

    # Everything failing: environment, not contract.
    if len(statuses) >= 3 and all(s >= 400 or s == 0
                                  for s in statuses):
        patterns.append(_pattern(
            "Every call failed — suspect environment first",
            f"All {len(statuses)} entries failed "
            f"(statuses: {sorted(set(statuses))}).",
            "When nothing succeeds, per-field contract issues "
            "are rarely the story. Wrong environment, dead "
            "service, or a gateway in front of everything.",
            "Verify base URL/environment, service health, and "
            "that requests reach the API at all (one curl call "
            "outside the browser settles it)."))

    return patterns
