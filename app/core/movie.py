"""The Video Maker: joins slides and voice into an MP4, with captions. PyAV holds FFmpeg, so nothing else is installed."""

import io
import math
import re
from pathlib import Path

import av
import numpy as np
from PIL import Image

from app.core.ai import AgentError

FPS = 25
RATE = 48000  # Sound samples a second.
FADE = 5  # Pictures of a soft change from one slide to the next.
BEFORE, AFTER = 0.3, 0.6  # Seconds of silence around the voice of each scene.
SILENT_SCENE = 3.0  # Seconds, for a scene in which nothing is said.
CAPTION_WORDS = 9


def word_times(marks: list, count: int, length: float) -> list[float]:
    """When each of the `count` words of a scene begins, and at last its end. `marks` holds the start, length
    and words of every spoken sentence. Inside a sentence, long words get more time than short ones."""
    times = []
    for start, lasts, sentence in marks:
        words = [word for word in sentence.split() if re.search(r"\w", word)]
        letters = sum(len(word) + 1 for word in words)
        for word in words:
            times.append(start)
            start += lasts * (len(word) + 1) / letters
    if len(times) != count:  # The voice counted differently: spread the words evenly.
        begin = marks[0][0] if marks else 0
        times = [begin + (length - begin) * number / max(1, count) for number in range(count)]
    return [*times, length]


def sentences(words: list[str]) -> list[tuple[int, int]]:
    """The first word of every sentence, and the first word after it."""
    ends = [number + 1 for number, word in enumerate(words) if word.rstrip("\"')")[-1:] in tuple(".?!۔؟")]
    if words and (not ends or ends[-1] != len(words)):
        ends.append(len(words))
    return list(zip([0, *ends], ends))


def captions(words: list[str], times: list[float]) -> list[tuple[float, float, str]]:
    """Short lines (start, end, words) that follow the voice. A line never holds words of two sentences."""
    lines = []
    for first, last in sentences(words):
        count = math.ceil((last - first) / CAPTION_WORDS)
        edges = [first + round(number * (last - first) / count) for number in range(count + 1)]
        lines += [(times[a], times[b], " ".join(words[a:b])) for a, b in zip(edges, edges[1:])]
    return lines


def translated_captions(translation: list[str], words: list[str], times: list[float]) -> list[tuple[float, float, str]]:
    """The same for a translation, which has one sentence for every spoken sentence but other words."""
    lines = []
    for text, (first, last) in zip(translation, sentences(words)):
        other = text.split()
        begin, step = times[first], (times[last] - times[first]) / max(1, len(other))
        # As one sentence, even when the translation has a full stop in the middle.
        count = math.ceil(len(other) / CAPTION_WORDS)
        edges = [round(number * len(other) / count) for number in range(count + 1)] if other else []
        lines += [(begin + a * step, begin + b * step, " ".join(other[a:b])) for a, b in zip(edges, edges[1:])]
    return lines


def clock(seconds: float) -> str:
    """Time as subtitle files write it: 00:01:02,500."""
    ms = round(seconds * 1000)
    return f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02},{ms % 1000:03}"


def subtitles(lines: list[tuple[float, float, str]]) -> str:
    """The captions as a .srt file for YouTube."""
    return "\n".join(f"{number}\n{clock(start)} --> {clock(end)}\n{line}\n" for number, (start, end, line) in enumerate(lines, 1))


def read_sound(file: Path | None) -> np.ndarray:
    """A sound file as numbers: one channel, 48000 a second."""
    if file is None:
        return np.zeros(0, np.int16)
    change = av.AudioResampler(format="s16", layout="mono", rate=RATE)
    try:
        with av.open(str(file)) as sound:
            parts = [part.to_ndarray()[0] for frame in sound.decode(audio=0) for part in change.resample(frame)]
            parts += [part.to_ndarray()[0] for part in change.resample(None)]
    except av.FFmpegError as error:
        raise AgentError(f"The sound file {file.name} is damaged. Delete it and press the button again.") from error
    return np.concatenate(parts) if parts else np.zeros(0, np.int16)


class Movie:
    """Writes the MP4 scene by scene. Use it with `with`: the file only gets its real name when all went well."""

    def __init__(self, file: Path, width: int = 1920, height: int = 1080):
        self.file, self.part = file, file.with_name("making.mp4")
        self.size = (width, height)
        self.seconds, self.frames, self.samples, self.last = 0.0, 0, 0, None

    def __enter__(self) -> "Movie":
        self.out = av.open(str(self.part), "w", options={"movflags": "+faststart"})
        self.picture = self.out.add_stream("libx264", rate=FPS, options={"preset": "veryfast", "crf": "20", "tune": "stillimage"})
        self.picture.width, self.picture.height = self.size
        self.picture.pix_fmt = "yuv420p"
        self.sound = self.out.add_stream("aac", rate=RATE, layout="mono")
        self.sound.bit_rate = 128000
        return self

    def __exit__(self, kind, *error) -> None:
        try:
            if kind is None:
                self.out.mux(self.picture.encode(None))
                self.out.mux(self.sound.encode(None))
            self.out.close()
            if kind is None:
                try:
                    self.part.replace(self.file)
                except PermissionError as error:  # Windows does not replace a file that is open.
                    self.part.unlink(missing_ok=True)
                    raise AgentError("The old video is open. Close the player and press the button again.") from error
        finally:
            if kind is not None:
                self.part.unlink(missing_ok=True)

    def add(self, shots: list[tuple[bytes, float]], sound: np.ndarray) -> None:
        """Add a scene: JPEG pictures with their seconds, and the sound that starts with the first of them."""
        begin = self.seconds
        for jpeg, seconds in shots:
            self.seconds += seconds
            self._show(jpeg, round(self.seconds * FPS))
        whole = np.zeros(round(self.seconds * RATE) - self.samples, np.int16)
        start = round((begin + BEFORE) * RATE) - self.samples
        sound = sound[:len(whole) - start]
        whole[start:start + len(sound)] = sound
        frame = av.AudioFrame.from_ndarray(whole[None, :], format="s16", layout="mono")
        frame.sample_rate, frame.pts = RATE, self.samples
        self.samples += len(whole)
        self.out.mux(self.sound.encode(frame))

    def _show(self, jpeg: bytes, until: int) -> None:
        """Show a picture until frame number `until`."""
        image = Image.open(io.BytesIO(jpeg)).convert("RGB")
        still = av.VideoFrame.from_image(image).reformat(format="yuv420p")
        now = still.to_ndarray()
        for number in range(until - self.frames):
            frame = still
            if self.last is not None and number < FADE:
                share = (number + 1) / (FADE + 1)
                frame = av.VideoFrame.from_ndarray((self.last * (1 - share) + now * share).astype(np.uint8), format="yuv420p")
            frame.pts = self.frames
            self.frames += 1
            self.out.mux(self.picture.encode(frame))
        self.last = now
