from types import SimpleNamespace

import pytest
from google.genai import errors, types

from kyrtext_oov import sample as s
from kyrtext_oov.config import SamplingConfig


def test_normalize_strips_quotes_and_case():
    assert s.normalize(" «Жетки чекити». ") == "жетки чекити"


def _response(text: str) -> types.GenerateContentResponse:
    return types.GenerateContentResponse(
        candidates=[
            types.Candidate(
                content=types.Content(role="model", parts=[types.Part(text=text)]),
                finish_reason=types.FinishReason.STOP,
            )
        ],
        model_version="gemma-4-26b-a4b-it",
        response_id="r1",
        usage_metadata=types.GenerateContentResponseUsageMetadata(
            prompt_token_count=10, candidates_token_count=3, total_token_count=13
        ),
    )


def _top_k_error() -> errors.ClientError:
    body = {"error": {"code": 400, "message": "Invalid topK value", "status": "INVALID_ARGUMENT"}}
    return errors.ClientError(400, body)


class FakeModels:
    def __init__(self, reject_top_k: bool):
        self.reject_top_k = reject_top_k
        self.top_ks = []

    def generate_content(self, model, contents, config):
        self.top_ks.append(config.top_k)
        assert config.thinking_config.thinking_level == types.ThinkingLevel.MINIMAL
        assert config.tools is None
        if self.reject_top_k and config.top_k is not None:
            raise _top_k_error()
        return _response("жетки чекити")


def _record() -> dict:
    return {"calls": [], "sampling_note": None}


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    monkeypatch.setattr(s.time, "sleep", lambda _: None)


def test_sample_records_server_metadata():
    models = FakeModels(reject_top_k=False)
    rec = _record()
    s.sample(SimpleNamespace(models=models), "p", SamplingConfig(), 3, rec)
    assert models.top_ks == [262144] * 3
    assert rec["sampling"]["top_k"] == 262144
    assert rec["sampling_note"] is None
    call = rec["calls"][0]
    assert call["text"] == "жетки чекити"
    assert call["finish_reason"] == "STOP"
    assert call["model_version"] == "gemma-4-26b-a4b-it"
    assert call["usage"]["total_token_count"] == 13


def test_sample_falls_back_to_server_default_top_k():
    models = FakeModels(reject_top_k=True)
    rec = _record()
    s.sample(SimpleNamespace(models=models), "p", SamplingConfig(), 2, rec)
    assert models.top_ks == [262144, None, None]
    assert rec["sampling"]["top_k"] is None
    assert "server default" in rec["sampling_note"]
    assert len(rec["calls"]) == 2


def test_other_client_errors_are_raised():
    class Failing:
        def generate_content(self, **_):
            raise errors.ClientError(403, {"error": {"code": 403, "message": "denied"}})

    with pytest.raises(errors.ClientError):
        s.sample(SimpleNamespace(models=Failing()), "p", SamplingConfig(), 1, _record())


def test_thought_tokens_handles_missing_usage():
    assert s.thought_tokens({"usage": None}) == 0
    assert s.thought_tokens({"usage": {"total_token_count": 5}}) == 0
    assert s.thought_tokens({"usage": {"thoughts_token_count": 7}}) == 7
