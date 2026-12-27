"""Offline checks for nfl verify. No live TypeSafe calls."""

import json
from io import StringIO

import pytest

from nfl_advisor.cli import main
from nfl_advisor.errors import OpsError
from nfl_advisor.verify import (
    refuse_protected_out,
    resolve_endpoint,
    run_verify,
    verify_claims,
)

SECRET = "ts_live_secret_do_not_leak"


def _choice(choice, confidence, probabilities=None):
    probs = probabilities or {
        "supports": 0.0,
        "contradicts": 0.0,
        "says_nothing": 0.0,
    }
    probs = dict(probs)
    probs[choice] = max(probs.get(choice, 0.0), confidence if confidence is not None else 0.0)
    return {
        "type": "choice",
        "choice": choice,
        "confidence": confidence,
        "probabilities": probs,
    }


def _response(answers):
    return {
        "model": "jev-1.14.0",
        "answers": answers,
        "usage": {"input_tokens": 10, "output_tokens": 4},
    }


class FakeTransport:
    def __init__(self, status=200, body=None, error=None):
        self.status = status
        self.body = body
        self.error = error
        self.calls = []

    def __call__(self, url, headers, payload):
        self.calls.append({"url": url, "headers": headers, "payload": json.loads(payload)})
        if self.error:
            raise self.error
        body = self.body
        if callable(body):
            body = body(self.calls[-1]["payload"])
        if not isinstance(body, str):
            body = json.dumps(body)
        return self.status, body


def test_verified_contradicted_unsupported_and_auto_review_threshold():
    claims = [
        {"id": "line", "text": "MIN is -6.5"},
        {"id": "injury", "text": "Penix will start"},
        {"id": "weather", "text": "Kickoff wind is 20 mph"},
        {"id": "soft", "text": "The total is 39.5"},
    ]
    evidence = [
        {"id": "lines", "text": "VegasInsider median MIN -6.5"},
        {"id": "injuries", "text": "Penix ruled out. Dalton will start."},
        {"id": "wx", "text": "NWS hourly forecast: 28F, wind 4 mph."},
    ]

    def answers_for(payload):
        assert payload["questions"]["line"]["type"] == "choice"
        assert set(payload["questions"]["line"]["criteria"]) == {
            "supports", "contradicts", "says_nothing",
        }
        return _response({
            "line": _choice("supports", 0.98, {"supports": 0.98, "contradicts": 0.01, "says_nothing": 0.01}),
            "injury": _choice("contradicts", 0.97, {"supports": 0.01, "contradicts": 0.97, "says_nothing": 0.02}),
            "weather": _choice("says_nothing", 0.91, {"supports": 0.04, "contradicts": 0.05, "says_nothing": 0.91}),
            "soft": _choice("supports", 0.79, {"supports": 0.55, "contradicts": 0.10, "says_nothing": 0.35}),
        })

    transport = FakeTransport(body=answers_for)
    result = verify_claims(
        claims, evidence, auto_accept=0.8, transport=transport,
        environ={"TYPESAFE_API_KEY": SECRET}, now="2026-12-27T06:45:00Z",
        sleep=lambda _seconds: None,
    )
    by_id = {row["id"]: row for row in result["claims"]}
    assert by_id["line"]["verdict"] == "verified"
    assert by_id["line"]["action"] == "auto"
    assert by_id["injury"]["verdict"] == "contradicted"
    assert by_id["weather"]["verdict"] == "unsupported"
    assert by_id["soft"]["verdict"] == "verified"
    assert by_id["soft"]["action"] == "review"
    assert by_id["line"]["probabilities"]["supports"] == 0.98
    assert result["summary"] == {
        "total": 4, "verified": 2, "contradicted": 1, "unsupported": 1, "auto": 3, "review": 1,
    }
    check = result["jev_check"]
    assert check["checked_at"] == "2026-12-27T06:45:00Z"
    assert check["result"] == "contradicted"
    assert check["action"] == "review"
    assert "soft" in check["inputs_unconfirmed"]
    assert "injury" in check["inputs_unconfirmed"]
    assert "never pick confidence" in check["what_jev_is"]
    assert SECRET not in json.dumps(result)
    assert transport.calls[0]["headers"]["Authorization"] == f"Bearer {SECRET}"
    assert transport.calls[0]["url"] == "https://api.typesafe.ai/v1/systemone"


def test_auto_accept_threshold_is_inclusive():
    transport = FakeTransport(body=_response({
        "claim-1": _choice("supports", 0.8, {"supports": 0.8, "contradicts": 0.1, "says_nothing": 0.1}),
    }))
    result = verify_claims(
        ["MIN is -6.5"], "MIN -6.5", auto_accept=0.8, transport=transport,
        environ={"TYPESAFE_API_KEY": SECRET}, sleep=lambda _seconds: None,
    )
    assert result["claims"][0]["action"] == "auto"
    transport = FakeTransport(body=_response({
        "claim-1": _choice("supports", 0.799, {"supports": 0.7, "contradicts": 0.1, "says_nothing": 0.2}),
    }))
    result = verify_claims(
        ["MIN is -6.5"], "MIN -6.5", auto_accept=0.8, transport=transport,
        environ={"TYPESAFE_API_KEY": SECRET}, sleep=lambda _seconds: None,
    )
    assert result["claims"][0]["action"] == "review"


def test_missing_api_key_exits_without_calling_transport():
    transport = FakeTransport(body=_response({}))
    with pytest.raises(OpsError) as caught:
        verify_claims(["MIN is -6.5"], "MIN -6.5", transport=transport, environ={})
    assert "TYPESAFE_API_KEY is unset" in str(caught.value)
    assert transport.calls == []


def test_api_error_does_not_include_the_key():
    transport = FakeTransport(
        status=401,
        body={"detail": f"invalid key {SECRET}"},
    )
    with pytest.raises(OpsError) as caught:
        verify_claims(
            ["MIN is -6.5"], "MIN -6.5", transport=transport,
            environ={"TYPESAFE_API_KEY": SECRET}, attempts=1, sleep=lambda _seconds: None,
        )
    message = str(caught.value)
    assert "401" in message
    assert SECRET not in message
    assert "[redacted]" in message


def test_api_connection_error_does_not_include_the_key():
    transport = FakeTransport(error=OSError(f"tunnel failed for {SECRET}"))
    with pytest.raises(OpsError) as caught:
        verify_claims(
            ["MIN is -6.5"], "MIN -6.5", transport=transport,
            environ={"TYPESAFE_API_KEY": SECRET}, attempts=1, sleep=lambda _seconds: None,
        )
    assert SECRET not in str(caught.value)


def test_endpoint_override_accepts_base_or_full_path():
    assert resolve_endpoint({"TYPESAFE_ENDPOINT": "https://api.us.typesafe.ai"}) == (
        "https://api.us.typesafe.ai/v1/systemone"
    )
    assert resolve_endpoint({"TYPESAFE_ENDPOINT": "https://example.test/v1/systemone"}) == (
        "https://example.test/v1/systemone"
    )
    assert resolve_endpoint({"TYPESAFE_BASE_URL": "https://api.us.typesafe.ai/"}) == (
        "https://api.us.typesafe.ai/v1/systemone"
    )


def test_cli_happy_path_and_protected_out(tmp_path, monkeypatch, capsys):
    payload = {
        "claims": ["MIN is -6.5", "Penix will start"],
        "evidence": "VegasInsider MIN -6.5. Penix ruled out.",
    }
    source = tmp_path / "claims.json"
    source.write_text(json.dumps(payload))
    transport = FakeTransport(body=_response({
        "claim-1": _choice("supports", 0.99, {"supports": 0.99, "contradicts": 0.0, "says_nothing": 0.01}),
        "claim-2": _choice("contradicts", 0.96, {"supports": 0.02, "contradicts": 0.96, "says_nothing": 0.02}),
    }))
    monkeypatch.setenv("TYPESAFE_API_KEY", SECRET)
    monkeypatch.setattr("nfl_advisor.verify._post_once", lambda url, headers, body, timeout, transport_ignored: transport(url, headers, body))
    out = tmp_path / "verify.json"
    assert main(["verify", "--input", str(source), "--out", str(out)]) == 0
    written = json.loads(out.read_text())
    assert written["summary"]["verified"] == 1
    assert written["summary"]["contradicted"] == 1
    assert written["jev_check"]["result"] == "contradicted"
    captured = capsys.readouterr()
    assert SECRET not in captured.out
    assert SECRET not in captured.err
    assert SECRET not in out.read_text()

    assert main(["verify", "--input", str(source), "--out", str(tmp_path / "ratings.json")]) == 1
    err = capsys.readouterr().err
    assert "refusing to write ratings.json" in err
    assert not (tmp_path / "ratings.json").exists()
    assert main(["verify", "--input", str(source), "--out", str(tmp_path / "picks.json")]) == 1
    assert "refusing to write picks.json" in capsys.readouterr().err
    assert main(["verify", "--input", str(source), "--out", str(tmp_path / "page_after.tsx")]) == 1
    assert "refusing to write page_after.tsx" in capsys.readouterr().err


def test_cli_missing_key_and_stdin(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("TYPESAFE_API_KEY", raising=False)
    monkeypatch.setattr("sys.stdin", StringIO(json.dumps({
        "claims": ["MIN is -6.5"],
        "evidence": "MIN -6.5",
    })))
    monkeypatch.setattr("sys.stdin.isatty", lambda: False)
    assert main(["verify"]) == 1
    err = capsys.readouterr().err
    assert "TYPESAFE_API_KEY is unset" in err
    assert SECRET not in err


def test_cli_claims_and_evidence_flags(monkeypatch, capsys):
    transport = FakeTransport(body=_response({
        "claim-1": _choice("says_nothing", 0.88, {"supports": 0.06, "contradicts": 0.06, "says_nothing": 0.88}),
    }))
    monkeypatch.setenv("TYPESAFE_API_KEY", SECRET)
    monkeypatch.setattr(
        "nfl_advisor.verify._post_once",
        lambda url, headers, body, timeout, transport_ignored: transport(url, headers, body),
    )
    assert main([
        "verify",
        "--claims", json.dumps(["Kickoff wind is 20 mph"]),
        "--evidence", "NWS: wind 4 mph.",
        "--auto-accept", "0.8",
    ]) == 0
    printed = json.loads(capsys.readouterr().out)
    assert printed["claims"][0]["verdict"] == "unsupported"
    assert printed["jev_check"]["result"] == "unsupported"
    assert SECRET not in json.dumps(printed)


def test_refuse_protected_out_names(tmp_path):
    with pytest.raises(OpsError):
        refuse_protected_out(tmp_path / "ratings.json")
    with pytest.raises(OpsError):
        refuse_protected_out(tmp_path / "picks.json")
    with pytest.raises(OpsError):
        refuse_protected_out(tmp_path / "page_after.tsx")
    refuse_protected_out(tmp_path / "verify.json")


def test_run_verify_reads_auto_accept_from_input():
    transport = FakeTransport(body=_response({
        "claim-1": _choice("supports", 0.85, {"supports": 0.85, "contradicts": 0.05, "says_nothing": 0.10}),
    }))
    result = run_verify(
        input_payload={"claims": ["MIN is -6.5"], "evidence": "MIN -6.5", "auto_accept": 0.9},
        transport=transport,
        environ={"TYPESAFE_API_KEY": SECRET},
        sleep=lambda _seconds: None,
    )
    assert result["auto_accept"] == 0.9
    assert result["claims"][0]["action"] == "review"
