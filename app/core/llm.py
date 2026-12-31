"""The brain: sends messages to the local AI model and remembers the conversation."""

import json
import re
import sqlite3
import time
from collections.abc import Callable, Iterator

import httpx

from app.config.prompts import JARVIS_SYSTEM_PROMPT
from app.config.settings import (APPROVAL_SECONDS, HISTORY_LIMIT, HISTORY_STEP, INTERVIEW_MINUTES,
                                 MAX_ANSWER_TOKENS, TEMPERATURE)
from app.core import interview
from app.core.actions import Action, find_action, yes_or_no
from app.core.memory import (ASKING, Memory, PrivateError, asks_own_fact, fact_to_remember, is_private, is_unknown_fact,
                             split_notes, worth_remembering)
from app.core.roman_urdu import is_roman_urdu
from app.core.studio import Studio

URDU_LETTERS = re.compile(r"[؀-ۿ]")
# A question about you, like "Mere behen ka naam kya hai?". The model gets HONEST with it, right before the
# question, because it likes to invent names. A rule at the top of the instructions was not enough.
MINE = re.compile(r"\b(?:my|mera|meri|mere)\b|میر[ایے]", re.I)
HONEST = ("(If this asks for a fact about me that is not in my notes or in our conversation, do not guess and do "
          "not invent a name, date or number. Only say that you do not know it yet: \"Ye mujhe abhi maloom nahi.\")")
PRIVATE_REPLY = ("Main passwords, bank details aur ID numbers kabhi yaad nahi rakhta. Ye baat save nahi hui.",
                 "I never keep passwords, bank details or ID numbers, so I did not save that.")
# Saved in the conversation instead of a message that holds private details.
HIDDEN = "[A message with private details. JARVIS did not save it.]"


def in_urdu(text: str) -> bool:
    """True for Urdu letters or Roman Urdu, so JARVIS answers in the same language."""
    return bool(URDU_LETTERS.search(text)) or is_roman_urdu(text)


class BrainError(Exception):
    """The AI model could not answer. The message is safe to show to the user."""


class JarvisBrain:
    def __init__(self, client: httpx.Client, memory: Memory,
                 find_action: Callable[[str], Action | None] = find_action, studio: Studio | None = None):
        """find_action is only replaced by the tests, so they never open real programs.
        studio makes videos. Without it (in the terminal) JARVIS only talks."""
        self.studio = studio
        self.client = client
        self.memory = memory
        self.find_action = find_action
        self.history: list[dict[str, str]] = memory.load_history()
        self.waiting: tuple[Action, float] | None = None  # What waits for your yes or no, and since when.
        self.interview: tuple[int, float] | None = None  # The interview question being asked, and since when.

    def chat(self, user_message: str) -> Iterator[str]:
        """Yield the answer piece by piece, then remember the exchange."""
        # A message with a password or ID number is never written into the saved conversation.
        question = {"role": "user", "content": HIDDEN if is_private(user_message) else user_message}
        reply = self._interview(user_message)
        if reply is None:
            reply = self._laptop(user_message)
        if reply is None:
            reply = self._remember_this(user_message)
        if reply is None:
            reply = self._not_known(user_message)
        if reply is not None:
            yield reply
            self._remember(question, reply)
            return

        # "Mera naam Ali hai": after the answer JARVIS asks "Kya isay yaad rakh loon?". It is set before the
        # answer starts, so the page already knows that it should show Yes and No.
        offer = worth_remembering(user_message)
        if offer and offer.casefold() in {fact["text"].casefold() for fact in self.memory.facts}:
            offer = None
        if offer:
            self.waiting = (self._offer(offer, in_urdu(user_message)), time.monotonic())

        # The notes go with the new message, not with the instructions at the top. The top then never
        # changes, so the engine can reuse its work on it and on the earlier messages.
        notes = self.memory.notes_for(user_message)
        asked = {"role": "user", "content": user_message}
        if notes:
            lines = "\n".join(f"- {note}" for note in notes)
            asked["content"] = f"(From my memory, use it only when it helps:\n{lines})\n\n{user_message}"
        # Your own name or age is known here (else _not_known answered), so the warning would only confuse.
        if MINE.search(user_message) and ASKING.search(user_message) and not asks_own_fact(user_message):
            asked["content"] = f"{HONEST}\n\n{asked['content']}"
        messages = [{"role": "system", "content": JARVIS_SYSTEM_PROMPT}, *self._recent(), asked]
        answer = ""
        try:
            for text in self._ask(messages):
                answer += text
                yield text
        except httpx.HTTPError as error:
            self.waiting = None
            raise BrainError("The AI engine is not answering. Restart JARVIS.") from error
        if self.waiting:
            ask = "\n\n" + self.waiting[0].ask
            answer += ask
            yield ask

        # Saved only after a complete answer, so a failure never leaves half a conversation.
        self._remember(question, answer)

    def warm_up(self) -> None:
        """Let the engine read the instructions and the last conversation once, so the first answer comes sooner."""
        messages = [{"role": "system", "content": JARVIS_SYSTEM_PROMPT}, *self._recent(), {"role": "user", "content": "Hi"}]
        try:
            self.client.post("/v1/chat/completions", json={"messages": messages, "max_tokens": 1})
        except httpx.HTTPError:
            pass  # Only the first answer is slower then.

    def clear(self) -> None:
        """Forget the current conversation. The remembered facts stay."""
        self.history.clear()
        self.waiting = None
        self.interview = None
        self.memory.save_history(self.history)

    def stop_interview(self) -> None:
        """End the interview. The next "interview shuru karo" goes on from the same question."""
        self.interview = None

    def _interview(self, message: str) -> str | None:
        """The intro interview. Returns what JARVIS says, or None when no interview is going on."""
        if self.interview and time.monotonic() - self.interview[1] > INTERVIEW_MINUTES * 60:
            self.interview = None  # You left it a long time ago, so this message is not an answer.
        if self.interview is None:
            if not interview.wants_interview(message):
                return None
            self.waiting = None
            number = int(self.memory.get_state("interview", "0"))
            if number >= len(interview.QUESTIONS):
                number = 0
            self.interview = (number, time.monotonic())
            start = ("Theek hai, intro interview shuru karte hain. Sawal chhorna ho to \"agla\" kahein, "
                     "rukna ho to \"bas\". " if number == 0 else "Theek hai, wahin se aage chalte hain. ")
            return start + interview.question(number)

        self.waiting = None
        number = self.interview[0]
        if interview.is_stop(message):
            self.interview = None
            return "Theek hai, interview yahin rok diya. Baad mein \"interview shuru karo\" kahein to yahin se aage chalega."
        if interview.is_skip(message):
            said = "Theek hai, agla sawal. "
        elif is_private(message):
            self.interview = (number, time.monotonic())
            return f"{PRIVATE_REPLY[0]} {interview.question(number)}"
        else:
            category, name, _ = interview.QUESTIONS[number]
            for note in split_notes(f"{name}: {message}"):
                self.memory.add_fact(note, category)
            said = "Yaad kar liya. "
        number += 1
        self.memory.set_state("interview", str(number))
        if number >= len(interview.QUESTIONS):
            self.interview = None
            return f"{said}Shukriya, interview mukammal! Saare jawab Memory page par hain. Wahan dekh aur badal sakte hain."
        self.interview = (number, time.monotonic())
        return said + interview.question(number)

    def _remember_this(self, message: str) -> str | None:
        """ "Yaad rakho ke ..." or "Remember that ...": save it at once, without asking the AI model."""
        fact = fact_to_remember(message)
        if not fact:
            return None
        urdu = in_urdu(message)
        try:
            self.memory.add_fact(fact)
        except PrivateError:
            return PRIVATE_REPLY[0 if urdu else 1]
        return f"Theek hai, yaad rakh liya: {fact}" if urdu else f"Okay, I will remember that: {fact}"

    def _not_known(self, message: str) -> str | None:
        """ "Mere behen ka naam kya hai?" when you never mentioned a sister: say so, without asking the AI model."""
        said = [fact["text"] for fact in self.memory.facts]
        said += [m["content"] for m in self.history if m["role"] == "user" and not ASKING.search(m["content"])]
        if not is_unknown_fact(message, "\n".join(said)):
            return None
        if in_urdu(message):
            return "Ye mujhe abhi maloom nahi. Aap bata dein to main yaad rakh sakta hoon."
        return "I do not know that yet. If you tell me, I can remember it."

    def _offer(self, note: str, urdu: bool) -> Action:
        """The question "Kya isay yaad rakh loon?", which saves the note after your yes."""
        def save() -> None:
            try:
                self.memory.add_fact(note)
            except (sqlite3.Error, PrivateError) as error:
                raise OSError("Could not save the note.") from error

        if urdu:
            return Action(ask=f'Kya isay yaad rakh loon: "{note}"?', done="Theek hai, yaad rakh liya.",
                          cancel="Theek hai, yaad nahi rakha.", failed="Maazrat, ye save nahi ho saka.", run=save)
        return Action(ask=f'Should I remember this: "{note}"?', done="Okay, I will remember that.",
                      cancel="Okay, I will not remember it.", failed="Sorry, I could not save that.", run=save)

    def _laptop(self, message: str) -> str | None:
        """Laptop control. Returns what JARVIS says, or None when the message is a normal question.

        An action never runs at once: JARVIS first asks, and runs it only after your "yes".
        """
        waiting, self.waiting = self.waiting, None  # Any new message ends the old question.
        answer = yes_or_no(message)
        if waiting and answer is not None:
            action, asked = waiting
            if time.monotonic() - asked > APPROVAL_SECONDS:
                return "That was too long ago, so I did nothing. Please ask again."
            if not answer:
                return action.cancel
            try:
                action.run()
            except OSError:
                return action.failed
            return action.done
        action = self.find_action(message)
        if action is None and self.studio:
            action = self.studio.request(message)
        if action is None:
            return None
        if action.run:
            self.waiting = (action, time.monotonic())
        return action.ask

    def _recent(self) -> list[dict[str, str]]:
        """The recent messages for the model. The start only moves every HISTORY_STEP messages, so the
        beginning of what the engine reads stays the same and it does not have to read it again."""
        start = max(0, len(self.history) - HISTORY_LIMIT)
        return self.history[start - start % HISTORY_STEP:]

    def _remember(self, question: dict[str, str], answer: str) -> None:
        """Add the question and the answer to the conversation, and save it."""
        self.history += [question, {"role": "assistant", "content": answer}]
        self.memory.save_history(self.history)

    def _ask(self, messages: list[dict[str, str]]) -> Iterator[str]:
        """Send the messages to the engine and yield each piece of text it writes."""
        request = {"messages": messages, "stream": True, "max_tokens": MAX_ANSWER_TOKENS,
                   "temperature": TEMPERATURE}
        with self.client.stream("POST", "/v1/chat/completions", json=request) as response:
            if response.status_code == 400:
                raise BrainError("This conversation is too long. Start a new one.")
            response.raise_for_status()
            # Every line looks like:  data: {"choices": [{"delta": {"content": "Hi"}}]}
            for line in response.iter_lines():
                if not line.startswith("data: {"):
                    continue
                choices = json.loads(line.removeprefix("data: ")).get("choices")
                text = choices and choices[0]["delta"].get("content")
                if text:
                    yield text
