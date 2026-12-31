"""Laptop control: understands commands such as "notepad kholo" and does them after you allow it.

Only the actions listed here can ever run. JARVIS never runs a command that it made up.
"""

import ctypes
import os
import re
import webbrowser
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote_plus


@dataclass(frozen=True)
class Action:
    """One thing JARVIS can do, with what it says before, after, and on failure."""
    ask: str      # The question, e.g. "Should I open Notepad?"
    done: str     # Said after it worked.
    cancel: str   # Said when you say no.
    failed: str   # Said when it did not work.
    run: Callable[[], None] | None  # None: JARVIS cannot do this, and only says "ask".


# ---------- What can be opened ----------

def _vscode() -> str:
    """VS Code is usually installed for the user only, so look for it there first."""
    installed = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Microsoft VS Code" / "Code.exe"
    return str(installed) if installed.exists() else "code"


# Each line: the names you may say, then the name JARVIS says, then what Windows opens.
APPS = [
    (["notepad", "note pad", "نوٹ پیڈ"], "Notepad", "notepad.exe"),
    (["calculator", "calc", "کیلکولیٹر"], "Calculator", "calc.exe"),
    (["paint", "ms paint", "پینٹ"], "Paint", "mspaint.exe"),
    (["chrome", "google chrome", "کروم"], "Chrome", "chrome.exe"),
    (["edge", "microsoft edge", "ایج"], "Edge", "msedge.exe"),
    (["vs code", "vscode", "visual studio code"], "VS Code", _vscode),
    (["file explorer", "explorer", "files", "my computer", "this pc"], "File Explorer", "explorer.exe"),
    (["settings", "windows settings", "سیٹنگز"], "Settings", "ms-settings:"),
    (["task manager"], "Task Manager", "taskmgr.exe"),
    (["camera", "کیمرہ"], "Camera", "microsoft.windows.camera:"),
]
FOLDERS = [
    (["downloads", "download", "downloads folder", "ڈاؤن لوڈز"], "Downloads", "shell:Downloads"),
    (["documents", "document", "my documents"], "Documents", "shell:Personal"),
    (["desktop"], "Desktop", "shell:Desktop"),
    (["pictures", "photos", "pictures folder"], "Pictures", "shell:My Pictures"),
    (["music", "music folder"], "Music", "shell:My Music"),
    (["videos", "videos folder"], "Videos", "shell:My Video"),
]
WEBSITES = [
    (["youtube", "یوٹیوب"], "YouTube", "https://www.youtube.com"),
    (["google", "گوگل"], "Google", "https://www.google.com"),
    (["gmail", "email", "mail"], "Gmail", "https://mail.google.com"),
    (["github"], "GitHub", "https://github.com"),
    (["whatsapp", "whatsapp web", "واٹس ایپ"], "WhatsApp Web", "https://web.whatsapp.com"),
    (["facebook"], "Facebook", "https://www.facebook.com"),
    (["linkedin"], "LinkedIn", "https://www.linkedin.com"),
]
SEARCH = {"google": ("Google", "https://www.google.com/search?q="),
          "youtube": ("YouTube", "https://www.youtube.com/results?search_query=")}
DOMAIN = re.compile(r"^(?:https?://)?((?:[a-z0-9-]+\.)+[a-z]{2,})(/\S*)?$")


def _start(thing: str | Callable[[], str]) -> Callable[[], None]:
    """Make the function that asks Windows to open a program, folder or settings page."""
    return lambda: os.startfile(thing() if callable(thing) else thing)


def _browse(url: str) -> Callable[[], None]:
    """Make the function that opens a web address in the default browser."""
    def run() -> None:
        if not webbrowser.open(url):
            raise OSError("no browser")
    return run


def _press(key: int, times: int) -> Callable[[], None]:
    """Make the function that presses a keyboard key, such as the volume keys."""
    def run() -> None:
        for _ in range(times):
            ctypes.windll.user32.keybd_event(key, 0, 0, 0)  # Press
            ctypes.windll.user32.keybd_event(key, 0, 2, 0)  # Release
    return run


def _lock() -> None:
    if not ctypes.windll.user32.LockWorkStation():
        raise OSError("lock failed")


VOLUME_UP, VOLUME_DOWN, VOLUME_MUTE = 0xAF, 0xAE, 0xAD  # Windows key codes. One step = 2%.


# ---------- Understanding the message ----------

FILLER = re.compile(r"^(?:(?:hey |ok |okay )?jarvis|please|zara|plz|can you|could you|will you|kya tum|kya aap|"
                    r"mujhe|mere liye|for me|please|jarvis|na|ji)\s+|\s+(?:please|plz|jarvis|na|for me|zara|ji)$")
PUNCTUATION = re.compile(r"[,!?؟۔،:;\"']|\.(?=\s|$)")  # A dot inside "google.com" stays.
URDU_LETTERS = re.compile(r"[؀-ۿ]")
# Words that show a command is in Roman Urdu, so JARVIS answers in Roman Urdu.
ROMAN_URDU = {"karo", "kar", "kardo", "do", "dein", "den", "kholo", "khol", "chalao", "chala", "par", "pe", "per",
              "awaaz", "awaz", "aawaz", "aawaaz", "barha", "barhao", "ko", "thori", "thora", "zara", "mujhe", "mere",
              "liye", "lagao", "laga", "dhoondo", "dhoond", "band", "kam", "sakte", "sakti", "mein", "ghatao"}
QUESTION = re.compile(r"^(?:how|what|why|when|where|which|who|kaise|kyun|kyon|kab|kahan|kaun|kaunsa)\b"
                      r"|\b(?:kaise|how to|how do)\b")

OPEN_EN = re.compile(r"^(?:open|launch|start|run|show)\s+(?:up\s+)?(?:the\s+|my\s+)?(?P<t>.+?)$")
OPEN_UR = re.compile(r"^(?P<t>.+?)\s+(?:ko\s+)?(?:khol|kholo|khol do|khol dein|khol den|khol dain|kholiye|kholna|"
                     r"khol sakte ho|khol sakti ho|khol sakte hain|chalao|chala do|chala dein|chalaiye|start karo|start kar do|start kardo|open karo|"
                     r"open kar do|open kardo|open kar dein|launch karo|launch kar do)$")
OPEN_URDU = re.compile(r"^(?P<t>.+?)\s+(?:کو\s+)?(?:کھولو|کھول دو|کھول دیں|کھولیں|چلاؤ|چلا دو|چلا دیں|"
                       r"اوپن کرو|اوپن کر دو|اوپن کریں|سٹارٹ کرو)$")
KIND_WORDS = re.compile(r"\s+(?:app|application|program|folder|website|site|page)$")

SEARCH_EN = re.compile(r"^(?:search|google|look up|find)\s+(?:for\s+)?(?P<q>.+?)(?:\s+on\s+(?P<site>google|youtube))?$")
PLAY_EN = re.compile(r"^play\s+(?P<q>.+?)\s+on\s+(?P<site>youtube)$")
SEARCH_UR = re.compile(r"^(?:(?P<site>google|youtube)\s+(?:par|pe|per|mein|main)\s+)?(?P<q>.+?)\s+"
                       r"(?:search karo|search kar do|search kardo|search karein|search karen|dhoondo|dhoond do|"
                       r"talash karo)$")
PLAY_UR = re.compile(r"^(?P<site>youtube)\s+(?:par|pe|per)\s+(?P<q>.+?)\s+(?:chalao|lagao|chala do|laga do|play karo)$")

VOLUME_WORD = re.compile(r"\b(?:volume|sound|awaaz|awaz|aawaz|aawaaz)\b|آواز|والیوم")
UP = re.compile(r"\b(?:up|increase|louder|raise|barhao|barha|barha do|barhaao|tez|ooncha|oonchi|zyada|ziada)\b|بڑھا|تیز|زیادہ")
DOWN = re.compile(r"\b(?:down|decrease|lower|quieter|reduce|kam|ghatao|ghata|halka|halki|dheema|dheemi)\b|کم|گھٹا|ہلکی")
MUTE = re.compile(r"\b(?:mute|unmute|band|off|khatam|silent)\b|بند|میوٹ")
LOCK = re.compile(r"^(?:lock\s+(?:the\s+|my\s+)?(?:screen|laptop|computer|pc|system)|"
                  r"(?:screen|laptop|computer|pc|system)\s+(?:ko\s+)?lock\s*(?:karo|kar do|kardo|kar dein)?|"
                  r"lock\s+(?:karo|kar do|kardo)|(?:سکرین|لیپ ٹاپ)\s+(?:کو\s+)?لاک\s*(?:کرو|کر دو|کریں)?)$")


def clean(message: str) -> str:
    """Lowercase, no punctuation, and without polite words, so the patterns stay simple."""
    text = " ".join(PUNCTUATION.sub(" ", message.lower()).split())
    while True:
        shorter = FILLER.sub("", text).strip()
        if shorter == text:
            return text
        text = shorter


def _find(name: str, table: list) -> tuple[str, object] | None:
    for spoken, shown, thing in table:
        if name in spoken:
            return shown, thing
    return None


def _say(urdu: bool, english: str, roman_urdu: str) -> str:
    return roman_urdu if urdu else english


def _action(urdu: bool, ask: tuple[str, str], done: tuple[str, str], run: Callable[[], None]) -> Action:
    """Build an Action whose sentences are in the language of the command."""
    return Action(
        ask=_say(urdu, f"Should I {ask[0]}? Say yes or no.", f"Kya main {ask[1]}? Haan ya na kahein."),
        done=_say(urdu, done[0], done[1]),
        cancel=_say(urdu, "Okay, I did not do it.", "Theek hai, main ne nahi kiya."),
        failed=_say(urdu, "Sorry, that did not work on this laptop.", "Maazrat, ye is laptop par nahi ho saka."),
        run=run,
    )


def find_action(message: str) -> Action | None:
    """Return the laptop action this message asks for, or None for a normal question."""
    text = clean(message)
    if not text or len(text.split()) > 12 or QUESTION.search(text):
        return None
    urdu = bool(URDU_LETTERS.search(text) or ROMAN_URDU & set(text.split()))

    if LOCK.match(text):
        return _action(urdu, ("lock the laptop", "laptop lock kar doon"),
                       ("Locking the laptop.", "Laptop lock kar raha hoon."), _lock)

    if VOLUME_WORD.search(text) or text in ("mute", "mute karo", "mute kar do", "unmute"):
        if MUTE.search(text):
            return _action(urdu, ("mute or unmute the sound", "awaaz band ya chalu kar doon"),
                           ("Done.", "Ho gaya."), _press(VOLUME_MUTE, 1))
        if UP.search(text):
            return _action(urdu, ("turn the volume up", "awaaz barha doon"),
                           ("Turned the volume up.", "Awaaz barha di."), _press(VOLUME_UP, 5))
        if DOWN.search(text):
            return _action(urdu, ("turn the volume down", "awaaz kam kar doon"),
                           ("Turned the volume down.", "Awaaz kam kar di."), _press(VOLUME_DOWN, 5))

    opened = OPEN_EN.match(text) or OPEN_UR.match(text) or OPEN_URDU.match(text)
    name = KIND_WORDS.sub("", opened["t"]).strip() if opened else ""
    for table, browse in ((APPS, False), (FOLDERS, False), (WEBSITES, True)):
        found = opened and _find(name, table)
        if found:
            shown, thing = found
            run = _browse(thing) if browse else _start(thing)
            return _action(urdu, (f"open {shown}", f"{shown} khol doon"),
                           (f"Opened {shown}.", f"{shown} khol diya."), run)
    domain = opened and DOMAIN.match(name)
    if domain:
        address = "https://" + domain[1] + (domain[2] or "")
        return _action(urdu, (f"open {domain[1]}", f"{domain[1]} khol doon"),
                       (f"Opened {domain[1]}.", f"{domain[1]} khol diya."), _browse(address))

    search = SEARCH_EN.match(text) or PLAY_EN.match(text) or SEARCH_UR.match(text) or PLAY_UR.match(text)
    if search:
        site, address = SEARCH[search["site"] or "google"]
        query = search["q"]
        return _action(urdu, (f'search {site} for "{query}"', f'{site} par "{query}" search kar doon'),
                       (f"Searching {site}.", f"{site} par search kar diya."),
                       _browse(address + quote_plus(query)))

    if not opened:
        return None
    known = ", ".join(shown for _, shown, _ in APPS + FOLDERS + WEBSITES)
    return Action(ask=_say(urdu, f'I cannot open "{name}" yet. I can open: {known}, and websites.',
                           f'Main abhi "{name}" nahi khol sakta. Main ye khol sakta hoon: {known}, aur websites.'),
                  done="", cancel="", failed="", run=None)


YES = {"yes", "yeah", "yep", "yup", "ok", "okay", "sure", "allow", "do it", "go ahead", "yes please", "yes do it",
       "haan", "han", "ha", "haa", "haan ji", "ji haan", "jee haan", "ji han", "ji", "jee", "haan karo", "kar do",
       "kardo", "haan kar do", "theek hai", "thik hai", "bilkul", "zaroor", "ہاں", "جی", "جی ہاں", "ہاں جی",
       "ٹھیک ہے", "کر دو", "بالکل", "ضرور"}
NO = {"no", "nope", "nah", "cancel", "stop", "deny", "dont", "don't", "do not", "no thanks", "nahi", "nahin",
      "nai", "na", "nahi karo", "mat karo", "rehne do", "rehnay do", "cancel karo", "نہیں", "نا", "مت کرو",
      "رہنے دو", "نہ"}


def yes_or_no(message: str) -> bool | None:
    """True for "yes", False for "no", None for anything else."""
    text = " ".join(PUNCTUATION.sub(" ", message.lower()).split())
    text = re.sub(r"^(?:jarvis\s+)|(?:\s+jarvis)$", "", text)
    if text in YES:
        return True
    if text in NO:
        return False
    return None
