"""Tests for Pipeline cancellation and input validation (no network)."""

from pathlib import Path

import pytest

from meeting_recorder.core.task_runner import CancelToken
from meeting_recorder.processing.pipeline import Pipeline, PipelineCancelled


def _pipeline(audio: Path | None) -> Pipeline:
    return Pipeline(
        config={"transcription_service": "gemini", "summarization_service": "gemini"},
        audio_path=audio,
        transcript_path=None,
        notes_path=None,
    )


class TestPipelineGuards:
    def test_missing_audio_path_fails_fast(self):
        with pytest.raises(ValueError, match="audio path"):
            _pipeline(None).run()

    def test_cancelled_token_stops_before_any_provider_work(self, tmp_path):
        token = CancelToken()
        token.cancel()
        # Raises PipelineCancelled before any provider is created, so no
        # network/API key is needed for this test.
        with pytest.raises(PipelineCancelled):
            _pipeline(tmp_path / "recording.mp3").run(cancel_token=token)

    def test_uncancelled_token_proceeds_to_provider_creation(self, tmp_path):
        # With gemini selected and no API key, provider creation/transcription
        # is the next step after the cancel check — reaching an error that is
        # NOT PipelineCancelled proves the token check passed.
        token = CancelToken()
        with pytest.raises(Exception) as excinfo:
            _pipeline(tmp_path / "recording.mp3").run(cancel_token=token)
        assert not isinstance(excinfo.value, PipelineCancelled)


class TestPartialResults:
    def test_a_failed_summary_leaves_the_transcript_on_disk(self, tmp_path, monkeypatch):
        from meeting_recorder.processing import summarization, transcription, upload_audio

        class Transcriber:
            def transcribe(self, audio_path, on_status=None):
                return "[00:00:00] **Dana:** The hall is booked."

        class RefusingSummarizer:
            def summarize(self, transcript, on_status=None):
                raise RuntimeError("Gemini refused to write the notes.")

        monkeypatch.setattr(
            upload_audio,
            "prepare_for_upload",
            lambda path, config, on_status=None: upload_audio.PreparedAudio(path=path),
        )
        monkeypatch.setattr(transcription, "create_transcription_provider", lambda c: Transcriber())
        monkeypatch.setattr(
            summarization, "create_summarization_provider", lambda c: RefusingSummarizer()
        )
        pipeline = Pipeline(
            config={"transcription_service": "gemini", "summarization_service": "gemini"},
            audio_path=tmp_path / "recording.mp3",
            transcript_path=tmp_path / "transcript.md",
            notes_path=tmp_path / "notes.md",
        )
        with pytest.raises(RuntimeError, match="refused"):
            pipeline.run()
        assert (
            tmp_path / "transcript.md"
        ).read_text() == "[00:00:00] **Dana:** The hall is booked."
        assert not (tmp_path / "notes.md").exists()
