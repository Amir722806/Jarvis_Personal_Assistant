"""JARVIS's permanent memory: notes about you in 4 categories, your knowledge files, and the conversation.

The notes are in the SQLite database data/jarvis.db. The last conversation is in data/history.json.
Before every answer JARVIS picks only the notes that fit the question, so the AI model stays fast.
"""

import json
import math
import re
import secrets
import sqlite3
import threading
import zipfile
from datetime import date
from pathlib import Path

from app.config.settings import (ABOUT_ME_CHARS, BACKUPS_KEPT, FILE_NOTE_CHARS, KNOWLEDGE_TYPES, MAX_FACTS,
                                 NOTES_CHARS, SAVED_MESSAGES)

# The 4 categories of the plan. The key is saved in the database, the name is shown on the Memory page.
CATEGORIES = {"life": "Meri life", "channel": "Mera channel", "work": "Kaam ka record", "knowledge": "Knowledge"}
# How each category is named for the AI model.
LABELS = {"life": "about me", "channel": "my channel", "work": "work done", "knowledge": "my notes"}

# Ways to say "remember this". The (?P<fact>...) part is the thing to remember.
REMEMBER = [
    re.compile(r"^(?:please\s+)?remember\s+(?:that\s+)?(?P<fact>.+)$", re.I),
    re.compile(r"^(?:ye\s+|yeh\s+)?yaad\s+rakh(?:o|na|ein|en|iye|ie)\s+(?:ke\s+|ki\s+|k\s+)?(?P<fact>.+)$", re.I),
    re.compile(r"^(?P<fact>.+?)[\s,]+(?:ye\s+|yeh\s+)?yaad\s+rakh(?:o|na|ein|en|iye|ie)$", re.I),
    re.compile(r"^(?:یہ\s+)?یاد\s+رکھ(?:و|نا|یں|یے)\s+(?:کہ\s+)?(?P<fact>.+)$"),
    re.compile(r"^(?P<fact>.+?)[\s،]+(?:یہ\s+)?یاد\s+رکھ(?:و|نا|یں|یے)$"),
]

# Passwords, bank details and ID numbers are never saved (the plan's privacy rule).
PRIVATE = re.compile(r"pass\s?word|passcode|\bpin\s?(?:code|number|no)?\s*(?:is|hai|:)|\botp\b|\bcvv\b|\biban\b|"
                     r"bank\s+(?:account|detail|details|login)|account\s+(?:no|number)|(?:card|cnic|passport)\s*"
                     r"(?:no|number|num)?\s*(?:is|hai|:|\d)|credit\s+card|debit\s+card|\bcnic\b|"
                     r"پاس\s?ورڈ|بینک\s+اکاؤنٹ|شناختی\s+کارڈ|\d(?:[\s-]?\d){11,}", re.I)
# Words that show a note is about the channel and not about your life.
CHANNEL = re.compile(r"channel|youtube|video|subscrib|audience|thumbnail|script|upload|چینل|ویڈیو", re.I)

# Sentences about yourself. JARVIS then asks "Kya isay yaad rakh loon?".
ABOUT_YOU = re.compile(
    r"^(?:my\s+(?:name|age|city|home|goal|goals|dream|job|work|studies|study|routine|channel|favou?rite|hobby|"
    r"hobbies|family|birthday|plan)\b|i\s*(?:am|'m)\s+(?:from|studying|learning|working)\b|i\s+(?:live|study|"
    r"work|wake|like|love|hate|prefer|never|always|usually|want\s+to\s+become)\b|i\s+don'?t\s+like\b|"
    r"mera\s+(?:naam|goal|channel|ghar|shehar|sheher|kaam|plan|khwab|routine|birthday)\b|"
    r"meri\s+(?:umar|age|parhai|study|job|routine|family)\b|mere\s+(?:goals|ghar)\b|"
    r"main\s+.{0,40}\b(?:rehta|rehti|parhta|parhti|chahta|chahti|uthta|uthti)\s+(?:hoon|hun|hu)\b|"
    r"mujhe\s+.{0,40}\bpasand\s+(?:hai|hain|nahi)|"
    r"میرا\s+نام|میری\s+عمر|میں\s+.{0,40}(?:رہتا|رہتی|پڑھتا|پڑھتی)\s+ہوں|مجھے\s+.{0,40}پسند)", re.I)
ASKING = re.compile(r"\?|؟|\b(?:kya|kia|kaun|kon|kab|kahan|kaise|kyun|what|who|when|where|how|why)\b|کیا|کون|کب|کیسے")

WORD = re.compile(r"\w{3,}")
# Common words that say nothing about the topic, so they never make a note "relevant".
COMMON = {"the", "and", "you", "your", "are", "for", "what", "how", "this", "that", "with", "have", "can",
          "hai", "hain", "kya", "aur", "main", "mein", "mujhe", "mera", "meri", "mere", "aap", "kar", "karo",
          "kaise", "liye", "nahi", "yeh", "woh", "tha", "thi", "bhi", "koi", "kuch", "hoon", "about", "tell",
          "know", "should", "would", "batao", "bataw", "jarvis", "please", "kyun", "kab", "kahan", "kis", "wala"}
# Questions about yourself get your notes, not only the ones that share words with the question.
ABOUT_ME = re.compile(r"about me|know me|who am i|my name|mere bare|mere baare|mera bare|mera naam|kya jaant|"
                      r"kya jant|main kaun|میرے بارے|میرا نام|میں کون", re.I)


# People and facts about you that the AI model likes to invent. Each line: all the ways to say one thing.
MY = r"(?:\bmy|\bmer[aie]|میر[ایے])\s+"
FACT = r"(?:name|naam|age|umar|umr|birthday|salgirah|نام|عمر|سالگرہ)\b"
PEOPLE = [r"sisters?|behe?n|بہن", r"brothers?|bhai|بھائی", r"mother|mom|ammi|maa|walida|والدہ|امی|ماں",
          r"father|dad|abbu|abu|baap|walid|والد|ابو", r"wife|biwi|بیوی", r"husband|shohar|شوہر",
          r"son|beta|bete|بیٹ[اے]", r"daughter|beti|بیٹی", r"friends?|dost|دوست", r"teachers?|ustad|استاد",
          r"dogs?|kutt[aey]|کت[اے]", r"cats?|billi|بلی"]
ME = [r"name|naam|نام", r"birthday|salgirah|born|paida|سالگرہ|پیدا", r"age|umar|umr|years\s+old|saal\s+k[aie]|عمر"]

CHANNEL_NAME = re.compile(r"(?:channel|چینل)(?:['’]s|\s+k[aie]|\s+ک[اےی])?\s+(?:name|naam|نام)\b", re.I)
ADVICE = re.compile(r"\bshould\b|\bsuggest|\brakh|\bchah|\bidea|رکھ|چاہ", re.I)  # "What should I name it?"


class PrivateError(ValueError):
    """The text holds a password, bank detail or ID number, so it is not saved."""


def split_notes(text: str, size: int = 300) -> list[str]:
    """Cut a long text into notes of at most `size` letters, at the ends of lines and sentences."""
    pieces = re.split(r"\n+|(?<=[.!?۔؟])\s+", text)
    notes, current = [], ""
    for piece in (" ".join(p.split()) for p in pieces):
        if not piece:
            continue
        if current and len(current) + 1 + len(piece) > size:
            notes.append(current)
            current = ""
        current = f"{current} {piece}".strip()
        while len(current) > size:  # One very long sentence: cut it at a space.
            cut = current.rfind(" ", 0, size)
            cut = cut if cut > 0 else size
            notes.append(current[:cut])
            current = current[cut:].strip()
    if current:
        notes.append(current)
    return notes


def fact_to_remember(message: str) -> str | None:
    """If the message asks JARVIS to remember something, return that thing."""
    message = message.strip().rstrip(".!?۔؟ ")
    for pattern in REMEMBER:
        match = pattern.match(message)
        if match:
            fact = match["fact"].strip(" ,:،")[:300]
            return fact[:1].upper() + fact[1:] or None
    return None


def worth_remembering(message: str) -> str | None:
    """A sentence about yourself ("Mera naam Ali hai") that JARVIS may offer to remember."""
    text = " ".join(message.split()).rstrip(".!۔ ")
    if len(text) > 200 or ASKING.search(text) or PRIVATE.search(text) or not ABOUT_YOU.match(text):
        return None
    return text[:1].upper() + text[1:]


def is_private(text: str) -> bool:
    """True when the text holds a password, a bank detail or an ID number."""
    return bool(PRIVATE.search(text))


def is_unknown_fact(question: str, known: str) -> bool:
    """True for "Mere behen ka naam kya hai?" when `known` (your notes and messages) never mentions a sister.
    Then JARVIS says that it does not know, because the AI model would invent a name."""
    if not ASKING.search(question):
        return False
    if CHANNEL_NAME.search(question) and re.search(MY, question, re.I) and not ADVICE.search(question):
        return not CHANNEL_NAME.search(known)
    for names in PEOPLE:
        if re.search(rf"{MY}(?:{names})(?:['’]s|\s+k[aie]|\s+ک[اےی])?\s+{FACT}", question, re.I):
            return not re.search(rf"\b(?:{names})\b", known, re.I)
    for names in ME:
        if re.search(rf"{MY}(?:{names})\b", question, re.I):
            return not re.search(rf"\b(?:{names})\b", known, re.I)
    return False


def asks_own_fact(question: str) -> bool:
    """True for a question about your own name, birthday or age."""
    return any(re.search(rf"{MY}(?:{names})\b", question, re.I) for names in ME)


def guess_category(text: str) -> str:
    """Notes about the channel go to "channel", everything else to "life"."""
    return "channel" if CHANNEL.search(text) else "life"


def stem(word: str) -> str:
    """A short form of a word, so "goals" finds "goal" and "channels" finds "channel"."""
    word = word.lower()
    if len(word) > 4 and word.endswith("s"):
        word = word[:-1]
    return word[:7]


def words_of(text: str) -> set[str]:
    """The words of a text that can make a note relevant."""
    return {stem(word) for word in WORD.findall(text) if word.lower() not in COMMON}


def read_file(file: Path) -> str:
    """The text of a knowledge file: .txt, .md, .pdf or .docx."""
    kind = file.suffix.lower()
    if kind in (".txt", ".md"):
        return file.read_text(encoding="utf-8", errors="replace")
    if kind == ".pdf":
        from pypdf import PdfReader  # Loaded only when a PDF is read.
        return "\n".join(page.extract_text() or "" for page in PdfReader(file).pages)
    if kind == ".docx":  # A .docx file is a zip with the text in word/document.xml.
        with zipfile.ZipFile(file) as archive:
            xml = archive.read("word/document.xml").decode("utf-8")
        xml = re.sub(r"</w:p>", "\n", xml)
        return re.sub(r"<[^>]+>", "", xml).replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">")
    return ""


class Memory:
    def __init__(self, folder: Path):
        self.folder = folder
        self.knowledge_folder = folder / "knowledge"
        self.lock = threading.Lock()  # The browser and the brain may use the database at the same moment.
        self._index: list[tuple[str, str, str, set[str]]] | None = None  # Notes with their words, for search.
        folder.mkdir(parents=True, exist_ok=True)
        self.database = folder / "jarvis.db"
        try:
            self.db = sqlite3.connect(self.database, check_same_thread=False)
            self.db.executescript("""
                CREATE TABLE IF NOT EXISTS memories (
                    id TEXT PRIMARY KEY, category TEXT NOT NULL, text TEXT NOT NULL,
                    date TEXT NOT NULL, source TEXT NOT NULL DEFAULT '');
                CREATE TABLE IF NOT EXISTS files (name TEXT PRIMARY KEY, size INTEGER, changed REAL);
                CREATE TABLE IF NOT EXISTS state (key TEXT PRIMARY KEY, value TEXT);""")
            self.db.commit()
        except sqlite3.DatabaseError:
            raise SystemExit(f"{self.database} is damaged. Copy a file from data\\backups in its place.") from None
        self._move_old_facts()

    # ---- Your notes -------------------------------------------------------------------------------

    @property
    def facts(self) -> list[dict[str, str]]:
        """Every note you gave JARVIS, oldest first. Notes read from knowledge files are not in it."""
        with self.lock:
            rows = self.db.execute("SELECT id, text, date, category FROM memories WHERE source = '' "
                                   "ORDER BY rowid").fetchall()
        return [{"id": id_, "text": text, "date": day, "category": category} for id_, text, day, category in rows]

    def add_fact(self, text: str, category: str | None = None) -> dict[str, str]:
        """Save one note. A note that is already saved is not saved twice. Raises PrivateError for
        passwords, bank details and ID numbers."""
        text = " ".join(text.split())
        if is_private(text):
            raise PrivateError("JARVIS never saves passwords, bank details or ID numbers.")
        category = category if category in CATEGORIES else guess_category(text)
        with self.lock:
            same = self.db.execute("SELECT id, text, date, category FROM memories WHERE source = '' "
                                   "AND lower(text) = lower(?)", (text,)).fetchone()
            if same:
                return {"id": same[0], "text": same[1], "date": same[2], "category": same[3]}
            fact = {"id": secrets.token_hex(4), "text": text, "date": date.today().isoformat(), "category": category}
            self.db.execute("INSERT INTO memories (id, category, text, date) VALUES (?, ?, ?, ?)",
                            (fact["id"], category, text, fact["date"]))
            # Too many notes: the oldest go.
            self.db.execute("DELETE FROM memories WHERE source = '' AND rowid NOT IN (SELECT rowid FROM memories "
                            "WHERE source = '' ORDER BY rowid DESC LIMIT ?)", (MAX_FACTS,))
            self._changed()
            return fact

    def change_fact(self, fact_id: str, text: str, category: str) -> dict[str, str] | None:
        """Change the text or the category of a note. Returns None if there is no note with this id."""
        text = " ".join(text.split())
        if is_private(text):
            raise PrivateError("JARVIS never saves passwords, bank details or ID numbers.")
        if category not in CATEGORIES:
            raise ValueError(f"Unknown category: {category}")
        with self.lock:
            found = self.db.execute("UPDATE memories SET text = ?, category = ? WHERE id = ? AND source = ''",
                                    (text, category, fact_id)).rowcount
            self._changed()
            if not found:
                return None
            day = self.db.execute("SELECT date FROM memories WHERE id = ?", (fact_id,)).fetchone()[0]
        return {"id": fact_id, "text": text, "date": day, "category": category}

    def remove_fact(self, fact_id: str) -> bool:
        """Forget one note. Returns False if there was no note with this id."""
        with self.lock:
            found = self.db.execute("DELETE FROM memories WHERE id = ? AND source = ''", (fact_id,)).rowcount
            self._changed()
            return bool(found)

    def add_notes(self, text: str, category: str | None = None) -> dict[str, int]:
        """Save a long text (about you, your ideas, anything) as many notes. Returns how many are new,
        and how many were not saved because they hold a password, bank detail or ID number."""
        before, private = len(self.facts), 0
        for note in split_notes(text):
            try:
                self.add_fact(note, category)
            except PrivateError:
                private += 1
        return {"added": max(0, len(self.facts) - before), "private": private}

    # ---- Knowledge files --------------------------------------------------------------------------

    def knowledge_files(self) -> list[dict]:
        """The files JARVIS has read from the knowledge folder, and how many notes each gave."""
        with self.lock:
            rows = self.db.execute("SELECT f.name, count(m.id) FROM files f LEFT JOIN memories m ON m.source = f.name "
                                   "GROUP BY f.name ORDER BY f.name").fetchall()
        return [{"name": name, "notes": notes} for name, notes in rows]

    def read_knowledge(self) -> dict[str, list[str]]:
        """Read new and changed files in the knowledge folder, and forget files that were removed.
        Returns the names of the files that were read and of those that had no text or could not be read."""
        self.knowledge_folder.mkdir(parents=True, exist_ok=True)
        found = {file.relative_to(self.knowledge_folder).as_posix(): file
                 for file in sorted(self.knowledge_folder.rglob("*"))
                 if file.is_file() and file.suffix.lower() in KNOWLEDGE_TYPES}
        with self.lock:
            known = {name: (size, changed) for name, size, changed in self.db.execute("SELECT * FROM files")}
            for name in known.keys() - found.keys():
                self.db.execute("DELETE FROM memories WHERE source = ?", (name,))
                self.db.execute("DELETE FROM files WHERE name = ?", (name,))
            self._changed()
        read, unreadable = [], []
        for name, file in found.items():
            info = file.stat()
            if known.get(name) == (info.st_size, info.st_mtime):
                continue  # Not changed since last time.
            try:
                text = read_file(file)
            except Exception:  # A damaged or locked file must not stop the other files.
                text = ""
            notes = [note for note in split_notes(text, FILE_NOTE_CHARS) if not is_private(note)]
            with self.lock:
                self.db.execute("DELETE FROM memories WHERE source = ?", (name,))
                self.db.executemany("INSERT INTO memories (id, category, text, date, source) VALUES (?, ?, ?, ?, ?)",
                                    [(secrets.token_hex(6), "knowledge", note, date.today().isoformat(), name)
                                     for note in notes])
                self.db.execute("INSERT OR REPLACE INTO files VALUES (?, ?, ?)", (name, info.st_size, info.st_mtime))
                self._changed()
            (read if notes else unreadable).append(name)
        return {"read": read, "unreadable": unreadable}

    # ---- What goes with a question ----------------------------------------------------------------

    def notes_for(self, question: str) -> list[str]:
        """The notes that fit this question, each with its category, at most NOTES_CHARS letters.
        A question about yourself gets your newest notes about your life and channel."""
        with self.lock:
            if self._index is None:
                rows = self.db.execute("SELECT text, category, source FROM memories ORDER BY rowid").fetchall()
                self._index = [(text, category, source, words_of(text)) for text, category, source in rows]
            index = self._index
        if ABOUT_ME.search(question):
            mine = [i for i, (_, category, source, _) in enumerate(index) if not source and category != "knowledge"]
            return self._fit(index, reversed(mine), ABOUT_ME_CHARS)
        words = words_of(question)
        if not words:
            return []
        # A word found in few notes says more than a word found in many (like a search engine).
        seen = {word: sum(word in note_words for *_, note_words in index) for word in words}
        rarity = {word: math.log(1 + len(index) / count) for word, count in seen.items() if count}
        scored = [(sum(rarity.get(word, 0) for word in words & note_words), i)
                  for i, (*_, note_words) in enumerate(index)]
        best = [i for score, i in sorted(scored, key=lambda item: (-item[0], -item[1])) if score > 0]
        return self._fit(index, best, NOTES_CHARS)

    @staticmethod
    def _fit(index: list, order, limit: int) -> list[str]:
        """Take notes in this order until `limit` letters, then put them back in the order they were saved."""
        chosen, used = [], 0
        for i in order:
            text, category, source, _ = index[i]
            if used + len(text) > limit:
                break
            chosen.append(i)
            used += len(text)
        return [f"({LABELS[index[i][1]] if not index[i][2] else 'from my file ' + index[i][2]}) {index[i][0]}"
                for i in sorted(chosen)]

    # ---- Small saved values, like how far the interview got ---------------------------------------

    def get_state(self, key: str, default: str = "") -> str:
        with self.lock:
            row = self.db.execute("SELECT value FROM state WHERE key = ?", (key,)).fetchone()
        return row[0] if row else default

    def set_state(self, key: str, value: str) -> None:
        with self.lock:
            self.db.execute("INSERT OR REPLACE INTO state VALUES (?, ?)", (key, value))
            self.db.commit()

    # ---- Backup and the conversation --------------------------------------------------------------

    def backup(self) -> Path:
        """Copy the database to data/backups once a day. Only the newest BACKUPS_KEPT copies stay."""
        folder = self.folder / "backups"
        folder.mkdir(exist_ok=True)
        copy = folder / f"jarvis-{date.today().isoformat()}.db"
        if not copy.exists():
            target = sqlite3.connect(copy)
            with self.lock:
                self.db.backup(target)
            target.close()
        for old in sorted(folder.glob("jarvis-*.db"))[:-BACKUPS_KEPT]:
            old.unlink()
        return copy

    def load_history(self) -> list[dict[str, str]]:
        """The conversation that was going on when JARVIS last closed."""
        return self._load("history.json")

    def save_history(self, history: list[dict[str, str]]) -> None:
        """Save the latest messages of the conversation."""
        with self.lock:
            self._save("history.json", history[-SAVED_MESSAGES:])

    def _changed(self) -> None:
        """Save the change, and build the search list again next time."""
        self.db.commit()
        self._index = None

    def _move_old_facts(self) -> None:
        """Version 0.7 and older kept notes in facts.json. They move into the database once."""
        old = self.folder / "facts.json"
        if not old.exists():
            return
        facts = self._load("facts.json")
        with self.lock:
            self.db.executemany("INSERT OR IGNORE INTO memories (id, category, text, date) VALUES (?, ?, ?, ?)",
                                [(f["id"], guess_category(f["text"]), f["text"], f["date"]) for f in facts])
            self._changed()
        old.replace(self.folder / "facts.json.moved")

    def _load(self, name: str) -> list:
        """Read a JSON file. A file that does not exist yet means an empty list."""
        file = self.folder / name
        if not file.exists():
            return []
        try:
            return json.loads(file.read_text(encoding="utf-8"))
        except ValueError:
            raise SystemExit(f"{file} is damaged. Fix it or move it somewhere else.") from None

    def _save(self, name: str, data: list) -> None:
        """Write a JSON file safely: first a temporary file, then swap it in."""
        temporary = self.folder / f"{name}.tmp"
        temporary.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        temporary.replace(self.folder / name)
