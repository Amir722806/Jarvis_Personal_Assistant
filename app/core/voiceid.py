"""Voice ID: JARVIS learns your voice from a few recordings, and then ignores other voices.

A speaker model turns a recording into 256 numbers (a "voiceprint") that describe how the voice
sounds, not what it says. Two recordings of the same person give similar numbers.
It is not a lock: a very similar voice or a recording of you may still pass.
"""

import json
import threading
from pathlib import Path

import numpy

from app.config.settings import VOICEID_MODEL, VOICEID_THRESHOLD
from app.core.voice import VoiceError

LEARN_SECONDS = 1.0  # A recording to learn from needs at least this much speech.
CHECK_SECONDS = 0.4  # A check needs less: "Hey JARVIS" alone is only about half a second.


def only_speech(sound: numpy.ndarray) -> numpy.ndarray:
    """Keep the loud parts (speech) and drop the quiet parts (silence and room noise)."""
    frames = sound[: len(sound) // 320 * 320].reshape(-1, 320)  # 20 ms pieces.
    if not len(frames):
        return sound[:0]
    loudness = numpy.sqrt((frames ** 2).mean(axis=1))
    return frames[loudness > max(0.01, loudness.max() * 0.15)].reshape(-1)


def similarity(a: numpy.ndarray, b: numpy.ndarray) -> float:
    """How alike two voiceprints are: 1 = the same, 0 = nothing alike."""
    return float(a @ b / (numpy.linalg.norm(a) * numpy.linalg.norm(b)))


class VoiceID:
    def __init__(self, folder: Path, extractor=None):
        """extractor is only given by the tests. Normally the real speaker model is loaded."""
        if extractor is None:
            if not VOICEID_MODEL.exists():
                raise SystemExit(f"Missing file: {VOICEID_MODEL}")
            import sherpa_onnx  # Imported here, so the tests never load it.

            extractor = sherpa_onnx.SpeakerEmbeddingExtractor(
                sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=str(VOICEID_MODEL), num_threads=2))
        self.extractor = extractor
        self.file = folder / "voiceprint.json"
        self.lock = threading.Lock()
        self.prints = [numpy.array(p) for p in json.loads(self.file.read_text())] if self.file.exists() else []

    @property
    def samples(self) -> int:
        return len(self.prints)

    def voiceprint(self, sound: numpy.ndarray, seconds: float = LEARN_SECONDS) -> numpy.ndarray:
        """The voiceprint of a recording (numbers from -1 to 1, 16000 per second). It needs at
        least this many seconds of speech."""
        speech = only_speech(sound)
        if len(speech) < seconds * 16000:
            raise VoiceError("Too little speech. Speak a little louder and closer to the mic.")
        with self.lock:
            stream = self.extractor.create_stream()
            stream.accept_waveform(16000, speech)
            stream.input_finished()
            return numpy.array(self.extractor.compute(stream))

    def learn(self, sound: numpy.ndarray, first: bool) -> int:
        """Add one recording of your voice. first=True starts again from nothing."""
        new = self.voiceprint(sound)
        self.prints = [new] if first else [*self.prints, new]
        self._save()
        return self.samples

    def forget(self) -> None:
        self.prints = []
        self.file.unlink(missing_ok=True)

    def is_owner(self, sound: numpy.ndarray) -> bool:
        """True if this sounds like you. Always True while JARVIS does not know your voice yet."""
        if not self.prints:
            return True
        try:
            heard = self.voiceprint(sound, CHECK_SECONDS)
        except VoiceError:
            return False
        mean = numpy.mean(self.prints, axis=0)
        return similarity(heard, mean) >= VOICEID_THRESHOLD

    def _save(self) -> None:
        self.file.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.file.with_suffix(".tmp")
        temporary.write_text(json.dumps([p.tolist() for p in self.prints]))
        temporary.replace(self.file)
