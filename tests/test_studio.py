"""Checks of the Research and Content agents, with a pretend AI engine and pretend websites."""

import json
import threading
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from app.api.routes import create_app
from app.core.ai import AgentError, ask_json, form, whole_sentences
from app.core.content import plan_scenes, screen_text, tidy_screen, tidy_upload
from app.core.llm import JarvisBrain
from app.core.memory import Memory
from app.core.research import people_ask
from app.core.hindi import convert, split_words, unknown_words
from app.core.studio import Studio, UnknownVideo, find_request, folder_name
from tests.test_jarvis import FakeVoice, FakeVoiceID, FakeWake

ARTICLE = ("A for loop is a control flow statement in programming. It repeats a block of code many times. "
           "Many languages have a for loop with three parts. This fourth sentence is not used by JARVIS.")


def fill(shape):
    """A valid answer for any form: every text is "text"."""
    if shape["type"] == "string":
        if shape.get("pattern") == "^[a-z]{1,18}$":
            return "zibra"
        if shape.get("pattern", "").startswith("^[\u0905"):
            return "ज़ि"
        return "text" if "maxLength" in shape else "آج زبرا text"  # Something to say, with a word that is in no list.
    if shape["type"] == "array":
        return [f"{fill(shape['items'])}{chr(97 + i)}" if shape["items"]["type"] == "string" else fill(shape["items"])
                for i in range(shape["minItems"])]
    return {name: fill(field) for name, field in shape["properties"].items()}


class FakeEngine:
    """Answers every form. `gate` lets a test hold the engine; `broken` makes answers incomplete."""

    def __init__(self):
        self.asked, self.gate, self.broken = [], threading.Event(), False
        self.gate.set()
        self.reached = threading.Event()  # Set when a question arrives.

    def __call__(self, request):
        self.reached.set()
        self.gate.wait(5)
        body = json.loads(request.content)
        self.asked.append(body["messages"][0]["content"] + "\n" + body["messages"][1]["content"])
        answer = fill(body["response_format"]["json_schema"]["schema"])
        if "programming_language" in answer:
            answer.update(search="for loop in C++", programming_language="C++")
        text = '{"say": "cut o' if self.broken else json.dumps(answer)
        return httpx.Response(200, json={"choices": [{"message": {"content": text}}]})


def fake_web(request):
    """Wikipedia, YouTube suggestions and Stack Overflow."""
    seen.append(str(request.url))
    if "wikipedia" in request.url.host:
        return httpx.Response(200, json={"query": {"pages": [
            {"title": "For loop", "fullurl": "https://en.wikipedia.org/wiki/For_loop", "extract": ARTICLE},
            {"title": "Opera", "fullurl": "https://en.wikipedia.org/wiki/Opera", "extract": "Opera is a form of theatre and music."},
            {"title": "Missing", "missing": True}]}})
    if "google" in request.url.host:
        return httpx.Response(200, json=["q", ["c++ loops for beginners"], [], {}])
    return httpx.Response(200, json={"items": [{"title": "Why &quot;for&quot;?", "link": "https://stackoverflow.com/q/1"}]})


seen = []


@pytest.fixture
def engine():
    seen.clear()
    return FakeEngine()


@pytest.fixture
def studio(engine, tmp_path):
    client = httpx.Client(transport=httpx.MockTransport(engine), base_url="http://engine")
    return Studio(client, Memory(tmp_path / "data"), tmp_path / "projects", httpx.Client(transport=httpx.MockTransport(fake_web)))


@pytest.fixture
def web(studio):
    brain = JarvisBrain(studio.engine, studio.memory, lambda message: None, studio)
    return TestClient(create_app(brain, FakeVoice(), FakeWake, FakeVoiceID()), base_url="http://localhost")


def finish(studio):
    """Wait until the agents are done."""
    end = time.monotonic() + 30  # The AI engine may be busy on the same laptop.
    while studio.job:
        assert time.monotonic() < end, "The work did not finish."
        time.sleep(0.01)


def researched(studio, minutes=3):
    video = studio.create("C++ loops", minutes, "Urdu")
    studio.start_research(video["id"])
    finish(studio)
    return studio.video(video["id"])


def written(studio):
    video = researched(studio)
    studio.start_script(video["id"], 1)
    finish(studio)
    return studio.video(video["id"])


@pytest.mark.parametrize("message, found", [
    ("Jarvis, C++ loops par 5 minute ki video banao.", ("C++ loops", 5)),
    ("photosynthesis ke bare mein video bana do", ("photosynthesis", 15)),
    ("make a 3 minute video about black holes", ("black holes", 3)),
    ("Python functions par research karo", ("Python functions", 15)),
    ("C++ loops par 10 minute ki video banao", ("C++ loops", 8)),
    ("C++ loops par 35 minute ki video banao", ("C++ loops", 30)),
    ("سی پلس پلس پر 5 منٹ کی ویڈیو بناؤ", ("سی پلس پلس", 5)),
    ("YouTube par video kaise banate hain?", None),
    ("mujhe video pasand hai", None),
])
def test_understands_video_requests(message, found):
    assert find_request(message) == found


def test_folder_names_are_safe():
    assert [folder_name(t) for t in ("C++ Loops!", "../../etc", "پائتھون", "CON", "a" * 90)] == \
        ["cpp-loops", "etc", "video", "video-con", "a" * 40]


@pytest.mark.parametrize("minutes", [1, 3, 5, 8, 15, 30, 40])
def test_scene_plan_fits_the_length(minutes):
    scenes = plan_scenes(minutes)
    assert abs(sum(words for _, words in scenes) - minutes * 120) <= minutes * 9
    kinds = [kind for kind, _ in scenes]
    assert kinds[0] == "Hook" and kinds[-1] == "Ending"
    if minutes > 1:
        assert kinds.index("Subscribe") > kinds.index("Samjhana")  # Never before something useful.


def test_research(studio, engine):
    studio.memory.add_fact("Mera naam Ali hai", "life")
    studio.memory.add_fact("My channel is about C++", "channel")
    video = researched(studio)
    found = video["research"]
    assert video["status"] == "research" and video["error"] == "" and len(found["angles"]) == 3
    assert [f["text"] for f in found["facts"]] == ["A for loop is a control flow statement in programming.",
        "It repeats a block of code many times.", "Many languages have a for loop with three parts."]  # Word for word.
    assert [s["title"] for s in found["sources"]] == ["For loop"]  # "Opera" has nothing to do with the topic.
    assert found["questions"][0]["title"] == 'Why "for"?'
    assert "My channel is about C++" in engine.asked[-1] and "Ali" not in "".join(engine.asked)
    assert not any("Ali" in address or "channel" in address for address in seen)  # Memory never goes to websites.
    assert "simple spoken Urdu" in engine.asked[-1]
    assert "wikipedia.org/wiki/For_loop" in (studio.folder / "cpp-loops" / "research.md").read_text(encoding="utf-8")


def test_research_without_internet(studio):
    def offline(request):
        raise httpx.ConnectError("no internet")
    studio.web = httpx.Client(transport=httpx.MockTransport(offline))
    video = researched(studio)
    assert "internet" in video["error"] and video["status"] == "idea"


def test_stack_overflow_only_for_code(studio):
    assert people_ask(studio.web, "tea", "none") == [] and seen == []


def test_script(studio, engine):
    video = written(studio)
    assert video["status"] == "script" and [s["kind"] for s in video["scenes"]] == [k for k, _ in plan_scenes(3)]
    folder = studio.folder / video["id"]
    assert sorted(f.name for f in folder.iterdir()) == ["research.md", "script.json", "script.txt", "upload.txt"]
    assert "ROMAN:" in (folder / "script.txt").read_text(encoding="utf-8")
    assert Studio(studio.engine, studio.memory, studio.folder, studio.web).video(video["id"]) == video  # After a restart.


def test_roman_version_keeps_every_word(studio, engine):
    text = "آپ کا نام کیا ہے؟ loop ٹھیک ہے ۔"
    urdu, hindi, roman = convert(text, {})
    assert " ".join(roman) == "Aap ka naam kya hai? Loop theek hai."
    assert " ".join(hindi) == "आप का नाम क्या है? loop ठीक है।"
    assert urdu == split_words(text) and len(urdu) == len(hindi) == len(roman)
    assert unknown_words("آج زبرا زبرا", {}) == ["زبرا"] and unknown_words("زبرا", {"زبرا": ("", "")}) == []
    video = written(studio)
    asked = [question for question in engine.asked if "Spell each word" in question]
    words = [line.split(". ")[1] for question in asked for line in question.split("Spell each word:\n")[1].splitlines()]
    assert "زبرا" in words and len(words) == len(set(words))  # No word is ever asked twice.
    assert video["scenes"][0]["roman"] == "Aaj zibraa text"
    assert whole_sentences("Ek jumla. Doosra jumla. Teesra adhoo") == "Ek jumla. Doosra jumla."
    assert studio.edit(video["id"], [{**s, "say": "نام"} for s in video["scenes"]], None)["scenes"][0]["roman"] == "Naam"


def test_same_letters_other_sound():
    roman = lambda text: " ".join(convert(text, {})[2])
    assert roman("میں نے کام کیا ہے۔ گھر میں کیا ہے؟") == "Main ne kaam kiya hai. Ghar mein kya hai?"
    assert roman("یہ کوڈ استعمال کیا جاتا ہے۔ کیا آپ نے دیکھا؟") == "Ye code istemal kiya jata hai. Kya aap ne dekha?"


def test_older_scripts_get_the_better_spelling(studio):
    video = written(studio)
    video["scenes"][0]["roman"] = "old spelling"
    studio._save(video)
    assert Studio(studio.engine, studio.memory, studio.folder, studio.web).video(video["id"])["scenes"][0]["roman"] == "Aaj zibraa text"


def test_long_video_is_planned_in_chapters(studio, engine):
    video = researched(studio, 15)
    studio.start_script(video["id"], 0)
    finish(studio)
    done = studio.video(video["id"])
    kinds = [scene["kind"] for scene in done["scenes"]]
    assert len(done["parts"]) == kinds.count("Samjhana") >= 15 and kinds.count("Subscribe") == 1
    assert kinds.count("Practice") >= 3 and kinds[-1] == "Ending" and done["upload"]
    assert any("chapters, from the easiest" in question for question in engine.asked)


def test_stopped_script_goes_on(studio, engine):
    video = researched(studio)
    engine.gate.clear()
    engine.reached.clear()
    studio.start_script(video["id"], 0)
    assert engine.reached.wait(5)
    with pytest.raises(AgentError):
        studio.start_script(video["id"], 0)  # Only one at a time.
    studio.stop()
    engine.gate.set()
    finish(studio)
    stopped = studio.video(video["id"])
    assert "Stopped" in stopped["error"] and stopped["parts"] and not stopped["upload"]
    studio.start_script(video["id"])
    finish(studio)
    done = studio.video(video["id"])
    assert done["upload"] and done["parts"] == stopped["parts"] and done["error"] == ""


def test_incomplete_answers_are_reported(studio, engine):
    engine.broken = True
    with pytest.raises(AgentError):
        ask_json(studio.engine, "", "", form(say={"type": "string"}), 10)
    assert len(engine.asked) == 2  # Tried twice.
    assert "complete answer" in researched(studio)["error"] and studio.job is None


def test_edit_approve_and_change(studio):
    video = written(studio)
    scenes = [dict(scene) for scene in video["scenes"]]
    scenes[0]["say"] = "Meri apni line"
    studio.edit(video["id"], scenes, video["upload"])
    assert studio.approve(video["id"])["status"] == "media"
    studio.start_scene(video["id"], 1, "chhota karo")
    finish(studio)
    after = studio.video(video["id"])
    assert after["scenes"][0]["say"] == "Meri apni line" and after["status"] == "script"  # Must be checked again.
    with pytest.raises(AgentError):
        studio.edit(video["id"], scenes[:2], None)


def test_remove_keeps_your_own_files(studio):
    video = written(studio)
    folder = studio.folder / video["id"]
    (folder / "mine.txt").write_text("keep")
    studio.remove(video["id"])
    assert [f.name for f in folder.iterdir()] == ["mine.txt"]
    with pytest.raises(UnknownVideo):
        studio.video(video["id"])
    assert studio.create("C++ loops", 3, "English")["id"] == "cpp-loops-2"  # Never writes into the old folder.


def test_every_script_asks_to_subscribe(studio):
    scenes = written(studio)["scenes"]
    assert ["سبسکرائب" in s["say"] for s in scenes] == [s["kind"] in ("Subscribe", "Ending") for s in scenes]


def test_screen_text_without_endless_repeats():
    assert tidy_screen("Looping is useful. ”, </code>” , </code>” , </code>” , </code>” , </code>”") == "Looping is useful."
    assert tidy_screen("for (int i = 0; i < 10; i++) { cout << i; }") == "for (int i = 0; i < 10; i++) { cout << i; }"


def test_code_marks_are_not_on_the_slide():
    assert screen_text({"points": ["One"], "code": "```cpp\nint i;\n  i++;\n```"}) == "- One\nCODE:\nint i;\n  i++;"


def test_upload_limits():
    upload = tidy_upload({"title": "<b>" + "x" * 200, "description": "d", "comment": "c", "tags": ["#a", "#a", "y" * 499]})
    assert len(upload["title"]) == 100 and "<" not in upload["title"] and upload["tags"] == ["a"]


def test_jarvis_asks_before_a_video(web, studio):
    asked = web.post("/api/chat", json={"message": "C++ loops par 3 minute ki video banao"})
    assert asked.text.startswith('Kya main "C++ loops" par 3 minute') and studio.videos() == []
    assert "research shuru kar di" in web.post("/api/chat", json={"message": "haan"}).text
    finish(studio)
    assert studio.videos()[0]["minutes"] == 3 and studio.videos()[0]["research"]


def test_web_videos(web, studio):
    made = web.post("/api/videos", json={"topic": "C++ loops", "minutes": 1, "language": "English"}).json()["id"]
    finish(studio)
    assert web.post(f"/api/videos/{made}/approve").status_code == 409  # No script yet.
    assert web.post(f"/api/videos/{made}/script", json={"angle": 2}).status_code == 200
    finish(studio)
    video = web.get("/api/videos").json()["videos"][0]
    body = {"scenes": [{"say": "Hi", "show": "x"} for _ in video["scenes"]], "upload": video["upload"]}
    assert web.put(f"/api/videos/{made}/script", json=body).json()["scenes"][0]["say"] == "Hi"
    assert web.post(f"/api/videos/{made}/approve").json()["status"] == "media"
    assert web.post("/api/videos/nothing/script", json={}).status_code == 404
    assert web.post("/api/videos", json={"topic": "x", "minutes": 99}).status_code == 422
    assert web.post("/api/videos", json={"topic": "my password is tiger"}).status_code == 409
    assert web.delete(f"/api/videos/{made}", headers={"origin": "http://evil.example"}).status_code == 403
    assert web.delete(f"/api/videos/{made}").json() == {"removed": True}
    assert "loadVideos" in web.get("/studio.js").text
