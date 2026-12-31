"""Checks of the second approval and the package for YouTube."""

import pytest

from app.core import publish
from app.core.ai import AgentError
from app.core.publish import steps, youtube_link
from tests.test_studio import engine, finish, studio, web, written  # noqa: F401 (fixtures)

YES = {"answer": "yes", "checked": True, "ai_label": False}
LINK = "https://www.youtube.com/watch?v=abc-DEF_123&t=5"


@pytest.fixture
def made(studio):
    """A project with a finished video. The files are only pretend."""
    video = written(studio)
    folder = studio.folder / video["id"]
    for name in publish.package(video):
        (folder / name).write_text(name)
    video.update(status="video", video={"seconds": 100, "voice": "x", "made": "now"})
    studio._save(video)
    return video["id"]


@pytest.mark.parametrize("text", [LINK, "youtu.be/abc-DEF_123?si=x", "https://youtube.com/shorts/abc-DEF_123",
                                  "https://studio.youtube.com/video/abc-DEF_123/edit"])
def test_youtube_links(text):
    assert youtube_link(text) == "https://youtu.be/abc-DEF_123"


@pytest.mark.parametrize("text", ["hello", "https://evil.example/watch?v=abc-DEF_123", "https://youtu.be/short",
                                  "javascript:alert(1)//youtu.be/abc-DEF_123"])
def test_other_links_are_refused(text):
    with pytest.raises(AgentError):
        youtube_link(text)


def test_steps_fit_the_video():
    video = {"video": {"seconds": 900, "voice": "hi-IN-MadhurNeural"}, "ai_label": True, "language": "Urdu"}
    assert any("Hindi" in step and publish.ENGLISH in step for step in steps(video))
    assert "verify" not in steps(video)[0] and any('"AI use" mein Yes' in step for step in steps(video))
    assert "youtube.com/verify" in steps({**video, "video": {"seconds": 901, "voice": "x"}, "language": "English"})[0]


def test_yes_needs_the_whole_checklist(web, studio, made):
    for body in ({"answer": "yes"}, {**YES, "checked": False}, {**YES, "ai_label": None}):
        assert web.post(f"/api/videos/{made}/decision", json=body).status_code == 409
    assert studio.video(made)["status"] == "video" and not (studio.folder / made / "upload").exists()


def test_yes_makes_the_package(web, studio, made):
    assert web.post(f"/api/videos/{made}/decision", json=YES).json()["status"] == "approved"
    place = studio.folder / made / "upload"
    assert sorted(file.name for file in place.iterdir()) == sorted([*publish.PACKAGE, publish.ENGLISH, publish.TEXT])
    text = (place / publish.TEXT).read_text(encoding="utf-8")
    assert "TITLE" in text and "PINNED COMMENT" in text and '"AI use" mein No' in text
    assert web.get("/api/videos").json()["videos"][0]["steps"]
    assert web.post(f"/api/videos/{made}/decision", json=YES).status_code == 409  # Only once.
    rows = studio.memory.db.execute("SELECT video, answer FROM approvals").fetchall()
    assert rows == [(made, "yes")]


def test_unapproved_video_cannot_be_published(web, studio, made):
    assert web.post(f"/api/videos/{made}/published", json={"link": LINK}).status_code == 409


def test_missing_file_is_reported(studio, made):
    (studio.folder / made / "captions.srt").unlink()
    with pytest.raises(AgentError, match="captions.srt"):
        studio.decide(made, "yes")
    assert studio.video(made)["status"] == "video"


def test_no_sends_the_script_back(web, studio, made):
    answer = web.post(f"/api/videos/{made}/decision", json={"answer": "no", "comment": "Misaal ghalat hai"}).json()
    assert answer["status"] == "script" and answer["wish"] == "Misaal ghalat hai"
    assert (studio.folder / made / "video.mp4").exists()  # Nothing is deleted.


def test_change_writes_one_scene_again(web, studio, made):
    assert web.post(f"/api/videos/{made}/decision", json={"answer": "change", "comment": "x"}).status_code == 409  # Which scene?
    assert web.post(f"/api/videos/{made}/decision", json={"answer": "change", "comment": "x", "scene": 99}).status_code == 409
    assert studio.memory.db.execute("SELECT count(*) FROM approvals").fetchone() == (0,)
    assert web.post(f"/api/videos/{made}/decision", json={"answer": "change", "comment": "chhota karo", "scene": 1}).status_code == 200
    finish(studio)
    assert studio.video(made)["status"] == "script"
    assert studio.memory.db.execute("SELECT comment FROM approvals").fetchone() == ("Scene 2: chhota karo",)


def test_changes_after_yes_take_the_package_away(studio, made):
    place = studio.folder / made / "upload"

    def edit(**upload):
        video = studio.video(made)
        return studio.edit(made, video["scenes"], {**video["upload"], **upload})["status"]

    studio.decide(made, "yes")
    assert edit() == "approved" and place.exists()  # Nothing is new.
    assert edit(description="New") == "video" and not place.exists()  # The video is fine, the package is old.
    studio.decide(made, "yes")
    assert edit(title="New title") == "media" and not place.exists()  # The title is on the thumbnail.


def test_published_video_is_remembered(web, studio, made):
    studio.decide(made, "yes")
    assert web.post(f"/api/videos/{made}/published", json={"link": "nonsense"}).status_code == 409
    video = web.post(f"/api/videos/{made}/published", json={"link": LINK}).json()
    assert video["status"] == "published" and video["youtube"]["link"] == "https://youtu.be/abc-DEF_123"
    web.post(f"/api/videos/{made}/published", json={"link": "https://youtu.be/ABCDEFGHIJK"})  # The link was wrong.
    notes = [fact for fact in studio.memory.facts if fact["category"] == "work"]
    assert len(notes) == 1 and "ABCDEFGHIJK" in notes[0]["text"]
    for change in (lambda: studio.edit(made, video["scenes"], None), lambda: studio.start_script(made, 0),
                   lambda: studio.start_scene(made, 0, ""), lambda: studio.start_video(made), lambda: studio.start_research(made)):
        with pytest.raises(AgentError, match="on YouTube already"):
            change()
    assert studio.video(made)["scenes"]
    assert web.post(f"/api/videos/{made}/published", json={"link": ""}).json()["status"] == "approved"
    assert not [fact for fact in studio.memory.facts if fact["category"] == "work"]


def test_remove_takes_the_package_too(studio, made):
    studio.decide(made, "yes")
    studio.remove(made)
    assert not (studio.folder / made).exists()
    assert studio.memory.db.execute("SELECT count(*) FROM approvals").fetchone() == (0,)
