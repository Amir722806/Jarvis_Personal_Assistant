"""The studio: keeps your video projects and lets the agents work on them in the background.

Every project is saved in data/jarvis.db after each step, so work goes on where it stopped. The folder
projects/<name> gets copies you can read, and the finished video.mp4, captions.srt and thumbnail.jpg.
"""

import ctypes
import json
import re
import threading
from collections.abc import Callable
from datetime import date, datetime
from pathlib import Path

import httpx

from app.config.settings import VIDEO_VOICES
from app.core import content, movie, publish, voiceover
from app.core.actions import Action
from app.core.ai import AgentError, ask_json, form
from app.core.hindi import convert, split_words, unknown_words
from app.core.memory import Memory, PrivateError, is_private
from app.core.research import research
from app.core.slides import Camera, slide_for

LANGUAGES = ("Urdu", "English")
LENGTHS = (1, 3, 5, 8, 15, 20, 30, 40)  # Minutes.
USUAL_LENGTH = 15  # When you do not say how long the video should be.
FILES = ("research.md", "script.json", "script.txt", "upload.txt", "video.mp4", "captions.srt",
         publish.ENGLISH, "thumbnail.jpg")
AFTER_CHECK = ("media", "video", "approved")  # Your check of the script is done.
MADE = ("slides/*.jpg", "voice/scene-*")  # Together with FILES: what JARVIS writes into a project folder.
WINDOWS_NAMES = re.compile(r"^(?:con|prn|aux|nul|com\d|lpt\d)$")  # Windows does not allow folders with these names.

# "C++ loops par 5 minute ki video banao", "research karo photosynthesis par", "make a video about loops".
MINUTES = r"(?:(?P<minutes>\d{1,2})\s*(?:-\s*)?(?:minutes?|mint|min|منٹ)\s*(?:ki\s+|ka\s+|long\s+|کی\s+)?)?"
VIDEO_REQUESTS = [re.compile(pattern, re.I) for pattern in (
    r"^(?P<topic>.+?)\s+(?:par|pe|pr|ke\s+bare\s+mein|ke\s+baare\s+mein)\s+(?:(?:ek|aik)\s+)?" + MINUTES +
    r"(?:video|script)\s+(?:banao|bana\s+do|banani\s+hai|likho|likh\s+do|tayyar\s+karo)$",
    r"^(?P<topic>.+?)\s+(?:par|pe|pr)\s+(?P<minutes>(?!))?research\s+(?:karo|kar\s+do|shuru\s+karo)$",
    r"^(?:make|create|write|prepare)\s+(?:me\s+)?(?:an?\s+)?" + MINUTES + r"(?:video|script)\s+(?:about|on)\s+(?P<topic>.+)$",
    r"^(?P<topic>.+?)\s+(?:پر|کے\s+بارے\s+میں)\s+(?:ایک\s+)?" + MINUTES + r"(?:ویڈیو|اسکرپٹ)\s+(?:بناؤ|بنا\s+دو|لکھو)$",
)]


def find_request(message: str) -> tuple[str, int] | None:
    """If the message asks for a video, return its topic and length in minutes."""
    text = re.sub(r"^(?:hey\s+|ok\s+)?jarvis[\s,]+", "", " ".join(message.split()).rstrip(".!۔ "), flags=re.I)
    for pattern in VIDEO_REQUESTS:
        match = pattern.match(text)
        if match and len(match["topic"]) <= 150:
            wanted = int(match["minutes"] or USUAL_LENGTH)
            return match["topic"].strip(" ,"), min(LENGTHS, key=lambda length: abs(length - wanted))
    return None


def folder_name(topic: str) -> str:
    """A safe folder name: "C++ Loops!" becomes "cpp-loops"."""
    name = topic.lower().replace("c++", "cpp").replace("c#", "csharp")
    name = re.sub(r"[^a-z0-9]+", "-", name).strip("-")[:40].strip("-")
    return f"video-{name}".strip("-") if not name or WINDOWS_NAMES.match(name) else name


def keep_awake(on: bool) -> None:
    """Ask Windows not to go to sleep by itself while the agents work. The screen may still turn off."""
    ctypes.windll.kernel32.SetThreadExecutionState(0x80000001 if on else 0x80000000)


class UnknownVideo(Exception):
    """There is no project with this id."""


class Studio:
    def __init__(self, engine: httpx.Client, memory: Memory, folder: Path, web: httpx.Client | None = None):
        """`web` is only replaced by the tests, so they never use the internet."""
        self.engine = engine
        self.memory = memory
        self.folder = folder
        self.web = web or httpx.Client(timeout=12, follow_redirects=True)
        self.job: dict | None = None  # What the agents do now: video id, step, done, total.
        self.stopping = False
        self.starting = threading.Lock()
        with memory.lock:
            memory.db.execute("CREATE TABLE IF NOT EXISTS videos (id TEXT PRIMARY KEY, status TEXT NOT NULL, "
                              "created TEXT NOT NULL, data TEXT NOT NULL)")
            memory.db.execute("CREATE TABLE IF NOT EXISTS sounds (urdu TEXT PRIMARY KEY, "
                              "hindi TEXT NOT NULL, roman TEXT NOT NULL)")
            memory.db.execute("CREATE TABLE IF NOT EXISTS approvals (video TEXT NOT NULL, date TEXT NOT NULL, "
                              "answer TEXT NOT NULL, comment TEXT NOT NULL)")
            memory.db.commit()
        for video in self.videos():  # The word list knows more words now than when an older script was written.
            if any(scene.get("roman") != self._roman(scene["say"], video["language"]) for scene in video["scenes"]):
                self._save(self._romanize(video))

    # ---- Projects ---------------------------------------------------------------------------------

    def videos(self) -> list[dict]:
        """Every project, newest first."""
        with self.memory.lock:
            rows = self.memory.db.execute("SELECT data FROM videos ORDER BY rowid DESC").fetchall()
        return [json.loads(row[0]) for row in rows]

    def video(self, video_id: str) -> dict:
        """One project. Raises UnknownVideo when it does not exist."""
        with self.memory.lock:
            row = self.memory.db.execute("SELECT data FROM videos WHERE id = ?", (video_id,)).fetchone()
        if row is None:
            raise UnknownVideo(video_id)
        return json.loads(row[0])

    def create(self, topic: str, minutes: int, language: str) -> dict:
        """A new project with the status "idea"."""
        topic = " ".join(topic.split())
        if is_private(topic):
            raise AgentError("The topic seems to hold a password or ID number, so JARVIS will not search for it.")
        name = first = folder_name(topic)
        used, number = {video["id"] for video in self.videos()}, 2
        while name in used or (self.folder / name).exists():
            name, number = f"{first}-{number}", number + 1
        video = {"id": name, "topic": topic, "minutes": minutes, "language": language, "status": "idea",
                 "created": date.today().isoformat(), "error": "", "research": None, "angle": None,
                 "parts": [], "scenes": [], "upload": None, "video": None}
        self._save(video)
        return video

    def remove(self, video_id: str) -> None:
        """Delete a project and the files JARVIS wrote. Files you added to its folder stay."""
        self._not_while_working(video_id)
        self.video(video_id)
        publish.remove_package(self.folder / video_id)
        with self.memory.lock:
            self.memory.db.execute("DELETE FROM videos WHERE id = ?", (video_id,))
            self.memory.db.execute("DELETE FROM approvals WHERE video = ?", (video_id,))
            self.memory.db.commit()
        folder = self.folder / video_id
        for name in FILES:
            (folder / name).unlink(missing_ok=True)
        for file in [file for pattern in MADE for file in folder.glob(pattern)]:
            file.unlink()
        for place in ("slides", "voice", "pictures"):  # Your own pictures stay.
            if (folder / place).exists() and not any((folder / place).iterdir()):
                (folder / place).rmdir()
        if folder.exists() and not any(folder.iterdir()):
            folder.rmdir()

    def edit(self, video_id: str, scenes: list[dict], upload: dict | None) -> dict:
        """Save your own changes to the script."""
        self._not_while_working(video_id)
        video = self.video(video_id)
        self._not_published(video)
        if len(scenes) != len(video["scenes"]):
            raise AgentError("The script has changed. Load the page again.")
        before = [(scene["say"], scene["show"]) for scene in video["scenes"]]
        old = video["upload"]
        for scene, new in zip(video["scenes"], scenes):
            if new["show"].strip() != scene["show"].strip():
                scene["slide"] = True  # You wrote this slide yourself, so the AI leaves it alone.
            scene.update(say=new["say"].strip(), show=new["show"].strip())
            scene["roman"] = self._roman(scene["say"], video["language"])
        if upload and video["upload"]:
            video["upload"] = content.tidy_upload(upload)
        if video["status"] in AFTER_CHECK:
            if before != [(scene["say"], scene["show"]) for scene in video["scenes"]]:
                self._go_back(video, "script")  # A changed script must be checked again.
            elif old["title"] != video["upload"]["title"]:
                self._go_back(video, "media")  # The title is on the thumbnail.
            elif old != video["upload"] and video["status"] == "approved":
                self._go_back(video, "video")  # Only the text for YouTube is new: the video itself is still good.
        self._save(video)
        return video

    def approve(self, video_id: str) -> dict:
        """You read the script and the facts are right: it is ready for pictures and voice."""
        self._not_while_working(video_id)
        video = self.video(video_id)
        if video["status"] not in ("script", "media") or not video["upload"]:
            raise AgentError("The script is not finished yet.")
        video["status"] = "media"
        self._save(video)
        return video

    def decide(self, video_id: str, answer: str, comment: str = "", scene: int | None = None, ai_label: bool = False) -> dict:
        """The second check, after you watched the video. "yes" makes the package for YouTube, "no" sends the
        script back to the Content page with your comment, and "change" lets the AI write one scene again."""
        self._not_while_working()
        video = self.video(video_id)
        if video["status"] != "video":
            raise AgentError("No finished video of this project waits for your check.")
        if answer == "yes":
            video["ai_label"] = ai_label
            publish.make_package(self.folder / video_id, video, upload_text(video))
            video.update(status="approved", wish="")
            self._save(video)
        elif answer == "change":
            if scene is None or not comment:
                raise AgentError("Choose a scene and write what should change.")
            self.start_scene(video_id, scene, comment)
            comment = f"Scene {scene + 1}: {comment}"
        else:
            video.update(status="script", wish=comment)
            self._save(video)
        with self.memory.lock:
            self.memory.db.execute("INSERT INTO approvals VALUES (?, ?, ?, ?)",
                                   (video_id, datetime.now().isoformat(timespec="seconds"), answer, comment))
            self.memory.db.commit()
        return self.video(video_id)

    def published(self, video_id: str, link: str) -> dict:
        """You uploaded the video: keep its link, and a note in "Kaam ka record". An empty link takes both back."""
        self._not_while_working(video_id)
        video = self.video(video_id)
        if video["status"] not in ("approved", "published"):
            raise AgentError("Only a video that you approved can be published.")
        link = publish.youtube_link(link) if link.strip() else ""
        old = video.get("youtube") or {}
        if old.get("note"):
            self.memory.remove_fact(old["note"])
        if link:
            day = old.get("date") or date.today().isoformat()
            video.update(status="published", youtube={"link": link, "date": day, "note": self._work_note(video, link, day)})
        else:
            video.update(status="approved", youtube=None)
        self._save(video)
        return video

    def _work_note(self, video: dict, link: str, day: str) -> str | None:
        """Remember in the memory which video was uploaded, and when. Returns the id of the note."""
        try:
            return self.memory.add_fact(f'Video "{video["upload"]["title"]}" ({video["topic"]}) YouTube par upload hui, '
                                        f"{day}: {link}", "work")["id"]
        except PrivateError:  # Something in the title looks like an ID number: then there is only no note.
            return None

    def _go_back(self, video: dict, status: str) -> None:
        """The video must be checked again, so its package for YouTube goes away."""
        publish.remove_package(self.folder / video["id"])
        video["status"] = status

    def _not_published(self, video: dict) -> None:
        if video["status"] == "published":
            raise AgentError("This video is on YouTube already. To change it here, first remove its link on the Publishing page.")

    # ---- Work in the background -------------------------------------------------------------------

    def start_research(self, video_id: str) -> None:
        self._start(video_id, self._research)

    def start_script(self, video_id: str, angle: int | None = None) -> None:
        """Write the script for one of the 3 angles. angle=None goes on with a script that was stopped."""
        self._not_while_working()
        video = self.video(video_id)
        self._not_published(video)
        if angle is not None:
            if not video["research"]:
                raise AgentError("The research is not finished yet.")
            publish.remove_package(self.folder / video_id)
            video.update(angle=video["research"]["angles"][angle], parts=[], scenes=[], upload=None, status="research")
            self._save(video)
        elif not video["angle"]:
            raise AgentError("Choose one of the 3 angles first.")
        self._start(video_id, self._script)

    def start_scene(self, video_id: str, number: int, wish: str) -> None:
        """Write one scene again."""
        if not 0 <= number < len(self.video(video_id)["scenes"]):
            raise AgentError("This scene does not exist.")
        self._start(video_id, lambda video: self._scene_again(video, number, wish))

    def start_video(self, video_id: str) -> None:
        """Make the slides, the voice and the MP4 from a script that you approved."""
        video = self.video(video_id)
        self._not_published(video)
        if video["status"] not in AFTER_CHECK:
            raise AgentError('Read the script first and press "Script theek hai" on the Content page.')
        self._start(video_id, self._video)

    def stop(self) -> None:
        """Stop after the current step. What is finished stays saved."""
        self.stopping = True

    def request(self, message: str) -> Action | None:
        """ "C++ loops par 5 minute ki video banao": ask first, then create the project and start the research."""
        found = find_request(message)
        if not found or is_private(message):
            return None
        topic, minutes = found

        def run() -> None:
            try:
                self._not_while_working()
                self.start_research(self.create(topic, minutes, LANGUAGES[0])["id"])
            except AgentError as error:
                raise OSError(str(error)) from error

        return Action(ask=f'Kya main "{topic}" par {minutes} minute ki video ki research shuru karun?',
                      done="Theek hai, research shuru kar di. Research page par 3 angles aayenge, aap ek chunein.",
                      cancel="Theek hai, research shuru nahi ki.",
                      failed="Abhi ek aur video par kaam chal raha hai. Us ke baad dobara kahein.", run=run)

    def _not_while_working(self, video_id: str | None = None) -> None:
        """Raise when the agents are busy (with this project, if one is given)."""
        if self.job and video_id in (None, self.job["id"]):
            raise AgentError("JARVIS is working on a video. Wait until it is finished, or press Stop.")

    def _start(self, video_id: str, work: Callable[[dict], None]) -> None:
        """Run one piece of work on another thread. Only one at a time: there is one AI engine."""
        video = self.video(video_id)
        self._not_published(video)
        with self.starting:
            self._not_while_working()
            self.job = {"id": video_id, "step": "Shuru ho raha hai", "done": 0, "total": 0}
            self.stopping = False
        video["error"] = ""
        self._save(video)

        def run() -> None:
            keep_awake(True)
            try:
                work(video)
            except AgentError as error:
                video["error"] = str(error)
                self._save(video)
            except Exception as error:  # Never leave the page waiting for work that has crashed.
                video["error"] = f"Something went wrong: {type(error).__name__}. Please try again."
                self._save(video)
                raise
            finally:
                keep_awake(False)
                self.job = None

        threading.Thread(target=run, daemon=True).start()

    def _step(self, text: str, done: int = 0, total: int = 0) -> None:
        """Tell the page what is going on. Also the moment at which Stop works."""
        if self.stopping:
            raise AgentError("Stopped. You can go on later.")
        self.job.update(step=text, done=done, total=total)

    def _about_channel(self) -> str:
        """Your notes about the channel, so the script fits it. They only go to the AI model on this laptop."""
        notes = [fact["text"] for fact in self.memory.facts if fact["category"] == "channel"]
        return " ".join(notes)[-800:]

    def _research(self, video: dict) -> None:
        # Only notes from your files and Knowledge: parts of your life do not belong in a video.
        notes = [note for note in self.memory.notes_for(video["topic"])
                 if note.startswith(("(from my file", "(my notes)"))]
        found = research(self.engine, self.web, video["topic"], self._about_channel(), notes, video["language"], self._step)
        self._go_back(video, "research")
        video.update(research=found, angle=None, parts=[], scenes=[], upload=None, status="research")
        self._save(video)

    def _script(self, video: dict) -> None:
        about, total = self._about_channel(), len(content.plan_scenes(video["minutes"])) + 2
        if not video["parts"]:
            self._step("Script ka naqsha bana raha hoon", 0, total)
            video["parts"] = content.outline(self.engine, video, about, self._step)
            self._save(video)
        for number in range(len(video["scenes"]), total - 2):
            self._step(f"Scene {number + 1} / {total - 2} likh raha hoon", number + 1, total)
            video["scenes"].append(self._with_roman(content.write_scene(self.engine, video, number, about), video))
            self._save(video)
        if not video["upload"]:
            self._step("Title, description aur tags likh raha hoon", total - 1, total)
            video["upload"] = content.write_upload(self.engine, video, about)
        video["status"] = "script"
        self._save(video)

    def _scene_again(self, video: dict, number: int, wish: str) -> None:
        self._step(f"Scene {number + 1} dobara likh raha hoon")
        scene = content.write_scene(self.engine, video, number, self._about_channel(), wish or "Say it in a fresh, simpler way.")
        video["scenes"][number] = self._with_roman(scene, video)
        if video["status"] in AFTER_CHECK:
            self._go_back(video, "script")
        self._save(video)

    def _video(self, video: dict) -> None:
        if video["status"] == "approved":
            self._go_back(video, "video")
            self._save(video)
        scenes, folder = video["scenes"], self.folder / video["id"]
        count = len(scenes)
        old = [number for number, scene in enumerate(scenes) if not scene.get("slide")]
        urdu = video["language"] == "Urdu"
        total = len(old) + (3 if urdu else 2) * count
        for done, number in enumerate(old):
            self._step(f"Scene {number + 1} ki slide likh raha hoon", done, total)
            scenes[number].update(show=content.write_slide(self.engine, video, number, self._about_channel()), slide=True)
            self._save(video)
        begun = len(old)
        if urdu:
            for number in range(count):
                self._step(f"Hindi huroof aur English subtitles: scene {number + 1} / {count}", begun + number, total)
                self._prepare_speech(video, number)
            begun += count
        said = [split_words(scene["say"]) for scene in scenes]
        forms = [convert(scene["say"], self._learned()) if urdu else (words, words, words) for scene, words in zip(scenes, said)]
        self._step("Awaaz bana raha hoon", begun, total)
        for_hindi = urdu and VIDEO_VOICES["Urdu"].startswith("hi-")
        voice, sounds = voiceover.record([" ".join(form[1]) if for_hindi else scene["say"] for scene, form in zip(scenes, forms)],
                                         video["language"], folder / "voice",
                                         lambda done: self._step(f"Awaaz: scene {done} / {count}", begun + done, total),
                                         [scene["say"] for scene in scenes])
        begun += count
        self._step("Slides ka design khol raha hoon", begun, total)
        (folder / "slides").mkdir(exist_ok=True)
        written, english = [], []  # The subtitles: as in the script, and in English.
        with Camera() as camera, movie.Movie(folder / "video.mp4") as film:
            for number, sound in enumerate(sounds):
                self._step(f"Video: scene {number + 1} / {count}", begun + number, total)
                samples = movie.read_sound(sound["file"])
                slide = slide_for(video, number, folder / "pictures")
                start = film.seconds
                length = len(samples) / movie.RATE
                own, _, roman = forms[number]
                times = movie.word_times(sound["marks"], len(own), length)
                film.add(self._shots(camera, slide, movie.captions(roman, times), length), samples)
                begin = start + movie.BEFORE
                written += [(begin + a, begin + b, line) for a, b, line in movie.captions(own, times)]
                if urdu:
                    english += [(begin + a, begin + b, line) for a, b, line in
                                movie.translated_captions(scenes[number]["english"], own, times)]
                (folder / "slides" / f"{number + 1:02}.jpg").write_bytes(camera.take({**slide, "seen": 99, "caption": ""}))
            for file in (folder / "slides").glob("*.jpg"):  # From a longer, older script.
                if file.stem.isdigit() and int(file.stem) > count:
                    file.unlink()
            self._step("Thumbnail bana raha hoon", total - 1, total)
            (folder / "thumbnail.jpg").write_bytes(camera.take({"thumb": video["upload"]["title"], "topic": video["topic"]}, 1280, 720))
            seconds = film.seconds
        (folder / "captions.srt").write_text(movie.subtitles(written), encoding="utf-8")
        if urdu:
            (folder / publish.ENGLISH).write_text(movie.subtitles(english), encoding="utf-8")
        video["video"] = {"seconds": round(seconds), "voice": voice, "made": datetime.now().isoformat(timespec="seconds")}
        video.update(status="video", wish="")  # Now it waits for your second check.
        self._save(video)

    def _prepare_speech(self, video: dict, number: int) -> None:
        """Everything a scene needs before it is spoken: no unknown words, and its English subtitles."""
        scene, about = video["scenes"][number], self._about_channel()
        self._learn(scene["say"], video)
        scene["roman"] = self._roman(scene["say"], video["language"])
        if scene.get("english_of") != scene["say"]:  # Kept, so only changed scenes are translated again.
            words = split_words(scene["say"])
            whole = [" ".join(words[first:last]) for first, last in movie.sentences(words)]
            scene.update(english=content.translate(self.engine, video, whole, about), english_of=scene["say"])
        self._save(video)

    def _shots(self, camera: Camera, slide: dict, lines: list, length: float) -> list:
        """The pictures of one scene: a new one for every caption, and the points come up one after another."""
        spoken = [(movie.BEFORE + start, movie.BEFORE + end, line) for start, end, line in lines]
        if not spoken:
            return [(camera.take({**slide, "seen": 99, "caption": ""}), length + movie.SILENT_SCENE)]
        shots, end = [], movie.BEFORE + length + movie.AFTER
        for number, (begin, _, line) in enumerate(spoken):
            if self.stopping:
                self._step("")  # Stops here, not only after the whole scene.
            seen = 1 + number * len(slide["points"]) // len(spoken)
            begin = begin if number else 0
            until = spoken[number + 1][0] if number + 1 < len(spoken) else end
            shots.append((camera.take({**slide, "seen": seen, "caption": line}), until - begin))
        return shots

    # ---- Hindi and Roman letters --------------------------------------------------------------------

    def _learned(self) -> dict[str, tuple[str, str]]:
        """Words that are not in the word list, as the AI model spelled them: Urdu, then Hindi and Roman."""
        with self.memory.lock:
            rows = self.memory.db.execute("SELECT urdu, hindi, roman FROM sounds").fetchall()
        return {urdu: (hindi, roman) for urdu, hindi, roman in rows}

    def _roman(self, text: str, language: str) -> str:
        return " ".join(convert(text, self._learned())[2]) if language == "Urdu" else ""

    def _romanize(self, video: dict) -> dict:
        for scene in video["scenes"]:
            scene["roman"] = self._roman(scene["say"], video["language"])
        return video

    def _learn(self, text: str, video: dict) -> None:
        """Ask the AI model how to spell the unknown words, 12 at a time. They are remembered."""
        words = unknown_words(text, self._learned())
        for start in range(0, len(words), 12):
            some = words[start:start + 12]
            numbered = "\n".join(f"{number}. {word}" for number, word in enumerate(some, 1))
            lists = {name: {"type": "array", "items": {"type": "string", "pattern": pattern}, "minItems": len(some), "maxItems": len(some)}
                     for name, pattern in (("hindi", "^[\u0905-\u0939\u0958-\u095f][\u0900-\u094d\u0958-\u095f]{0,19}$"), ("roman", "^[a-z]{1,18}$"))}
            # The same instructions as for the scenes, so the engine does not have to read new ones.
            answer = ask_json(self.engine, content.instructions(video, self._about_channel()),
                              "Another job: spell these Urdu words in Hindi letters and in English letters. Do not translate, "
                              "the sound stays the same. Examples: دیکھتے = देखते = dekhte, خوبصورت = ख़ूबसूरत = khubsurat.\n"
                              f"Spell each word:\n{numbered}", form(**lists), 500)
            with self.memory.lock:
                self.memory.db.executemany("INSERT OR REPLACE INTO sounds VALUES (?, ?, ?)",
                                           list(zip(some, answer["hindi"], answer["roman"])))
                self.memory.db.commit()

    def _with_roman(self, scene: dict, video: dict) -> dict:
        """Add the Roman Urdu version."""
        if video["language"] == "Urdu":
            self._learn(scene["say"], video)
        return {**scene, "roman": self._roman(scene["say"], video["language"])}

    # ---- Saving -----------------------------------------------------------------------------------

    def _save(self, video: dict) -> None:
        """Save the project in the database, then write its files."""
        with self.memory.lock:
            self.memory.db.execute("INSERT INTO videos VALUES (?, ?, ?, ?) ON CONFLICT(id) DO UPDATE SET "
                                   "status = excluded.status, data = excluded.data",
                                   (video["id"], video["status"], video["created"], json.dumps(video, ensure_ascii=False)))
            self.memory.db.commit()
        folder = self.folder / video["id"]
        folder.mkdir(parents=True, exist_ok=True)
        files = {"research.md": research_text(video) if video["research"] else None,
                 "script.json": json.dumps(video["scenes"], ensure_ascii=False, indent=1) if video["scenes"] else None,
                 "script.txt": script_text(video) if video["scenes"] else None,
                 "upload.txt": upload_text(video) if video["upload"] else None}
        for name, text in files.items():
            if text is None:
                (folder / name).unlink(missing_ok=True)  # From an older script of this project.
            else:
                (folder / name).write_text(text, encoding="utf-8")


def research_text(video: dict) -> str:
    """The research as a readable file."""
    found = video["research"]
    return "\n".join([
        f"# {video['topic']}", "", "## Angles",
        *(f"{i}. **{a['title']}**: {a['angle']}" for i, a in enumerate(found["angles"], 1)),
        "", "## Facts (copied from Wikipedia, CC BY-SA)", *(f"- {f['text']} ([{f['source']}]({f['link']}))" for f in found["facts"]),
        "", "## What people search on YouTube", *(f"- {s}" for s in found["searches"]),
        "", "## What people ask", *(f"- [{q['title']}]({q['link']})" for q in found["questions"]), ""])


def script_text(video: dict) -> str:
    """The script to read aloud. An Urdu script is in Urdu letters (for the AI voice) and in Roman Urdu."""
    lines = [video["angle"]["title"], ""]
    for number, scene in enumerate(video["scenes"], 1):
        lines += [f"Scene {number}: {scene['kind']}", f"SAY:  {scene['say']}"]
        if scene.get("roman"):
            lines.append(f"ROMAN: {scene['roman']}")
        lines += [f"SHOW: {scene['show']}", ""]
    return "\n".join(lines)


def upload_text(video: dict) -> str:
    """Everything to paste into YouTube Studio."""
    upload = video["upload"]
    return (f"TITLE\n{upload['title']}\n\nDESCRIPTION\n{upload['description']}\n\nTAGS\n{', '.join(upload['tags'])}\n\n"
            f"PINNED COMMENT\n{upload['comment']}\n")
