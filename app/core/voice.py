"""JARVIS's ears (speech to text) and mouth (text to speech). Both run on this laptop."""

import io
import re
import threading
import wave

from app.config.settings import PIPER_DIR, VOICES, WHISPER_DIR
from app.core.roman_urdu import is_roman_urdu, to_urdu_letters

URDU_LETTERS = re.compile(r"[؀-ۿ]")
MARKDOWN = re.compile(r"[*#_`>|~]+")


class VoiceError(Exception):
    """The voice could not be understood or made. The message is safe to show to the user."""


def prepare_speech(text: str, context: str = "") -> tuple[str, str]:
    """Choose the voice language and the text it reads.

    Urdu letters and Roman Urdu get the Urdu voice. Roman Urdu is first written in Urdu
    letters, because the Urdu voice reads English letters with an English accent.
    context is the whole answer so far. JARVIS speaks one sentence at a time, and one short
    sentence alone ("Ji haan.") does not show its language, so the language comes from context.
    """
    whole = context or text
    if URDU_LETTERS.search(whole):
        return "ur", text
    if is_roman_urdu(whole):
        return "ur", to_urdu_letters(text)
    return "en", text


def clean_for_speech(text: str) -> str:
    """Remove the markdown signs that a voice would read out loud."""
    return " ".join(MARKDOWN.sub(" ", text).split())


def choose_language(probabilities: dict[str, float]) -> str:
    """Pick English or Urdu. Whisper often hears Urdu as Hindi, so Hindi counts as Urdu."""
    english = probabilities.get("en", 0)
    urdu = probabilities.get("ur", 0) + probabilities.get("hi", 0)
    return "en" if english >= urdu else "ur"


class Voice:
    def __init__(self):
        for file in (WHISPER_DIR / "model.bin", *(PIPER_DIR / name for name in VOICES.values())):
            if not file.exists():
                raise SystemExit(f"Missing file: {file}")
        # Imported here, so the tests and the terminal never have to load these big libraries.
        from faster_whisper import WhisperModel

        print("Loading the voice models...")
        self.ears = WhisperModel(str(WHISPER_DIR), device="cpu", compute_type="int8")
        self.mouths = {}  # Each voice is loaded the first time it speaks.
        self.lock = threading.Lock()  # One job at a time, so RAM use stays low.

    def decode(self, audio: bytes):
        """Open a recording from the browser: numbers from -1 to 1, 16000 per second."""
        from faster_whisper import decode_audio

        try:
            return decode_audio(io.BytesIO(audio))
        except Exception as error:  # The audio library raises many kinds of errors.
            raise VoiceError("The recording could not be read. Try again.") from error

    def listen(self, sound) -> str:
        """Turn an opened recording into text."""
        with self.lock:
            _, _, probabilities = self.ears.detect_language(sound)
            language = choose_language(dict(probabilities))
            # beam_size=1: Whisper keeps only its best guess. About twice as fast, almost as accurate.
            parts, _ = self.ears.transcribe(sound, language=language, vad_filter=True, beam_size=1)
            return " ".join(part.text.strip() for part in parts).strip()

    def speak(self, text: str, gender: str, context: str = "") -> bytes:
        """Turn text into a WAV sound file in a male or female voice."""
        text = clean_for_speech(text)
        if not text:
            raise VoiceError("There is nothing to say.")
        with self.lock:
            language, words = prepare_speech(text, clean_for_speech(context))
            mouth = self._mouth(VOICES[gender, language])
            sound = io.BytesIO()
            with wave.open(sound, "wb") as wav:
                mouth.synthesize_wav(words, wav)
            return sound.getvalue()

    def _mouth(self, name: str):
        """Load a Piper voice once and keep it for next time."""
        from piper_tts import PiperVoice

        if name not in self.mouths:
            self.mouths[name] = PiperVoice.load(PIPER_DIR / name)
        return self.mouths[name]
