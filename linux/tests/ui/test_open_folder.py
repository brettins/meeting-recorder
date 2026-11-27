"""Record-tab folder button launches a FileLauncher on the job's folder."""

from types import SimpleNamespace

import pytest

pytest.importorskip("gi")

from meeting_recorder.ui import main_window as mw  # noqa: E402


def test_open_job_folder_launches_the_folder(monkeypatch, tmp_path):
    launched = []
    monkeypatch.setattr(
        mw.Gtk.FileLauncher,
        "launch",
        lambda self, *a: launched.append(self.get_file().get_path()),
    )
    window = SimpleNamespace(_engine=SimpleNamespace(job_folder=lambda _id: str(tmp_path)))
    mw.MainWindow._open_job_folder(window, 7)
    assert launched == [str(tmp_path)]


def test_no_folder_launches_nothing(monkeypatch):
    launched = []
    monkeypatch.setattr(mw.Gtk.FileLauncher, "launch", lambda self, *a: launched.append(1))
    window = SimpleNamespace(_engine=SimpleNamespace(job_folder=lambda _id: None))
    mw.MainWindow._open_job_folder(window, 7)
    assert launched == []
