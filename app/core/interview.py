"""The intro interview: JARVIS asks the 6 questions of the plan and saves each answer in your memory.

It works in a conversation by voice too: JARVIS asks, you answer, JARVIS asks the next question.
"""

import re

# (category, short name saved before the answer, question). The questions are from the plan.
QUESTIONS = [
    ("life", "Naam, sheher, parhai aur routine", "Aap ka naam, sheher, parhai aur roz ki routine kya hai?"),
    ("life", "Is saal ke 3 bare goals", "Is saal ke 3 bare goals kya hain?"),
    ("channel", "Channel ka topic aur audience", "Channel kis topic par hai, aur kis ke liye hai?"),
    ("channel", "Video ki zuban, lambai aur style", "Video ki zuban, lambai aur style kaisi ho?"),
    ("channel", "Colours, logo aur font", "Kaunse colours, logo aur font use karne hain?"),
    ("channel", "Video mein kabhi nahi", "Kaunsi baatein video mein kabhi nahi aani chahiyein?"),
]

START = re.compile(r"^(?:please\s+)?(?:start\s+|begin\s+|take\s+)?(?:my\s+|the\s+|an?\s+|mera\s+)?(?:intro\s+)?"
                   r"interview(?:\s+(?:shuru\s+karo|shuru\s+kro|shuru|lo|le\s+lo|start\s+karo|start|karo|kar\s+lo))?$"
                   r"|^(?:انٹرویو\s+(?:شروع\s+کرو|لو|لے\s+لو)|انٹرویو)$", re.I)
SKIP = re.compile(r"^(?:skip|next|pass|agla|agla sawal|chhoro|chhor do|chodo|pata nahi|maloom nahi|"
                  r"اگلا|چھوڑو|پتہ نہیں)$", re.I)
STOP = re.compile(r"^(?:bas|stop|end|khatam|khatam karo|ruk jao|ruko|cancel|baad mein|later|"
                  r"بس|ختم|رکو|بعد میں)$", re.I)


def plain(message: str) -> str:
    """The message in small letters without punctuation and "jarvis", to compare with the patterns."""
    text = " ".join(re.sub(r"[,.!?؟۔،]", " ", message.lower()).split())
    return re.sub(r"^(?:hey\s+|ok\s+)?jarvis\s+|\s+jarvis$", "", text)


def wants_interview(message: str) -> bool:
    return bool(START.match(plain(message)))


def is_skip(message: str) -> bool:
    return bool(SKIP.match(plain(message)))


def is_stop(message: str) -> bool:
    return bool(STOP.match(plain(message)))


def question(number: int) -> str:
    """The text JARVIS says for question `number` (counted from 0)."""
    return f"Sawal {number + 1} / {len(QUESTIONS)}: {QUESTIONS[number][2]}"
