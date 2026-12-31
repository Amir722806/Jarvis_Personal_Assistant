"""Checks of the engine start, with a pretend engine program."""

import time

import pytest

from app.core import engine


class FakeProcess:
    def __init__(self, code):
        self.returncode, self.stopped = code, False

    def poll(self):
        return self.returncode

    def terminate(self):
        self.stopped = True

    def wait(self):
        pass


@pytest.fixture
def starts(monkeypatch, tmp_path):
    """`codes`: how each start ends (None = it keeps running). `made` holds the started programs."""
    codes, made = [], []

    def start(port, key, log_file, mode):
        made.append(FakeProcess(codes[len(made)]))
        return made[-1]

    monkeypatch.setattr(engine, "start", start)
    monkeypatch.setattr(engine, "is_ready", lambda client: made[-1].returncode is None)
    monkeypatch.setattr(engine, "PROJECT", tmp_path)
    monkeypatch.setattr(engine, "ENGINE_FILE", tmp_path)
    monkeypatch.setattr(engine, "MODEL_FILE", tmp_path)
    monkeypatch.setattr(engine.time, "sleep", lambda seconds: None)
    return codes, made


def test_engine_gets_a_second_chance(starts):
    codes, made = starts
    codes += [1, None]
    with engine.running():
        assert len(made) == 2 and not made[1].stopped
    assert made[1].stopped


def test_engine_that_never_starts_is_reported(starts):
    codes, made = starts
    codes += [1, 1]
    with pytest.raises(SystemExit, match="does not start"):
        with engine.running():
            pass
    assert len(made) == 2


def test_engine_that_stops_later_is_started_again(starts, monkeypatch):
    codes, made = starts
    codes += [None, None, None]
    monkeypatch.setattr(engine, "CHECK_SECONDS", 0.01)
    with engine.running():
        for number in (1, 2):
            made[-1].returncode = 1
            end = time.monotonic() + 5
            while len(made) == number and time.monotonic() < end:
                pass
            assert len(made) == number + 1
        assert not made[2].stopped
    assert made[2].stopped and len(made) == 3  # Closing JARVIS stops the new engine and starts no other.


def test_engine_start_that_fails_is_tried_again(starts, monkeypatch):
    codes, made = starts
    codes += [None, None]
    monkeypatch.setattr(engine, "CHECK_SECONDS", 0.01)
    good_start, failed = engine.start, []

    def start(*details):
        if made and not failed:
            failed.append(True)
            raise OSError("busy")
        return good_start(*details)

    monkeypatch.setattr(engine, "start", start)
    with engine.running():
        made[0].returncode = 1
        end = time.monotonic() + 5
        while len(made) == 1 and time.monotonic() < end:
            pass
        assert failed and len(made) == 2
    assert made[1].stopped
