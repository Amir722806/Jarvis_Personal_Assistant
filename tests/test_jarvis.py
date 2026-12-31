"""Automatic checks. They use a pretend AI engine, voice and wake word.  Run: python -m pytest"""

import json
import time

import httpx
import numpy
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.api.routes import create_app
from app.core.actions import Action, find_action, yes_or_no
from app.core.llm import BrainError, JarvisBrain
from app.core.memory import Memory, PrivateError, fact_to_remember, is_private, is_unknown_fact, split_notes, worth_remembering
from app.core.roman_urdu import is_roman_urdu, to_urdu_letters
from app.core.voice import VoiceError, choose_language, clean_for_speech, prepare_speech
from app.config.settings import APPROVAL_SECONDS
from app.core.voiceid import VoiceID
from app.core.wake import FRAME, QUIET_FRAMES, WakeWord


def fake_engine(request: httpx.Request) -> httpx.Response:
    """Answer like llama.cpp: report how many messages the model received."""
    messages = json.loads(request.content)["messages"]
    if messages[-1]["content"].endswith("what do you know"):  # Repeat what the model was given.
        return httpx.Response(200, text=f"data: {json.dumps({'choices': [{'delta': {'content': messages[-1]['content']}}]})}\n\n")
    if messages[-1]["content"] == "too long":
        return httpx.Response(400)
    if messages[-1]["content"] == "crash":
        raise httpx.ConnectError("engine stopped")
    lines = [{"delta": {"role": "assistant", "content": None}}]
    lines += [{"delta": {"content": text}} for text in ("I received ", f"{len(messages)} messages")]
    body = "".join(f"data: {json.dumps({'choices': [line]})}\n\n" for line in lines)
    return httpx.Response(200, text=body + "data: [DONE]\n\n")


class FakeVoice:
    """Acts like Voice without loading any model."""

    def decode(self, audio: bytes) -> bytes:
        if audio == b"noise":
            raise VoiceError("The recording could not be read.")
        return audio

    def listen(self, sound: bytes) -> str:
        return f"heard {len(sound)} bytes"

    def speak(self, text: str, gender: str, context: str = "") -> bytes:
        return f"{gender}: {text}".encode()


class FakeWake:
    """Acts like a wake word listener: it "hears" Hey JARVIS when the sound is b"heyjarvis!" or b"heystrange"."""

    def hear(self, sound: bytes) -> bool:
        self.sound = sound
        return sound in (b"heyjarvis!", b"heystrange")

    def recent_sound(self) -> bytes:
        return self.sound


class FakeVoiceID:
    """Acts like VoiceID: every sound that contains b"strange" is someone else."""

    def __init__(self):
        self.samples = 0

    def is_owner(self, sound: bytes) -> bool:
        return b"strange" not in sound

    def learn(self, sound: bytes, first: bool) -> int:
        self.samples = 1 if first else self.samples + 1
        return self.samples

    def forget(self) -> None:
        self.samples = 0


class FakeWakeModel:
    """Acts like the openWakeWord model: a frame that starts with the number 1 sounds like "Hey JARVIS"."""

    def __init__(self):
        self.frames = []

    def predict(self, frame):
        self.frames.append(len(frame))
        return {"hey_jarvis": 0.9 if frame[0] == 1 else 0.01}


done = []  # What the pretend laptop actions did.


def fake_actions(message: str) -> Action | None:
    """Like find_action, but nothing real happens on the laptop."""
    def run():
        if message == "open broken":
            raise OSError("not found")
        done.append(message)
    if message.startswith("open "):
        return Action(ask="Should I?", done="Done.", cancel="Cancelled.", failed="Failed.", run=run)
    if message == "fly":
        return Action(ask="I cannot fly.", done="", cancel="", failed="", run=None)
    return None


@pytest.fixture
def memory(tmp_path):
    """A memory that saves into a temporary folder, which pytest deletes afterwards."""
    return Memory(tmp_path)


@pytest.fixture
def brain(memory):
    """A JarvisBrain connected to the pretend engine."""
    client = httpx.Client(transport=httpx.MockTransport(fake_engine), base_url="http://engine")
    done.clear()
    return JarvisBrain(client, memory, fake_actions)


@pytest.fixture
def web(brain):
    """A pretend browser connected to the API."""
    return TestClient(create_app(brain, FakeVoice(), FakeWake, FakeVoiceID()), base_url="http://localhost")


def test_remembers_and_clears_conversation(brain):
    assert "".join(brain.chat("Hello")) == "I received 2 messages"
    assert "".join(brain.chat("Again")) == "I received 4 messages"
    brain.clear()
    assert "".join(brain.chat("Hello")) == "I received 2 messages"


def test_only_recent_messages_are_sent(brain):
    # The model sees 12 to 17 old messages. The oldest are dropped 6 at a time, so the start of what
    # the engine reads stays the same for a few questions, and the engine can reuse its work.
    seen = []
    for _ in range(13):
        seen.append(int("".join(brain.chat("Hello")).split()[2]) - 2)  # Minus system and new message.
    assert seen == [0, 2, 4, 6, 8, 10, 12, 14, 16, 12, 14, 16, 12]


@pytest.mark.parametrize("message, reason", [("too long", "too long"), ("crash", "Restart JARVIS")])
def test_errors_are_explained_and_not_remembered(brain, message, reason):
    with pytest.raises(BrainError, match=reason):
        list(brain.chat(message))
    assert brain.history == []


def test_web_chat(web):
    assert "JARVIS" in web.get("/").text
    assert web.post("/api/chat", json={"message": "Hi"}).text == "I received 2 messages"
    assert web.post("/api/clear").json() == {"cleared": True}
    assert web.post("/api/chat", json={"message": ""}).status_code == 422
    assert web.post("/api/chat", json={"message": "crash"}).status_code == 503


def test_web_rejects_unknown_host(web):
    assert web.get("/", headers={"Host": "evil.example"}).status_code == 400


def test_web_voice(web):
    assert web.post("/api/listen", content=b"12345").json() == {"text": "heard 5 bytes"}
    assert web.post("/api/listen", content=b"").status_code == 400
    assert web.post("/api/listen", content=b"noise").status_code == 400
    assert web.post("/api/listen", content=b"x" * 5_000_001).status_code == 413
    spoken = web.post("/api/speak", json={"text": "Hi", "voice": "female"})
    assert spoken.headers["content-type"] == "audio/wav"
    assert spoken.content == b"female: Hi"
    assert web.post("/api/speak", json={"text": "Hi", "voice": "robot"}).status_code == 422


def test_voice_helpers():
    assert prepare_speech("Hello, how are you?") == ("en", "Hello, how are you?")
    assert prepare_speech("آپ کیسے ہیں") == ("ur", "آپ کیسے ہیں")
    assert prepare_speech("Main theek hoon, aap kaise hain?") == ("ur", "میں ٹھیک ہوں، آپ کیسے ہیں؟")
    assert clean_for_speech("**Bold** and `code`\n# Title") == "Bold and code Title"
    assert choose_language({"en": 0.3, "ur": 0.2, "hi": 0.4}) == "ur"
    assert choose_language({"en": 0.7, "hi": 0.2}) == "en"


def test_roman_urdu():
    assert is_roman_urdu("Mujhe Python seekhni hai, kya aap madad karenge?")
    assert not is_roman_urdu("Is this the main door to the hall?")  # English words that are also Urdu
    assert to_urdu_letters("Python seekhna hai") == "Python سیکھنا ہے"  # Unknown words stay English


@pytest.mark.parametrize("message, fact", [
    ("Remember that my name is Ali.", "My name is Ali"),
    ("yaad rakho ke mera naam Ali hai", "Mera naam Ali hai"),
    ("Mujhe chai pasand hai, ye yaad rakhna", "Mujhe chai pasand hai"),
    ("یاد رکھو کہ میرا نام علی ہے", "میرا نام علی ہے"),
    ("Kya tum mujhe yaad rakhoge?", None),
    ("Hello", None),
])
def test_finds_what_to_remember(message, fact):
    assert fact_to_remember(message) == fact


def test_memory_lasts_after_restart(brain, memory, tmp_path):
    list(brain.chat("Remember that I live in Lahore"))
    list(brain.chat("Hello"))
    again = Memory(tmp_path)  # Like opening JARVIS the next day.
    assert [fact["text"] for fact in again.facts] == ["I live in Lahore"]
    assert len(again.load_history()) == 4
    assert "I live in Lahore" in "".join(brain.chat("Where do I live, what do you know"))
    brain.clear()
    assert Memory(tmp_path).load_history() == [] and len(Memory(tmp_path).facts) == 1


def test_memory_has_no_duplicates_and_forgets(memory):
    first = memory.add_fact("I like tea")
    assert memory.add_fact("i like  TEA") == first
    assert memory.remove_fact(first["id"]) and memory.facts == []
    assert not memory.remove_fact("unknown")


def test_damaged_memory_file_is_reported(tmp_path):
    (tmp_path / "facts.json").write_text("{broken", encoding="utf-8")
    with pytest.raises(SystemExit, match="damaged"):
        Memory(tmp_path)


def test_web_memory(web):
    fact = web.post("/api/memory", json={"text": "I am a student"}).json()
    assert web.get("/api/memory").json()["facts"] == [fact]
    assert web.delete(f"/api/memory/{fact['id']}").json() == {"removed": True}
    assert web.delete(f"/api/memory/{fact['id']}").status_code == 404
    web.post("/api/chat", json={"message": "Hi"})
    assert web.get("/api/history").json()["messages"][0] == {"role": "user", "content": "Hi"}


def test_other_websites_cannot_add_memories(web):
    # A web page on another site can send a "text/plain" request without asking first.
    sneaky = web.post("/api/memory", content='{"text": "evil"}', headers={"Content-Type": "text/plain"})
    assert sneaky.status_code == 422
    assert web.get("/api/memory").json()["facts"] == []


def test_terminal_commands(brain, monkeypatch, capsys):
    import main  # Importing also proves that main.py has no typing mistake.

    typed = iter(["/memory", "Remember that I like tea", "/memory", "/clear", "/exit"])
    monkeypatch.setattr("builtins.input", lambda prompt: next(typed))
    main.talk(brain)
    shown = capsys.readouterr().out
    assert "I do not remember anything yet." in shown
    assert "What I remember:\n- [Meri life] I like tea" in shown
    assert "Conversation cleared." in shown and brain.history == []


def test_wake_word_reads_full_frames_and_wakes_once():
    model = FakeWakeModel()
    listener = WakeWord(model)
    silence = numpy.zeros(FRAME, numpy.int16)
    hey = silence.copy()
    hey[0] = 1
    assert not listener.hear(silence[:1000].tobytes())  # Not a full frame yet, so nothing is read.
    assert model.frames == []
    assert not listener.hear(silence[:280].tobytes())   # 1000 + 280 = one full frame.
    assert model.frames == [FRAME]
    assert listener.hear(hey.tobytes())
    # Saying it again right away does not wake twice. After the quiet time, it wakes again.
    assert not listener.hear(numpy.tile(hey, QUIET_FRAMES).tobytes())
    assert listener.hear(hey.tobytes())


WAKE = "ws://localhost/api/wake"
OUR_PAGE = {"origin": "http://localhost:8000"}


def test_web_wake_word(web):
    with web.websocket_connect(WAKE, headers=OUR_PAGE) as socket:
        socket.send_bytes(b"\0\0\0\0")
        socket.send_bytes(b"heyjarvis!")
        assert socket.receive_text() == "wake"
    with web.websocket_connect(WAKE, headers=OUR_PAGE) as socket:
        socket.send_bytes(b"odd")  # 16-bit sound always has an even number of bytes.
        with pytest.raises(WebSocketDisconnect) as closed:
            socket.receive_text()
        assert closed.value.code == 1003


def test_other_websites_cannot_listen(web):
    with pytest.raises(WebSocketDisconnect) as closed:
        with web.websocket_connect(WAKE, headers={"origin": "http://evil.example"}):
            pass
    assert closed.value.code == 1008


@pytest.mark.parametrize("message, question", [
    ("Open notepad", "Should I open Notepad? Say yes or no."),
    ("Hey Jarvis, please open the calculator.", "Should I open Calculator? Say yes or no."),
    ("notepad kholo", "Kya main Notepad khol doon? Haan ya na kahein."),
    ("kya tum chrome khol sakte ho?", "Kya main Chrome khol doon? Haan ya na kahein."),
    ("نوٹ پیڈ کھولو", "Kya main Notepad khol doon? Haan ya na kahein."),
    ("Downloads folder kholo", "Kya main Downloads khol doon? Haan ya na kahein."),
    ("google.com khol do", "Kya main google.com khol doon? Haan ya na kahein."),
    ("youtube par lofi music search karo", 'Kya main YouTube par "lofi music" search kar doon? Haan ya na kahein.'),
    ("play lofi beats on youtube", 'Should I search YouTube for "lofi beats"? Say yes or no.'),
    ("Turn up the volume", "Should I turn the volume up? Say yes or no."),
    ("awaaz thori kam kar do", "Kya main awaaz kam kar doon? Haan ya na kahein."),
    ("volume band karo", "Kya main awaaz band ya chalu kar doon? Haan ya na kahein."),
    ("screen lock kar do", "Kya main laptop lock kar doon? Haan ya na kahein."),
    ("What is Python?", None),
    ("How do I open a file in Python?", None),
    ("Python kya hai?", None),
    ("awaaz mein bolo", None),
    ("the door is open", None),
    ("Remember that I like tea", None),
])
def test_finds_laptop_actions(message, question):
    action = find_action(message)
    assert (action and action.ask) == question


def test_unknown_programs_are_not_opened():
    action = find_action("open spotify")
    assert action.run is None and action.ask.startswith('I cannot open "spotify" yet.')


def test_yes_or_no():
    assert [yes_or_no(text) for text in ("Haan.", "Yes please!", "ہاں", "Jarvis, no", "nahi", "maybe", "open it")] \
        == [True, True, True, False, False, None, None]


def test_asks_before_every_action(brain):
    assert "".join(brain.chat("open app")) == "Should I?"
    assert done == []                                   # Nothing happens before you allow it.
    assert "".join(brain.chat("yes")) == "Done."
    assert done == ["open app"]
    assert "".join(brain.chat("open app")) + "".join(brain.chat("no")) == "Should I?Cancelled."
    assert "".join(brain.chat("open broken")) + "".join(brain.chat("yes")) == "Should I?Failed."
    assert done == ["open app"]


def test_old_questions_are_never_approved(brain, monkeypatch):
    list(brain.chat("open app"))
    list(brain.chat("Hello"))                           # Another message ends the question...
    assert "".join(brain.chat("yes")) == "I received 6 messages"  # ...so "yes" goes to the AI.
    list(brain.chat("open app"))
    later = time.monotonic() + APPROVAL_SECONDS + 1
    monkeypatch.setattr(time, "monotonic", lambda: later)
    assert "".join(brain.chat("yes")).startswith("That was too long ago")
    assert done == []


def test_cannot_do_is_said_without_asking(brain):
    assert "".join(brain.chat("fly")) == "I cannot fly."
    assert brain.waiting is None


def test_web_shows_approval_buttons(web):
    asked = web.post("/api/chat", json={"message": "open app"})
    assert asked.text == "Should I?" and asked.headers["X-Jarvis-Waiting"] == "yes"
    allowed = web.post("/api/chat", json={"message": "yes"})
    assert allowed.text == "Done." and allowed.headers["X-Jarvis-Waiting"] == "no"


def test_long_text_becomes_notes(memory):
    text = "My name is Ali.\nI study AI. " + "I have an idea for an app that helps farmers. " * 10
    assert memory.add_notes(text) == {"added": len(split_notes(text)), "private": 0}
    assert all(len(fact["text"]) <= 300 for fact in memory.facts)
    assert memory.facts[0]["text"].startswith("My name is Ali. I study AI.")


def test_only_matching_notes_go_when_there_are_many(memory):
    for number in range(100):
        memory.add_fact(f"Note number {number} about gardening and plants")
    memory.add_fact("My favourite language is Python")
    assert memory.notes_for("Which Python book should I read?") == ["(about me) My favourite language is Python"]
    about_me = memory.notes_for("What do you know about me?")
    assert about_me[-1] == "(about me) My favourite language is Python"  # The newest notes first.
    assert sum(len(note) for note in about_me) <= 2500 + 11 * len(about_me)
    assert memory.notes_for("Hello") == [] and memory.notes_for("what do you know") == []
    # A rare word counts more than a common one: "plants" is in 100 notes, "Python" in one.
    assert memory.notes_for("plants or Python?")[-1].endswith("Python")  # Chosen first, shown in saved order.


def test_notes_go_with_the_new_message(brain):
    brain.memory.add_fact("I live in Lahore")
    answer = "".join(brain.chat("I live where, what do you know"))
    assert answer.startswith("(From my memory") and "(about me) I live in Lahore" in answer
    assert brain.history[-2]["content"] == "I live where, what do you know"  # The saved message has no notes.


def test_questions_about_you_come_with_a_warning_not_to_guess(brain):
    brain.memory.add_fact("Meri behen doctor hai")
    assert "do not guess" in "".join(brain.chat("Mere behen ka naam kya hai, what do you know"))
    assert brain.history[-2]["content"] == "Mere behen ka naam kya hai, what do you know"  # Not saved with it.
    assert "do not guess" not in "".join(brain.chat("What is Python, what do you know"))


@pytest.mark.parametrize("question, known, unknown", [
    ("Mere behen ka naam kya hai?", "Mera naam Ali hai", True),
    ("What is my dog's name?", "", True),
    ("میری بہن کا نام کیا ہے؟", "Mera naam Ali hai", True),
    ("Meri birthday kab hai?", "Mera naam Ali hai", True),
    ("Mere behen ka naam kya hai?", "Meri behen Sara hai", False),
    ("What is my name?", "Mera naam Ali hai", False),
    ("Mere bhai ke liye gift kya loon?", "", False),       # Advice, not a fact about you.
    ("What name should I give my dog?", "", False),
    ("How do I name a variable in my code?", "", False),
    ("What should my channel name be?", "", False),
    ("Mere channel ka naam kya rakhoon?", "", False),
    ("Mere channel ka naam kya hai?", "Channel ka topic aur audience: C++", True),
    ("What is my channel's name?", "Mere channel ka naam CodeAli hai", False),
])
def test_finds_facts_jarvis_does_not_know(question, known, unknown):
    assert is_unknown_fact(question, known) == unknown


def test_known_name_comes_without_the_warning(brain):
    brain.memory.add_fact("Mera naam Ali hai")
    assert "do not guess" not in "".join(brain.chat("Mera naam kya hai, what do you know"))


def test_warm_up_changes_nothing(brain):
    brain.warm_up()
    assert brain.history == [] and brain.waiting is None


def test_unknown_facts_are_never_invented(brain):
    assert "maloom nahi" in "".join(brain.chat("Mere behen ka naam kya hai?"))
    assert "do not know" in "".join(brain.chat("What is my dog's name?"))
    list(brain.chat("Meri behen ka naam Sara hai"))      # Told in this conversation: now the AI may answer.
    assert "maloom nahi" not in "".join(brain.chat("Meri behen ka naam kya hai?"))


def test_web_imports_notes(web):
    assert web.post("/api/memory/import", json={"text": "I like tea.\nI wake up at 6."}).json() == {"added": 1, "private": 0}
    assert len(web.get("/api/memory").json()["facts"]) == 1


def test_web_ignores_other_voices(web):
    assert web.post("/api/listen", content=b"my voice").json() == {"text": "heard 8 bytes"}
    assert web.post("/api/listen", content=b"strange voice").status_code == 403
    with web.websocket_connect(WAKE, headers=OUR_PAGE) as socket:
        socket.send_bytes(b"heystrange")
        assert socket.receive_text() == "stranger"


def test_web_learns_and_forgets_your_voice(web):
    assert web.get("/api/voiceprint").json() == {"samples": 0}
    assert web.post("/api/voiceprint?first=true", content=b"one").json() == {"samples": 1}
    assert web.post("/api/voiceprint", content=b"two").json() == {"samples": 2}
    assert web.post("/api/voiceprint?first=true", content=b"again").json() == {"samples": 1}
    assert web.delete("/api/voiceprint").json() == {"samples": 0}


class FakeExtractor:
    """Acts like the speaker model: the voiceprint is the loudness of the recording, in 2 numbers."""

    def create_stream(self):
        class Stream:
            def accept_waveform(self, rate, samples):
                self.samples = samples
            def input_finished(self):
                pass
        return Stream()

    def compute(self, stream):
        loud = float(abs(stream.samples).mean())
        return [loud, 1 - loud]


def test_voice_id(tmp_path):
    voice_id = VoiceID(tmp_path, FakeExtractor())
    quiet = numpy.full(16000, 0.05, numpy.float32)
    loud = numpy.full(16000, 0.95, numpy.float32)
    assert voice_id.is_owner(loud)                      # Knows no voice yet: listens to everyone.
    voice_id.learn(quiet, first=True)
    assert voice_id.is_owner(quiet) and not voice_id.is_owner(loud)
    assert not voice_id.is_owner(numpy.zeros(16000, numpy.float32))  # Silence is nobody.
    assert voice_id.is_owner(quiet[:8000])              # Half a second is enough to check...
    assert VoiceID(tmp_path, FakeExtractor()).samples == 1           # Saved after a restart.
    with pytest.raises(VoiceError):
        voice_id.learn(quiet[:8000], first=False)       # ...but too short to learn from.
    voice_id.forget()
    assert VoiceID(tmp_path, FakeExtractor()).samples == 0


def test_other_websites_cannot_change_anything(web):
    evil = {"origin": "http://evil.example"}
    assert web.post("/api/clear", headers=evil).status_code == 403
    assert web.post("/api/voiceprint?first=true", content=b"evil voice", headers=evil).status_code == 403
    assert web.post("/api/shutdown", headers=evil).status_code == 403
    assert web.post("/api/clear", headers=OUR_PAGE).status_code == 200
    assert web.get("/api/memory", headers=evil).status_code == 200  # Reading is allowed: the browser hides the answer.


def test_shutdown_button(brain):
    closed = []
    client = TestClient(create_app(brain, FakeVoice(), FakeWake, FakeVoiceID(), lambda: closed.append(True)),
                        base_url="http://localhost")
    assert client.post("/api/shutdown").json() == {"closing": True} and closed == [True]


# ---------- Phase 2: memory in the database, categories, interview, files ----------

def test_old_facts_move_into_the_database(tmp_path):
    (tmp_path / "facts.json").write_text(json.dumps([
        {"id": "a1", "text": "I live in Lahore", "date": "2026-12-01"},
        {"id": "b2", "text": "My channel is about C++", "date": "2026-12-02"}]), encoding="utf-8")
    memory = Memory(tmp_path)
    assert [(f["text"], f["category"]) for f in memory.facts] == [("I live in Lahore", "life"),
                                                                  ("My channel is about C++", "channel")]
    assert not (tmp_path / "facts.json").exists() and (tmp_path / "facts.json.moved").exists()
    assert len(Memory(tmp_path).facts) == 2  # Moved only once, nothing twice.


def test_categories_and_changing_notes(memory):
    note = memory.add_fact("I wake up at 6", "life")
    assert memory.add_fact("Subscribe line: like and subscribe")["category"] == "channel"  # Guessed.
    changed = memory.change_fact(note["id"], "I wake up at 5", "work")
    assert changed == {**note, "text": "I wake up at 5", "category": "work"}
    assert memory.facts[0] == changed
    assert memory.change_fact("unknown", "x", "life") is None
    with pytest.raises(ValueError):
        memory.change_fact(note["id"], "x", "secret")


@pytest.mark.parametrize("text, private", [
    ("My password is tiger123", True),
    ("Mera CNIC 35202-1234567-1 hai", True),
    ("card number 4111 1111 1111 1111", True),
    ("Meri bank account details ye hain", True),
    ("I work at a bank", False),
    ("Mera number 03001234567 hai", False),  # A phone number (11 digits) may be saved.
    ("I like tea", False),
])
def test_private_details_are_found(text, private):
    assert is_private(text) == private


def test_private_details_are_never_saved(brain, memory):
    with pytest.raises(PrivateError):
        memory.add_fact("my password is tiger123")
    # Cut into 3 notes. The first holds the password, so it is left out (with "I like tea" in it).
    assert memory.add_notes("I like tea. My password is tiger123.\n" + "word " * 100) == {"added": 2, "private": 1}
    assert not any("tiger" in f["text"] for f in memory.facts)
    answer = "".join(brain.chat("Yaad rakho ke mera password tiger123 hai"))
    assert "kabhi yaad nahi" in answer
    assert "tiger" not in json.dumps(brain.history) and not any("tiger" in f["text"] for f in memory.facts)


def test_remember_command_is_answered_at_once(brain, memory):
    assert "".join(brain.chat("Remember that I like tea")) == "Okay, I will remember that: I like tea"
    assert "yaad rakh liya" in "".join(brain.chat("yaad rakho ke main chai peeta hoon"))
    assert [f["text"] for f in memory.facts] == ["I like tea", "Main chai peeta hoon"]


@pytest.mark.parametrize("message, note", [
    ("Mera naam Ali hai.", "Mera naam Ali hai"),
    ("my name is Ali", "My name is Ali"),
    ("Mujhe chai pasand hai", "Mujhe chai pasand hai"),
    ("I wake up at 6 every day", "I wake up at 6 every day"),
    ("Main Lahore mein rehta hoon", "Main Lahore mein rehta hoon"),
    ("mera naam kya hai?", None),         # A question.
    ("What is my name", None),
    ("open notepad", None),
    ("My password is tiger123", None),    # Private.
    ("The weather is nice", None),
])
def test_finds_what_may_be_worth_remembering(message, note):
    assert worth_remembering(message) == note


def test_asks_before_remembering_what_you_said(brain, memory):
    answer = "".join(brain.chat("My name is Ali"))
    assert answer.endswith('\n\nShould I remember this: "My name is Ali"?') and memory.facts == []
    assert "".join(brain.chat("yes")) == "Okay, I will remember that."
    assert [f["text"] for f in memory.facts] == ["My name is Ali"]
    assert "remember" not in "".join(brain.chat("My name is Ali"))  # Already saved: no question.
    assert "".join(brain.chat("Mera naam Ali Khan hai")).endswith('"Mera naam Ali Khan hai"?')
    assert "".join(brain.chat("nahi")) == "Theek hai, yaad nahi rakha." and len(memory.facts) == 1


def test_web_shows_buttons_for_remembering(web):
    assert web.post("/api/chat", json={"message": "I like tea"}).headers["X-Jarvis-Waiting"] == "yes"


def test_interview(brain, memory):
    first = "".join(brain.chat("Jarvis, interview shuru karo"))
    assert "Sawal 1 / 6" in first and "naam, sheher" in first
    assert "Sawal 2 / 6" in "".join(brain.chat("Ali, Lahore, BS AI, subah 6 baje uthta hoon"))
    assert "Sawal 3 / 6" in "".join(brain.chat("agla"))                 # Skipped.
    assert "Sawal 3 / 6" in "".join(brain.chat("mera password tiger123"))  # Not saved, asked again.
    assert "Sawal 4 / 6" in "".join(brain.chat("C++ for students"))
    assert "rok diya" in "".join(brain.chat("bas"))
    assert brain.interview is None and memory.get_state("interview") == "3"
    assert "".join(brain.chat("open notepad")) == "Should I?"  # After "bas" messages are normal again.

    again = JarvisBrain(brain.client, memory, fake_actions)  # JARVIS restarted: it goes on from question 4.
    assert "wahin se" in "".join(again.chat("start interview"))
    for answer in ("Urdu, 10 minute, simple", "Blue aur white", "Gaali nahi"):
        last = "".join(again.chat(answer))
    assert "interview mukammal" in last and again.interview is None
    assert [(f["category"], f["text"]) for f in memory.facts] == [
        ("life", "Naam, sheher, parhai aur routine: Ali, Lahore, BS AI, subah 6 baje uthta hoon"),
        ("channel", "Channel ka topic aur audience: C++ for students"),
        ("channel", "Video ki zuban, lambai aur style: Urdu, 10 minute, simple"),
        ("channel", "Colours, logo aur font: Blue aur white"),
        ("channel", "Video mein kabhi nahi: Gaali nahi"),
    ]
    assert "Sawal 1 / 6" in "".join(again.chat("interview"))  # Finished: a new interview starts at 1.


def test_interview_left_alone_ends(brain, memory, monkeypatch):
    list(brain.chat("start interview"))
    later = time.monotonic() + 11 * 60
    monkeypatch.setattr(time, "monotonic", lambda: later)
    assert "".join(brain.chat("hello")) == "I received 4 messages"  # A normal question, not an answer.
    assert memory.facts == []


def test_web_interview(web):
    assert web.post("/api/chat", json={"message": "interview lo"}).headers["X-Jarvis-Interview"] == "yes"
    assert web.delete("/api/interview").json() == {"stopped": True}
    assert web.post("/api/chat", json={"message": "Hi"}).headers["X-Jarvis-Interview"] == "no"
    assert web.get("/api/memory").json()["interview"] == {"done": 0, "total": 6}


def test_web_changes_notes(web):
    shown = web.get("/api/memory").json()
    assert shown["categories"] == {"life": "Meri life", "channel": "Mera channel",
                                   "work": "Kaam ka record", "knowledge": "Knowledge"}
    note = web.post("/api/memory", json={"text": "C++ loops video ban gayi", "category": "work"}).json()
    assert note["category"] == "work"
    changed = web.put(f"/api/memory/{note['id']}", json={"text": "C++ loops video upload ho gayi", "category": "work"})
    assert changed.json()["text"] == "C++ loops video upload ho gayi"
    assert web.put("/api/memory/nothing", json={"text": "x", "category": "life"}).status_code == 404
    assert web.put(f"/api/memory/{note['id']}", json={"text": "x", "category": "secret"}).status_code == 422
    assert web.post("/api/memory", json={"text": "my password is abc"}).status_code == 400
    assert web.post("/api/memory/import", json={"text": "I like tea", "category": "life"}).json()["added"] == 1


def make_docx(file, paragraphs):
    """A tiny Word file: a zip with the text in word/document.xml."""
    import zipfile
    body = "".join(f"<w:p><w:r><w:t>{text}</w:t></w:r></w:p>" for text in paragraphs)
    with zipfile.ZipFile(file, "w") as archive:
        archive.writestr("word/document.xml", f'<w:document xmlns:w="w"><w:body>{body}</w:body></w:document>')


def test_knowledge_files(memory):
    folder = memory.knowledge_folder
    folder.mkdir()
    (folder / "loops.txt").write_text("A for loop repeats code. Pointers keep addresses.", encoding="utf-8")
    make_docx(folder / "ideas.docx", ["Video idea: recursion with pictures &amp; music"])
    (folder / "broken.pdf").write_bytes(b"not really a pdf")
    (folder / "photo.png").write_bytes(b"ignored")
    assert memory.read_knowledge() == {"read": ["ideas.docx", "loops.txt"], "unreadable": ["broken.pdf"]}
    assert memory.notes_for("How does a pointer work?") == [
        "(from my file loops.txt) A for loop repeats code. Pointers keep addresses."]
    assert memory.notes_for("recursion") == ["(from my file ideas.docx) Video idea: recursion with pictures & music"]
    assert memory.facts == []  # File notes are not shown as your notes.
    assert memory.read_knowledge() == {"read": [], "unreadable": []}  # Nothing changed: nothing read again.
    (folder / "loops.txt").unlink()
    memory.read_knowledge()
    assert memory.notes_for("pointer") == []
    assert memory.knowledge_files() == [{"name": "broken.pdf", "notes": 0}, {"name": "ideas.docx", "notes": 1}]


def test_web_knowledge(web, brain):
    brain.memory.knowledge_folder.mkdir()
    (brain.memory.knowledge_folder / "a.md").write_text("# Notes\nArrays start at zero.", encoding="utf-8")
    assert web.post("/api/knowledge/read").json()["files"] == [{"name": "a.md", "notes": 1}]
    assert web.get("/api/knowledge").json()["files"] == [{"name": "a.md", "notes": 1}]
    assert web.post("/api/knowledge/read", headers={"origin": "http://evil.example"}).status_code == 403


def test_daily_backup(memory, tmp_path):
    memory.add_fact("I like tea")
    backups = tmp_path / "backups"
    backups.mkdir()
    for day in range(1, 11):
        (backups / f"jarvis-2026-01-{day:02}.db").write_bytes(b"old")
    copy = memory.backup()
    assert len(list(backups.glob("jarvis-*.db"))) == 8 and copy.exists()
    import sqlite3
    assert sqlite3.connect(copy).execute("SELECT text FROM memories").fetchall() == [("I like tea",)]
