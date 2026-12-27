"""Verify factual claims against evidence with TypeSafe Jev.

Calls POST /v1/systemone directly. The TypeSafe SDK is not a dependency:
the request is one JSON POST, and this package otherwise depends only on numpy.

Jev only confirms text-sourced facts. A verdict is never pick confidence and
never rewrites published ratings.
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from nfl_advisor.errors import OpsError

DEFAULT_BASE_URL = "https://api.typesafe.ai"
DEFAULT_MODEL = "jev-latest"
DEFAULT_AUTO_ACCEPT = 0.8
SYSTEMONE_PATH = "/v1/systemone"
RETRY_STATUSES = (429, 500, 502, 503, 504, 529)
PROTECTED_NAMES = {"ratings.json", "picks.json", "page_after.tsx"}

WHAT_JEV_IS = (
    "Jev only confirms text-sourced facts. It is never pick confidence "
    "and never rewrites published ratings."
)

RELATION_CRITERIA = {
    "supports": "The evidence states the claim or directly implies that it is true",
    "contradicts": "The evidence states the opposite of the claim or implies it is false",
    "says_nothing": "The evidence does not address what the claim asserts, either way",
}
RELATION_TO_VERDICT = {
    "supports": "verified",
    "contradicts": "contradicted",
    "says_nothing": "unsupported",
}


def refuse_protected_out(path):
    """Refuse to overwrite published ratings, picks, or a Page snapshot."""
    target = Path(path)
    name = target.name
    if name in PROTECTED_NAMES or name.endswith(".tsx"):
        raise OpsError(f"refusing to write {name}")


def redact(text, secret):
    """Strip the API key from any string that might be printed."""
    if text is None:
        return ""
    rendered = str(text)
    if secret:
        rendered = rendered.replace(secret, "[redacted]")
    return rendered


def read_api_key(environ=None):
    env = os.environ if environ is None else environ
    key = (env.get("TYPESAFE_API_KEY") or "").strip()
    if not key:
        raise OpsError("TYPESAFE_API_KEY is unset")
    return key


def resolve_endpoint(environ=None):
    """Return the System One URL.

    TYPESAFE_ENDPOINT is the cookbook override. TYPESAFE_BASE_URL is the SDK
    name for the same API root. Either may be a base URL or the full path.
    """
    env = os.environ if environ is None else environ
    raw = (env.get("TYPESAFE_ENDPOINT") or env.get("TYPESAFE_BASE_URL") or DEFAULT_BASE_URL).strip()
    if not raw:
        raw = DEFAULT_BASE_URL
    raw = raw.rstrip("/")
    if raw.endswith(SYSTEMONE_PATH):
        return raw
    return raw + SYSTEMONE_PATH


def _as_claim(item, index):
    if isinstance(item, str):
        text = item.strip()
        if not text:
            raise OpsError(f"claim {index} is empty")
        return {"id": f"claim-{index}", "text": text}
    if isinstance(item, dict):
        text = item.get("text") or item.get("claim")
        if not isinstance(text, str) or not text.strip():
            raise OpsError(f"claim {index} needs a text or claim string")
        claim_id = item.get("id") or f"claim-{index}"
        return {"id": str(claim_id), "text": text.strip()}
    raise OpsError(f"claim {index} must be a string or an object with text")


def _as_evidence(item, index):
    if isinstance(item, str):
        text = item.strip()
        if not text:
            raise OpsError(f"evidence {index} is empty")
        return {"id": f"evidence-{index}", "text": text}
    if isinstance(item, dict):
        text = item.get("text")
        if not isinstance(text, str) or not text.strip():
            raise OpsError(f"evidence {index} needs a text string")
        evidence_id = item.get("id") or f"evidence-{index}"
        return {"id": str(evidence_id), "text": text.strip()}
    raise OpsError(f"evidence {index} must be a string or an object with text")


def normalize_claims(claims):
    if isinstance(claims, str):
        claims = [claims]
    if not isinstance(claims, list) or not claims:
        raise OpsError("verify needs a non-empty claims list")
    normalized = [_as_claim(item, index) for index, item in enumerate(claims, start=1)]
    ids = [row["id"] for row in normalized]
    if len(ids) != len(set(ids)):
        raise OpsError("claim ids must be unique")
    return normalized


def normalize_evidence(evidence):
    if evidence is None:
        raise OpsError("verify needs evidence")
    if isinstance(evidence, (str, dict)):
        evidence = [evidence]
    if not isinstance(evidence, list) or not evidence:
        raise OpsError("verify needs one or more evidence items")
    return [_as_evidence(item, index) for index, item in enumerate(evidence, start=1)]


def load_jsonish(value, label):
    """Load a JSON file, a JSON string, or a plain text document."""
    if value is None:
        return None
    path = Path(value)
    if path.exists():
        text = path.read_text()
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return text
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        if label == "evidence":
            return value
        raise OpsError(f"{label} is not JSON and is not an existing file") from None


def payload_from_sources(input_payload=None, claims=None, evidence=None, auto_accept=None):
    payload = {}
    if input_payload is not None:
        if isinstance(input_payload, str):
            try:
                input_payload = json.loads(input_payload)
            except json.JSONDecodeError as exc:
                raise OpsError("verify input is not JSON") from exc
        if not isinstance(input_payload, dict):
            raise OpsError("verify input must be a JSON object with claims and evidence")
        payload.update(input_payload)
    if claims is not None:
        payload["claims"] = claims
    if evidence is not None:
        payload["evidence"] = evidence
    if auto_accept is not None:
        payload["auto_accept"] = auto_accept
    if "claims" not in payload or "evidence" not in payload:
        raise OpsError("verify needs claims and evidence")
    return payload


def build_request(claims, evidence, model=DEFAULT_MODEL):
    questions = {}
    for claim in claims:
        questions[claim["id"]] = {
            "type": "choice",
            "instructions": (
                "How does the evidence relate to the claim with id "
                f"{claim['id']!r}? Read only the supplied evidence. "
                "Do not use outside knowledge."
            ),
            "criteria": dict(RELATION_CRITERIA),
        }
    return {
        "model": model,
        "state": {"claims": claims, "evidence": evidence},
        "questions": questions,
    }


def _decode_error_body(body, secret):
    text = redact(body, secret).strip()
    if not text:
        return ""
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        return text[:300]
    detail = parsed.get("detail", parsed)
    return redact(json.dumps(detail) if not isinstance(detail, str) else detail, secret)[:300]


def post_system_one(url, api_key, payload, timeout=60, attempts=3, sleep=None, transport=None):
    """POST one System One request. Never includes the API key in raised errors."""
    sleep = sleep or time.sleep
    body = json.dumps(payload).encode("utf-8")
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    last_error = None
    for attempt in range(attempts):
        try:
            status, response_body = _post_once(url, headers, body, timeout, transport)
        except (TimeoutError, OSError) as exc:
            last_error = redact(exc, api_key)
            if attempt + 1 >= attempts:
                raise OpsError(f"TypeSafe request failed: {last_error}") from None
            sleep(0.4 * (attempt + 1))
            continue
        if status in RETRY_STATUSES:
            last_error = f"HTTP {status}"
            if attempt + 1 >= attempts:
                detail = _decode_error_body(response_body, api_key)
                suffix = f": {detail}" if detail else ""
                raise OpsError(f"TypeSafe API returned {status}{suffix}")
            sleep(0.4 * (attempt + 1))
            continue
        if status >= 400:
            detail = _decode_error_body(response_body, api_key)
            suffix = f": {detail}" if detail else ""
            raise OpsError(f"TypeSafe API returned {status}{suffix}")
        try:
            parsed = json.loads(response_body)
        except json.JSONDecodeError as exc:
            raise OpsError("TypeSafe API returned a body that is not JSON") from exc
        if not isinstance(parsed, dict) or "answers" not in parsed:
            raise OpsError("TypeSafe API response is missing answers")
        return parsed
    raise OpsError(f"TypeSafe request failed: {last_error}")


def _post_once(url, headers, body, timeout, transport):
    if transport is not None:
        status, response_body = transport(url, headers, body)
        if isinstance(response_body, bytes):
            response_body = response_body.decode("utf-8", errors="replace")
        return int(status), response_body
    request = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, response.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        text = raw.decode("utf-8", errors="replace") if isinstance(raw, bytes) else str(raw)
        return exc.code, text
    except urllib.error.URLError as exc:
        reason = exc.reason
        if isinstance(reason, TimeoutError):
            raise reason
        raise OSError(str(reason)) from exc


def _answer_for(answers, claim_id):
    answer = answers.get(claim_id)
    if not isinstance(answer, dict):
        raise OpsError(f"TypeSafe API response is missing an answer for {claim_id}")
    choice = answer.get("choice")
    if choice not in RELATION_TO_VERDICT:
        raise OpsError(f"TypeSafe API returned an unknown relation for {claim_id}")
    probabilities = answer.get("probabilities") or {}
    if not isinstance(probabilities, dict):
        raise OpsError(f"TypeSafe API returned invalid probabilities for {claim_id}")
    confidence = answer.get("confidence")
    if confidence is not None:
        try:
            confidence = float(confidence)
        except (TypeError, ValueError) as exc:
            raise OpsError(f"TypeSafe API returned invalid confidence for {claim_id}") from exc
    cleaned = {}
    for key in RELATION_CRITERIA:
        value = probabilities.get(key)
        cleaned[key] = None if value is None else float(value)
    return choice, cleaned, confidence


def _overall_result(rows):
    verdicts = {row["verdict"] for row in rows}
    if "contradicted" in verdicts:
        return "contradicted"
    if "unsupported" in verdicts:
        return "unsupported"
    return "verified"


def _checked_at(now=None):
    moment = now or datetime.now(timezone.utc)
    if isinstance(moment, str):
        return moment
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def verify_claims(
    claims,
    evidence,
    auto_accept=DEFAULT_AUTO_ACCEPT,
    model=DEFAULT_MODEL,
    timeout=60,
    attempts=3,
    transport=None,
    environ=None,
    now=None,
    sleep=None,
):
    """Check each claim against the evidence and return structured JSON."""
    try:
        threshold = float(auto_accept)
    except (TypeError, ValueError) as exc:
        raise OpsError("auto-accept must be a number between 0 and 1") from exc
    if not 0 <= threshold <= 1:
        raise OpsError("auto-accept must be a number between 0 and 1")

    normalized_claims = normalize_claims(claims)
    normalized_evidence = normalize_evidence(evidence)
    api_key = read_api_key(environ)
    url = resolve_endpoint(environ)
    request_body = build_request(normalized_claims, normalized_evidence, model=model)
    response = post_system_one(
        url, api_key, request_body, timeout=timeout, attempts=attempts,
        sleep=sleep, transport=transport,
    )
    answers = response.get("answers") or {}
    rows = []
    for claim in normalized_claims:
        choice, probabilities, confidence = _answer_for(answers, claim["id"])
        verdict = RELATION_TO_VERDICT[choice]
        auto = confidence is not None and confidence >= threshold
        rows.append({
            "id": claim["id"],
            "claim": claim["text"],
            "verdict": verdict,
            "choice": choice,
            "probabilities": probabilities,
            "confidence": confidence,
            "action": "auto" if auto else "review",
        })

    summary = {
        "total": len(rows),
        "verified": sum(1 for row in rows if row["verdict"] == "verified"),
        "contradicted": sum(1 for row in rows if row["verdict"] == "contradicted"),
        "unsupported": sum(1 for row in rows if row["verdict"] == "unsupported"),
        "auto": sum(1 for row in rows if row["action"] == "auto"),
        "review": sum(1 for row in rows if row["action"] == "review"),
    }
    unconfirmed = [
        row["id"] for row in rows
        if row["verdict"] != "verified" or row["action"] == "review"
    ]
    overall = _overall_result(rows)
    action = "auto" if summary["review"] == 0 else "review"
    note = (
        f"{summary['verified']} verified, {summary['contradicted']} contradicted, "
        f"{summary['unsupported']} unsupported; {summary['auto']} auto, {summary['review']} review. "
        f"{WHAT_JEV_IS}"
    )
    return {
        "model": response.get("model") or model,
        "auto_accept": threshold,
        "claims": rows,
        "summary": summary,
        "jev_check": {
            "checked_at": _checked_at(now),
            "result": overall,
            "inputs_unconfirmed": unconfirmed,
            "note": note,
            "action": action,
            "what_jev_is": WHAT_JEV_IS,
        },
        "usage": response.get("usage"),
    }


def run_verify(
    input_payload=None,
    claims=None,
    evidence=None,
    auto_accept=None,
    model=DEFAULT_MODEL,
    timeout=60,
    attempts=3,
    transport=None,
    environ=None,
    now=None,
    sleep=None,
):
    payload = payload_from_sources(
        input_payload=input_payload, claims=claims, evidence=evidence, auto_accept=None,
    )
    threshold = auto_accept if auto_accept is not None else payload.get("auto_accept", DEFAULT_AUTO_ACCEPT)
    return verify_claims(
        payload["claims"],
        payload["evidence"],
        auto_accept=threshold,
        model=payload.get("model") or model,
        timeout=timeout,
        attempts=attempts,
        transport=transport,
        environ=environ,
        now=now,
        sleep=sleep,
    )
