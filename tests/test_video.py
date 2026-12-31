"""Checks of the Pictures and Video agents, with a pretend voice and a pretend camera."""

import io
import wave

import av
import pytest
from PIL import Image

from app.core import studio as studio_module
from app.core import voiceover
from app.core.ai import AgentError
from app.core.movie import CAPTION_WORDS, captions, clock, read_sound, subtitles, translated_captions, word_times
from app.core.slides import own_picture, read_screen, slide_for, write_screen
from tests.test_studio import engine, finish, studio, web, written  # noqa: F401 (fixtures)


def sound_bytes(seconds=0.4):
    """A short, silent WAV file."""
    data = io.BytesIO()
    with wave.open(data, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(16000)
        wav.writeframes(bytes(2 * int(16000 * seconds)))
    return data.getvalue()


class FakeCamera:
    """Gives a plain picture of the right size and remembers what it was asked to draw."""

    asked = []

    def __enter__(self):
        FakeCamera.asked = []
        return self

    def __exit__(self, *error):
        pass

    def take(self, slide, width=1920, height=1080):
        FakeCamera.asked.append(slide)
        data = io.BytesIO()
        Image.new("RGB", (width, height), "navy").save(data, "JPEG")
        return data.getvalue()


@pytest.fixture
def voice(monkeypatch):
    """Microsoft's voice, without internet. `said` holds every text that was spoken."""
    said = []

    def speak(text, name):
        said.append(text)
        return sound_bytes(), [[0.0, 0.4, text]]

    monkeypatch.setattr(voiceover, "speak_online", speak)
    monkeypatch.setattr(voiceover, "WAIT", 0)
    monkeypatch.setattr(studio_module, "Camera", FakeCamera)
    return said


def offline(text, name):
    raise voiceover.NoInternetVoice("test")


def pretend_piper(text, language, file):
    file.write_bytes(sound_bytes())
    return [[0.0, 0.4, text]]


def test_screen_text_goes_both_ways():
    text = "- One\n- Two\nCODE:\nfor (;;) {\n  x();\n}"
    assert read_screen(text) == (["One", "Two"], "for (;;) {\n  x();\n}")
    assert write_screen(*read_screen(text)) == text
    assert read_screen("Just a line") == (["Just a line"], "")


def test_captions_follow_the_voice():
    words = ["word"] * 19 + ["word.", "End."]
    times = word_times([[0.0, 6.0, " ".join(["शब्द"] * 20)], [6.5, 1.0, "अंत"]], 21, 8.0)
    assert len(times) == 22 and times == sorted(times) and times[20] == 6.5
    lines = captions(words, times)
    assert all(len(line.split()) <= CAPTION_WORDS for _, _, line in lines)
    assert " ".join(line for _, _, line in lines).split() == words
    assert all(end == start for (_, end, _), (start, _, _) in zip(lines, lines[1:])) and lines[-1][1] == 8.0
    english = translated_captions(["One. Two.", "The end."], words, times)
    assert english == [(0.0, 6.5, "One. Two."), (6.5, 8.0, "The end.")]
    assert word_times([[0.0, 1.0, "one"]], 2, 4.0) == [0.0, 2.0, 4.0]  # Counted differently: spread evenly.
    assert clock(3723.5) == "01:02:03,500"
    assert subtitles([(0, 1, "Hi")]) == "1\n00:00:00,000 --> 00:00:01,000\nHi\n"


def test_voice_is_tried_again(voice, monkeypatch, tmp_path):
    speak, failed = voiceover.speak_online, []

    def shaky(text, name):
        if text not in failed:
            failed.append(text)
            raise voiceover.NoInternetVoice("once")
        return speak(text, name)

    monkeypatch.setattr(voiceover, "speak_online", shaky)
    name, sounds = voiceover.record(["one", "", "two"], "English", tmp_path)
    assert name == "en-US-AndrewNeural" and [bool(s["file"]) for s in sounds] == [True, False, True]


def test_only_changed_scenes_are_spoken_again(voice, tmp_path):
    voiceover.record(["one", "two"], "Urdu", tmp_path)
    voiceover.record(["one", "new"], "Urdu", tmp_path)
    assert sorted(voice) == ["new", "one", "two"]
    assert len(list(tmp_path.glob("*.mp3"))) == 2  # The old sound is gone.


def test_piper_speaks_without_internet(voice, monkeypatch, tmp_path):
    monkeypatch.setattr(voiceover, "speak_online", offline)
    monkeypatch.setattr(voiceover, "speak_offline", pretend_piper)
    name, sounds = voiceover.record(["one", "two"], "Urdu", tmp_path)
    assert name == "piper" and all(s["file"].suffix == ".wav" and s["file"].exists() for s in sounds)


def test_piper_gets_urdu_letters(voice, monkeypatch, tmp_path):
    monkeypatch.setattr(voiceover, "speak_online", offline)
    said = []
    monkeypatch.setattr(voiceover, "speak_offline", lambda text, language, file: said.append(text) or pretend_piper(text, language, file))
    voiceover.record(["आज"], "Urdu", tmp_path, offline_texts=["آج"])
    assert said == ["آج"]


def test_two_voices_are_never_mixed(voice, monkeypatch, tmp_path):
    voiceover.record(["one"], "Urdu", tmp_path)
    monkeypatch.setattr(voiceover, "speak_online", offline)
    with pytest.raises(AgentError):
        voiceover.record(["one", "two"], "Urdu", tmp_path)


def test_damaged_sound_is_reported(tmp_path):
    (tmp_path / "bad.mp3").write_bytes(b"not a sound")
    with pytest.raises(AgentError):
        read_sound(tmp_path / "bad.mp3")


def test_own_picture_and_heading(studio, tmp_path):
    video = written(studio)
    (tmp_path / "3.png").write_bytes(b"x")
    assert own_picture(tmp_path, 2).name == "3.png" and own_picture(tmp_path, 0) is None
    slide = slide_for(video, 2, tmp_path)
    assert slide["heading"] == video["parts"][0] and slide["picture"].endswith("3.png")


def test_video_needs_an_approved_script(studio, voice):
    with pytest.raises(AgentError):
        studio.start_video(written(studio)["id"])


def count_of(video):
    return len(video["scenes"])


def test_whole_video(web, studio, voice, engine):
    made = written(studio)["id"]
    studio.approve(made)
    old = studio.video(made)
    old["scenes"][0].pop("slide")  # Like a script from before phase 5.
    studio._save(old)
    before = len(engine.asked)
    assert web.post(f"/api/videos/{made}/video").status_code == 200
    finish(studio)
    video = studio.video(made)
    assert video["status"] == "video" and video["error"] == "" and video["video"]["voice"] == "hi-IN-MadhurNeural"
    asked = engine.asked[before:]
    assert sum("Write only its slide" in one for one in asked) == 1 and sum("translate" in one for one in asked) > count_of(video) / 2
    assert all("\u0600" > letter or letter > "\u06ff" for text in voice for letter in text)  # Hindi letters, no Urdu.
    assert "آج" in (studio.folder / made / "captions.srt").read_text(encoding="utf-8")
    assert "-->" in (studio.folder / made / "captions-english.srt").read_text(encoding="utf-8")
    assert any(slide.get("caption", "").startswith("Aaj zibraa") for slide in FakeCamera.asked)  # Roman on the screen.
    folder, count = studio.folder / made, count_of(video)
    with av.open(str(folder / "video.mp4")) as film:
        assert (film.streams.video[0].width, film.streams.video[0].height) == (1920, 1080)
        lengths = [float(stream.duration * stream.time_base) for stream in film.streams]
    assert abs(lengths[0] - lengths[1]) < 0.1 and abs(lengths[0] - count * 1.3) < 0.2  # Picture and sound together.
    assert len(list((folder / "slides").glob("*.jpg"))) == count and not (folder / "making.mp4").exists()
    assert (folder / "captions.srt").read_text(encoding="utf-8").startswith("1\n00:00:00,300 --> ")
    assert "thumb" in FakeCamera.asked[-1]

    address = f"/api/videos/{made}/files"
    assert web.get(f"{address}/video.mp4", headers={"Range": "bytes=0-9"}).status_code == 206  # So you can jump in the player.
    assert web.get(f"{address}/thumbnail.jpg").status_code == web.get(f"{address}/slides/01.jpg").status_code == 200
    assert web.get(f"{address}/script.json").status_code == web.get(f"{address}/..%2f..%2fdata%2fjarvis.db").status_code == 404

    scenes = [dict(scene) for scene in video["scenes"]]
    scenes[1]["show"] = "- Mine"
    assert studio.edit(made, scenes, None)["status"] == "script"  # Must be checked again.
    (folder / "pictures").mkdir()
    (folder / "pictures" / "1.jpg").write_bytes(b"mine")
    studio.remove(made)
    assert [file.name for file in folder.rglob("*") if file.is_file()] == ["1.jpg"]


def test_stopped_video_leaves_no_half_file(studio, voice, monkeypatch):
    made = written(studio)["id"]
    studio.approve(made)
    take = FakeCamera.take

    def stop_then_take(self, *details):
        studio.stop()
        return take(self, *details)

    monkeypatch.setattr(FakeCamera, "take", stop_then_take)
    studio.start_video(made)
    finish(studio)
    video, folder = studio.video(made), studio.folder / made
    assert "Stopped" in video["error"] and video["status"] == "media"
    assert not (folder / "video.mp4").exists() and not (folder / "making.mp4").exists()
