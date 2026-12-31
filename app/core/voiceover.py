"""The voice of the videos: Microsoft's natural voices over the internet (free, no key), or Piper without internet.

Every scene is saved as its own sound file, so after a small change only the changed scenes are spoken again.
Only the words of the script go to Microsoft.
"""

import hashlib
import json
import re
import time
import wave
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from app.config.settings import PIPER_DIR, VIDEO_VOICES, VOICES
from app.core.ai import AgentError

PIPER = "piper"  # Used as the voice name when there is no internet.
TRIES = 3  # Microsoft's voice sometimes does not answer once. A long video asks it more than 60 times.
WAIT = 2  # Seconds before the next try.


class NoInternetVoice(Exception):
    """Microsoft's voice could not be reached, or gave no sound."""


def sound_name(number: int, text: str, voice: str) -> str:
    """The file name changes with the words and the voice, so an old sound is never used by mistake."""
    return f"scene-{number + 1:02}-{hashlib.sha256(f'{voice}|{text}'.encode()).hexdigest()[:10]}"


def speak_online(text: str, voice: str) -> tuple[bytes, list]:
    """MP3 sound, and for every sentence [start, length, words] in seconds."""
    import edge_tts

    sound, marks = b"", []
    try:
        for part in edge_tts.Communicate(text, voice, receive_timeout=30).stream_sync():
            if part["type"] == "audio":
                sound += part["data"]
            else:
                marks.append([part["offset"] / 1e7, part["duration"] / 1e7, part["text"]])
    except Exception as error:  # The library passes on many kinds of network errors.
        raise NoInternetVoice(type(error).__name__) from error
    if not sound or not marks:
        raise NoInternetVoice("no sound")
    return sound, marks


def speak_offline(text: str, language: str, file: Path) -> list:
    """Write a WAV file with Piper, sentence by sentence. Returns the same marks as speak_online."""
    from piper_tts import PiperVoice

    name = VOICES["male", "ur" if language == "Urdu" else "en"]
    if name not in mouths:
        mouths[name] = PiperVoice.load(PIPER_DIR / name)
    marks, start = [], 0.0
    with wave.open(str(file), "wb") as wav:
        for number, sentence in enumerate(re.split(r"(?<=[.!?۔؟।])\s+", text)):
            mouths[name].synthesize_wav(sentence, wav, set_wav_format=number == 0)
            end = wav.getnframes() / wav.getframerate()
            marks.append([start, end - start, sentence])
            start = end
    return marks


mouths = {}  # Piper voices that are loaded.


def record(texts: list[str], language: str, folder: Path, step=lambda done: None,
           offline_texts: list[str] | None = None) -> tuple[str, list[dict]]:
    """Speak every scene. `offline_texts` are the same words for Piper, when it needs other letters. Returns the voice, and for each scene its file (None when nothing is said) and marks.

    One video never mixes two voices: Piper only speaks when Microsoft's voice did not work even once."""
    folder.mkdir(parents=True, exist_ok=True)
    voice = VIDEO_VOICES[language]

    def online(number: int) -> None:
        if not texts[number] or (folder / f"{sound_name(number, texts[number], voice)}.mp3").exists():
            return
        for left in reversed(range(TRIES)):
            try:
                sound, marks = speak_online(texts[number], voice)
                break
            except NoInternetVoice:
                if not left:
                    raise
                time.sleep(WAIT)
        save(folder, sound_name(number, texts[number], voice), ".mp3", marks, lambda file: file.write_bytes(sound))

    try:
        # Three at a time: waiting for the internet takes longer than the speaking.
        with ThreadPoolExecutor(3) as pool:
            work = [pool.submit(online, number) for number in range(len(texts))]
            try:
                for done, one in enumerate(work, 1):
                    one.result()
                    step(done)
            except BaseException:
                pool.shutdown(cancel_futures=True)
                raise
    except NoInternetVoice as error:
        names = [sound_name(number, text, voice) for number, text in enumerate(texts)]
        if any((folder / f"{name}.mp3").exists() for name in names):
            raise AgentError("The internet voice stopped answering. The finished scenes are saved. "
                             "Check the internet and press the button again.") from error
        voice, texts = PIPER, offline_texts or texts
        for number, text in enumerate(texts):
            step(number + 1)
            name = sound_name(number, text, voice)
            if text and not (folder / f"{name}.wav").exists():
                part = folder / f"{name}.part"
                marks = speak_offline(text, language, part)
                save(folder, name, ".wav", marks, lambda file: part.replace(file))

    ending = ".wav" if voice == PIPER else ".mp3"
    names = [sound_name(number, text, voice) for number, text in enumerate(texts)]
    for file in folder.glob("scene-*"):  # Sounds of older versions of the script.
        if file.stem not in names:
            file.unlink()
    return voice, [{"file": folder / f"{name}{ending}", "marks": json.loads((folder / f"{name}.json").read_text(encoding="utf-8"))}
                   if text else {"file": None, "marks": []} for name, text in zip(names, texts)]


def save(folder: Path, name: str, ending: str, marks: list, write) -> None:
    """The marks first and the sound last: a sound file always has its marks, even after a crash."""
    (folder / f"{name}.json").write_text(json.dumps(marks, ensure_ascii=False), encoding="utf-8")
    write(folder / f"{name}{ending}")
