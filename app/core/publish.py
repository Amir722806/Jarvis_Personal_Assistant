"""The Publishing agent: puts everything for YouTube Studio into one folder. You upload it yourself.

It never connects to YouTube. The rules in the steps were checked on YouTube's help pages on 30 December 2026.
"""

import os
import re
import shutil
from pathlib import Path

from app.core.ai import AgentError

PACKAGE = ("video.mp4", "thumbnail.jpg", "captions.srt")
ENGLISH = "captions-english.srt"  # Only for videos that are not in English.
TEXT = "upload.txt"
UNVERIFIED_SECONDS = 15 * 60  # Longer videos need a YouTube account that was verified by phone.
VIDEO_LINK = re.compile(r"^(?:https?://)?(?:(?:www\.|m\.)?youtube\.com/(?:watch\?(?:[^#\s]*&)?v=|shorts/|live/)|youtu\.be/"
                        r"|studio\.youtube\.com/video/)([\w-]{11})(?![\w-])")


def youtube_link(text: str) -> str:
    """Any address of a YouTube video as a short link. Raises AgentError when it is something else."""
    match = VIDEO_LINK.match(text.strip())
    if not match:
        raise AgentError("This is not the link of a YouTube video. It looks like https://youtu.be/... ")
    return f"https://youtu.be/{match[1]}"


def package(video: dict) -> tuple[str, ...]:
    """The files that YouTube gets."""
    return (*PACKAGE, ENGLISH) if video["language"] == "Urdu" else PACKAGE


def steps(video: dict) -> list[str]:
    """What to do in YouTube Studio, for this video."""
    todo = ["YouTube Studio mein CREATE, phir Upload videos dabayein aur video.mp4 chunein.",
            "Title aur description paste karein, aur thumbnail.jpg lagayein (is ke liye account verified hona chahiye).",
            "Audience: batayein ke video bachon ke liye bani hai ya nahi.",
            f"\"AI use\" mein {'Yes' if video['ai_label'] else 'No'} chunein, jaisa aap ne approval mein tay kiya.",
            "Tags paste karein. " + (
                f"Video ki zubaan {'Hindi' if video['video']['voice'].startswith('hi-') else 'Urdu'} chunein. Subtitles mein "
                f"Urdu ke liye captions.srt aur English ke liye {ENGLISH} lagayein."
                if video["language"] == "Urdu" else "Video ki zubaan English chunein, aur subtitles mein captions.srt lagayein."),
            "End screen par Subscribe button aur agli video lagayein.",
            "Pehle Private ya Unlisted rakh kar ek dafa dekhein, phir Public karein.",
            "Public hone ke baad pinned comment likhein aur pin karein.",
            "Video ka link JARVIS ke Publishing page par paste karein."]
    if video["video"]["seconds"] > UNVERIFIED_SECONDS:
        todo.insert(0, "Ye video 15 minute se lambi hai. Pehle youtube.com/verify par phone number se account verify karein.")
    return todo


def make_package(folder: Path, video: dict, text: str) -> None:
    """Fill the folder "upload" with the video you approved and the text to paste."""
    missing = [name for name in package(video) if not (folder / name).exists()]
    if missing:
        raise AgentError(f"{missing[0]} is missing. Make the video again.")
    remove_package(folder)
    place = folder / "upload"
    try:
        place.mkdir(exist_ok=True)
        for name in package(video):
            copy_file(folder / name, place / name)
        todo = "\n".join(f"{number}. {step}" for number, step in enumerate(steps(video), 1))
        (place / TEXT).write_text(f"{text}\nSTEPS\n{todo}\n", encoding="utf-8")
    except OSError as error:
        raise AgentError("The upload folder could not be written. Is the disk full?") from error


def copy_file(source: Path, target: Path) -> None:
    """The big video becomes a second name for the same file, so it takes no extra space. JARVIS never
    changes a finished video.mp4, it replaces it, so the approved one stays as it is."""
    if source.suffix == ".mp4":
        try:
            return os.link(source, target)
        except OSError:  # Not every disk can do this.
            pass
    shutil.copyfile(source, target)


def remove_package(folder: Path) -> None:
    """Take the package away, so a video that you did not approve is never uploaded by mistake."""
    place = folder / "upload"
    try:
        for name in (*PACKAGE, ENGLISH, TEXT):
            (place / name).unlink(missing_ok=True)
        if place.exists() and not any(place.iterdir()):
            place.rmdir()
    except OSError as error:
        raise AgentError("A file in the upload folder is open. Close it and try again.") from error
