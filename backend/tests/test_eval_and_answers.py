import pytest

from app.api import validate_answer
from app.evaluation import evidence_metrics


def test_metrics_use_annotated_passages():
    values = evidence_metrics(["unjudged", "p1"], {
        "gold_passage_ids": ["p1", "p2"],
        "gold_topics": [{"supporting_passage_ids": ["p1"]}],
        "assertions": [{"supporting_passage_ids": ["p2"]}],
    }, 2)
    assert values["precision"] == values["recall"] == values["mrr"] == .5
    assert values["topic_recall"] == 1
    assert values["assertion_recall"] == 0


def test_answer_citations_must_match_server_supplied_handles():
    evidence = {"S1": {"id": "p1", "url": "https://www.worksafebc.com/en/example", "anchor": "scope"}}
    valid = {"answer": "Evidence [S1]", "citations": ["S1"], "coverage_status": "sufficient"}
    assert validate_answer(valid, evidence)["citations"][0]["passage_id"] == "p1"
    with pytest.raises(ValueError):
        validate_answer(valid | {"answer": "Evidence [S2]"}, evidence)


@pytest.mark.parametrize("coverage", [["sufficient"], {"status": "sufficient"}])
def test_answer_rejects_non_string_coverage_status(coverage):
    evidence = {"S1": {"id": "p1", "url": "https://www.worksafebc.com/en/example", "anchor": "scope"}}
    payload = {"answer": "Evidence [S1]", "citations": ["S1"], "coverage_status": coverage}

    with pytest.raises(ValueError, match="Invalid coverage status"):
        validate_answer(payload, evidence)


def test_requested_answer_uses_one_transport_and_rejects_unknown_ids(monkeypatch):
    import io
    import json
    import time

    from app import api

    key = "00000000-0000-0000-0000-000000000001"
    record = {"id": "p1", "url": "https://www.worksafebc.com/en/example",
              "anchor": "scope", "text": "Recorded inspection dates."}
    monkeypatch.setitem(api.evidence_cache, key, (time.monotonic(), "Where are dates?", [record]))
    monkeypatch.setenv("OPENAI_API_KEY", "fixture")
    monkeypatch.setenv("WSBC_ANSWER_MODEL", "fixture")
    calls = []

    def fake_response(request, timeout):
        calls.append(request)
        generated = json.dumps({"answer": "[S9]", "citations": ["S9"], "coverage_status": "sufficient"})
        return io.BytesIO(json.dumps({"choices": [{"message": {"content": generated}}]}).encode())

    monkeypatch.setattr(api, "urlopen", fake_response)
    result = api.answers(api.AnswerRequest(search_id=key))
    assert result["coverage_status"] == "unverified"
    assert result["failure_reason"] == "unverified_citations"
    assert len(calls) == 1
    message = json.loads(calls[0].data)["messages"][-1]
    assert json.loads(message["content"])["excerpts"] == {"S1": record["text"]}



@pytest.mark.parametrize(("failure", "expected"), [
    ("quota", "provider_quota"),
    ("timeout", "provider_transport"),
    ("truncated", "answer_truncated"),
    ("bad_json", "invalid_answer_format"),
])
def test_answer_failure_explains_why_without_disclosing_provider_body(monkeypatch, failure, expected):
    import io
    import json
    import time
    from urllib.error import HTTPError

    from app import api

    key = "00000000-0000-0000-0000-000000000001"
    monkeypatch.setitem(api.evidence_cache, key, (time.monotonic(), "Example", [{"text": "Example"}]))
    monkeypatch.setenv("OPENAI_API_KEY", "fixture")
    monkeypatch.setenv("WSBC_ANSWER_MODEL", "fixture")
    calls = []

    def response(request, timeout):
        calls.append(request)
        if failure == "quota":
            body = io.BytesIO(b'{"error":{"code":"insufficient_quota","message":"private provider detail"}}')
            raise HTTPError(request.full_url, 429, "quota", {}, body)
        if failure == "timeout":
            raise TimeoutError
        reason = "length" if failure == "truncated" else "stop"
        return io.BytesIO(json.dumps({"choices": [{
            "finish_reason": reason, "message": {"content": "{broken"},
        }]}).encode())

    monkeypatch.setattr(api, "urlopen", response)
    result = api.answers(api.AnswerRequest(search_id=key))
    assert result["failure_reason"] == expected
    assert result["coverage_status"] == "unverified"
    assert result["generative_calls"] == len(calls) == 1
    assert result["citations"] == []
    assert "private provider detail" not in result["status_message"]
