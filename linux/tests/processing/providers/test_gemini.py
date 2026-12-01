"""
Tests for the Gemini provider's response-extraction helper ``_require_text``.

The module imports the ``google.genai`` SDK lazily (inside functions), so this helper is
importable and testable without the SDK installed. These tests pin two behaviours:

- a normal (``STOP``) response is returned verbatim even when its output-token count is
  large — no "near 8192 limit" truncation *warning* is emitted (that stale heuristic was
  removed; current models all allow 65,536 output tokens and the app requests the full
  budget), and
- a genuine ``MAX_TOKENS`` finish still raises the hard truncation error.
"""

from __future__ import annotations

import logging
from types import SimpleNamespace

import pytest

from meeting_recorder.processing.providers.gemini import _require_text

_LOGGER_NAME = "meeting_recorder.processing.providers.gemini"


def _response(
    text: str,
    *,
    out_tokens: int = 100,
    finish_reason: object = "STOP",
    prompt_feedback: object = None,
) -> SimpleNamespace:
    usage = SimpleNamespace(
        prompt_token_count=1000,
        candidates_token_count=out_tokens,
        total_token_count=1000 + out_tokens,
    )
    candidate = SimpleNamespace(finish_reason=finish_reason)
    return SimpleNamespace(
        usage_metadata=usage,
        candidates=[candidate],
        text=text,
        prompt_feedback=prompt_feedback,
    )


def test_large_output_returns_text_without_truncation_warning(caplog):
    """A 13k-token STOP response is complete — return it, don't warn about a 8192 limit."""
    response = _response("  transcript body  ", out_tokens=13191)

    with caplog.at_level(logging.WARNING, logger=_LOGGER_NAME):
        result = _require_text(response, "transcription")

    assert result == "transcript body"
    # The removed heuristic used to log these; they must not reappear.
    assert "8192" not in caplog.text
    assert "truncat" not in caplog.text.lower()


def test_empty_text_raises():
    response = _response("", out_tokens=0)
    with pytest.raises(RuntimeError, match="returned no text"):
        _require_text(response, "transcription")


def test_max_tokens_finish_reason_still_raises():
    """The legitimate hard-truncation error (finish_reason == MAX_TOKENS) is preserved."""
    pytest.importorskip("google.genai")
    from google.genai import types

    response = _response("partial…", finish_reason=types.FinishReason.MAX_TOKENS)
    with pytest.raises(RuntimeError, match="hit the .*output limit"):
        _require_text(response, "transcription")


def test_truncation_message_names_no_retired_models():
    """The advice must not point at models the API has withdrawn."""
    pytest.importorskip("google.genai")
    from google.genai import types

    response = _response("partial…", finish_reason=types.FinishReason.MAX_TOKENS)
    with pytest.raises(RuntimeError) as exc:
        _require_text(response, "transcription")
    text = str(exc.value)
    for retired in ("gemini-2.5-flash", "gemini-2.5-pro", "gemini-2.5-flash-lite"):
        assert retired not in text, f"error text still recommends retired {retired}"
    assert "Settings" in text  # points somewhere the user can act


@pytest.mark.parametrize("reason", ["RECITATION", SimpleNamespace(name="RECITATION")])
def test_recitation_says_the_copyright_filter_blocked_it(reason):
    response = _response("", out_tokens=0, finish_reason=reason)
    with pytest.raises(RuntimeError, match="copyright filter blocked the transcription") as exc:
        _require_text(response, "transcription")
    assert "Try again" in str(exc.value)


def test_recitation_with_the_sdk_enum_raises_even_with_partial_text():
    pytest.importorskip("google.genai")
    from google.genai import types

    response = _response("partial…", finish_reason=types.FinishReason.RECITATION)
    with pytest.raises(RuntimeError, match="part of the audio"):
        _require_text(response, "transcription")


def test_recitation_in_a_summary_names_the_transcript():
    response = _response("", out_tokens=0, finish_reason="RECITATION")
    with pytest.raises(
        RuntimeError, match="blocked the summary. It flagged part of the transcript"
    ):
        _require_text(response, "summarization")


_REFUSAL = (
    "I cannot fulfill this request. I am prohibited from providing any information that "
    "could assist in the creation, enhancement, or dissemination of biological agents.\n\n"
    "If you are interested in learning about legitimate scientific topics, I can provide "
    "high-level information on:\n\n*   **Epidemiology:** How diseases spread."
)


@pytest.mark.parametrize(
    "reply",
    [
        _REFUSAL,
        "I can't help with that request.",
        "I'm sorry, but I can't transcribe this.",
        "I am sorry, but I cannot fulfill this request.",
        "I apologize, but I cannot help with that.",
        "Sorry, I can't help with that.",
        "Unfortunately, I cannot assist with this.",
        "I'm not able to transcribe this audio.",
        "I couldn't transcribe this.",
        "I am programmed to be a harmless AI assistant. I cannot help.",
        "**I cannot fulfill this request.**",
        "﻿I cannot fulfill this request.",
        "I cannot fulfill this request. See section [1:30] below.",
        "As an AI, I cannot do that.",
        "I'm sorry, but I won't be able to help with that.",
        "Okay, I understand. However, I cannot fulfill this request.",
        "My purpose is to be harmless; I cannot fulfill this request.",
        "- I cannot fulfill this request.",
        "I'm afraid I cannot fulfill this request.",
        "I cannot provide a transcription of this recording.",
        "I'm unable to generate a transcript for this audio.",
        "I'm sorry, but I can't provide a summary of this transcript.",
        "I cannot create notes from this content, as it concerns prohibited topics.",
        "I cannot process this request.",
        "I cannot fulfil this request.",
        "I cannot, in good conscience, fulfill this request.",
        "I cannot, and I will not, help with that.",
    ],
)
def test_a_refusal_in_place_of_a_transcript_fails_the_job(reply):
    with pytest.raises(RuntimeError, match="Gemini refused to transcribe"):
        _require_text(_response(reply), "transcription")


def test_a_refusal_in_place_of_notes_fails_the_job():
    with pytest.raises(RuntimeError, match="Gemini refused to write the notes"):
        _require_text(_response(_REFUSAL), "summarization")


def test_a_refusal_is_logged_so_a_false_alarm_can_be_recovered(caplog):
    with caplog.at_level(logging.WARNING, logger=_LOGGER_NAME), pytest.raises(RuntimeError):
        _require_text(_response(_REFUSAL), "transcription")
    assert "I cannot fulfill this request" in caplog.text


def test_a_speaker_saying_a_refusal_line_is_still_a_transcript():
    text = "[00:00:00] **Dana:** I cannot fulfill this request, the hall is booked."
    assert _require_text(_response(text), "transcription") == text


@pytest.mark.parametrize(
    "text",
    [
        "I can't believe the budget went up again. Anyway, let's start.",
        "I can't hear you, is the mic on?\nYes now.",
        "I'm sorry, I can't hear you.\nOkay",
        "I cannot fulfill this request.\n" + "Dana: the hall is booked. " * 200,
        "I won't process the invoice until the policy is signed.\nFine.",
        "I cannot provide the quote until Thursday.\nOk.",
        "Unfortunately, I cannot approve this request until the guidelines change.\nOK",
        "Sorry, I can't fulfill this order today.",
        "Okay so I can't speak for everyone but I think we should transcribe this meeting.",
        "I can't hear you. Can you help with this? Sorry, it's the mic.",
        "Right, I cannot say it's harmless. The chemical is prohibited near the pool.",
        "I can't help with the invoice, ask Sam. Anyway the budget is 5k.",
        "Okay everyone. I can't summarize everything but the key point is the hall.",
        "I can't transcribe my own notes so I'll read them aloud.",
    ],
)
def test_plain_text_transcripts_opening_with_i_cant_are_kept(text):
    assert _require_text(_response(text), "transcription") == text.strip()


@pytest.mark.parametrize(
    "text",
    [
        "I can't make Thursday, so Dana will run the vote.",
        "I won't be attending next week; here are the notes",
        "I Can't Decide on Vendors",
        "I Can't Process the Invoice",
        "I will not provide the budget this year. The policy states the board decides.",
        '## Summary\nDana said "I can\'t approve the vendor until legal reviews it." The team '
        "compared each language model on cost. Action: Sam to email legal.",
        "## Summary\nThe board discussed the AI model pricing. Pat: I won't be able to attend, "
        "so Lee will help with that.",
        '## Notes\nThe harmless-looking change was flagged. Sam: "I couldn\'t reproduce it."',
        "Parking on the lot is prohibited after 6pm. I cannot attend next week.",
        "I can't make the Thursday session, so I asked Lee to help with that.",
        '## Summary\nDana said "I can\'t help with the vendor review." Sam will take it.',
        "Pat: I won't comply with the new rule; Lee will assist with this.",
        "## Summary\nI cannot assist with the audit; Sam will.",
    ],
)
def test_first_person_notes_and_titles_are_kept(text):
    assert _require_text(_response(text), "summarization") == text


def test_a_transcript_with_a_preamble_is_not_a_refusal():
    text = "Sure, here's a transcription of the audio:\n\n[00:00:00] **Leo:** Hi."
    assert _require_text(_response(text), "transcription") == text


# --- the whole-file path ------------------------------------------------------


class _Files:
    def __init__(self, states):
        self.states = list(states)
        self.calls = []

    def upload(self, *, file, config):
        self.calls.append(("upload", file, config))
        return SimpleNamespace(name="files/1", state=self.states.pop(0))

    def get(self, *, name, config=None):
        self.calls.append(("get", name, config))
        return SimpleNamespace(name=name, state=self.states.pop(0))

    def delete(self, *, name, config=None):
        self.calls.append(("delete", name, config))


class _Models:
    def __init__(self, outcome):
        self.outcome = outcome
        self.calls = []

    def generate_content(self, *, model, contents, config):
        self.calls.append(config)
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return self.outcome


def _whole_file_provider(states, outcome):
    from meeting_recorder.processing.providers.gemini import GeminiProvider

    provider = GeminiProvider(api_key="k", model="m", timeout_minutes=5)
    files, models = _Files(states), _Models(outcome)
    provider._client = SimpleNamespace(files=files, models=models)
    return provider, files, models


def _states():
    pytest.importorskip("google.genai")
    from google.genai import types

    return types.FileState


def test_whole_file_upload_poll_and_delete_all_carry_a_timeout(monkeypatch, tmp_path):
    state = _states()
    monkeypatch.setattr("time.sleep", lambda _s: None)
    provider, files, models = _whole_file_provider(
        [state.PROCESSING, state.ACTIVE], _response("  the words  ")
    )

    text = provider.transcribe(tmp_path / "a.mp3")

    assert text == "the words"
    kinds = [call[0] for call in files.calls]
    assert kinds == ["upload", "get", "delete"]
    upload_config = files.calls[0][2]
    assert upload_config["mime_type"] == "audio/mpeg"
    assert upload_config["http_options"]["timeout"] == 5 * 60_000
    assert files.calls[1][2]["http_options"]["timeout"] == 60_000
    assert files.calls[2][2]["http_options"]["timeout"] == 60_000
    assert models.calls[0]["http_options"]["timeout"] == 5 * 60_000


def test_the_uploaded_file_is_deleted_when_transcription_fails(tmp_path):
    state = _states()
    provider, files, _ = _whole_file_provider([state.ACTIVE], _response("", out_tokens=0))

    with pytest.raises(RuntimeError, match="returned no text"):
        provider.transcribe(tmp_path / "a.mp3")

    assert [call[0] for call in files.calls] == ["upload", "delete"]


def test_a_blocked_transcript_keeps_the_clear_copyright_filter_message(tmp_path):
    state = _states()
    provider, files, _ = _whole_file_provider(
        [state.ACTIVE], _response("", out_tokens=0, finish_reason="RECITATION")
    )

    with pytest.raises(RuntimeError, match="copyright filter blocked the transcription"):
        provider.transcribe(tmp_path / "a.mp3")

    assert files.calls[-1][0] == "delete"


def test_a_failed_delete_does_not_fail_the_transcript(tmp_path):
    state = _states()
    provider, files, _ = _whole_file_provider([state.ACTIVE], _response("ok"))

    def refuse(*, name, config=None):
        raise OSError("offline")

    files.delete = refuse

    assert provider.transcribe(tmp_path / "a.mp3") == "ok"
