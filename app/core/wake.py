"""Listens for "Hey JARVIS" (openWakeWord). It runs on this laptop, and no sound is saved."""

import numpy

from app.config.settings import WAKE_DIR, WAKE_HELPERS, WAKE_MODEL, WAKE_THRESHOLD

FRAME = 1280          # openWakeWord reads 80 milliseconds of sound at a time (16000 samples a second).
RECENT = 32000        # 2 seconds of sound.
QUIET_FRAMES = 25     # After a wake-up, ignore the next 2 seconds, so one "Hey JARVIS" wakes once.


def check_wake_files() -> None:
    """Stop with a clear message if a wake word model is missing."""
    for name in (WAKE_MODEL, *WAKE_HELPERS):
        if not (WAKE_DIR / name).exists():
            raise SystemExit(f"Missing file: {WAKE_DIR / name}")


class WakeWord:
    """Listens to one microphone. Every browser tab gets its own, because each one remembers
    the last few seconds of its own sound."""

    def __init__(self, model=None):
        """model is only given by the tests. Normally the real openWakeWord model is loaded."""
        if model is None:
            # Imported here, so the tests never have to load this big library.
            from openwakeword.model import Model

            model = Model(
                wakeword_models=[str(WAKE_DIR / WAKE_MODEL)],
                inference_framework="onnx",
                melspec_model_path=str(WAKE_DIR / WAKE_HELPERS[0]),
                embedding_model_path=str(WAKE_DIR / WAKE_HELPERS[1]),
            )
        self.model = model
        self.leftover = numpy.zeros(0, numpy.int16)  # Sound that is not yet a full frame.
        self.quiet = 0
        self.last = numpy.zeros(0, numpy.int16)  # The last 2 seconds, to check whose voice it was.

    def hear(self, sound: bytes) -> bool:
        """Take the next piece of sound (16-bit, 16000 per second). True if "Hey JARVIS" was said."""
        new = numpy.frombuffer(sound, numpy.int16)
        self.last = numpy.concatenate([self.last, new])[-RECENT:]
        samples = numpy.concatenate([self.leftover, new])
        heard = False
        while len(samples) >= FRAME:
            score = max(self.model.predict(samples[:FRAME]).values())
            samples = samples[FRAME:]
            if self.quiet:
                self.quiet -= 1
            elif score >= WAKE_THRESHOLD:
                heard = True
                self.quiet = QUIET_FRAMES
        self.leftover = samples
        return heard

    def recent_sound(self) -> numpy.ndarray:
        """The last 2 seconds as numbers from -1 to 1, for the voice check."""
        return self.last.astype(numpy.float32) / 32768

