"""The Content Agent: writes the script scene by scene, then the title, description and tags.

One scene at a time keeps every question to the small AI model simple, and a stopped script can go on later.
"""

import random
import re

import httpx

from app.config.settings import WORDS_PER_MINUTE
from app.core.ai import WRITE_IN, ask_json, english, form, speech, text, text_list, whole_sentences
from app.core.slides import write_screen

# What each kind of scene must do, from section 6 and 8 of the plan.
GOALS = {
    "Hook": "Open with a surprising question or an everyday problem about the topic. No greeting, no subscribe line.",
    "Wada": "Promise what the viewer will be able to do after this video. No subscribe line.",
    "Samjhana": "Teach this part only, with one simple example: {part}. No greeting, no subscribe line.",
    "Subscribe": "One or two new, friendly sentences: if this helped, subscribe to the channel. Say why it is worth it.",
    "Practice": "Ask the viewer to pause the video and try one small exercise. Say the exercise exactly.",
    "Ending": "Sum up the video in one sentence, name a good topic for the next video, then ask to subscribe.",
}
SHORT = {"Hook": 30, "Wada": 25, "Subscribe": 25, "Practice": 35, "Ending": 40}  # Words to say.
PARTS_IN_CHAPTER = 5  # Long videos are planned in chapters of this many parts.

# Used when the model forgets to ask. One is chosen by chance, so the videos do not all sound the same.
SUBSCRIBE = {
    "Urdu": ["اگر یہ بات سمجھ آ گئی تو چینل کو سبسکرائب کر لیں۔", "ایسی اور ویڈیوز کے لیے چینل سبسکرائب کریں۔",
             "اگلا سبق نہ چھوٹے، اس لیے چینل سبسکرائب کر لیں۔"],
    "English": ["If this helped you, subscribe to the channel.", "Subscribe for more videos like this one.",
                "Subscribe, so you do not miss the next lesson."],
}


def with_subscribe(kind: str, say: str, language: str) -> str:
    """The Subscribe scene and the ending always ask to subscribe."""
    if kind not in ("Subscribe", "Ending") or re.search(r"subscri|سبسکرائب|سبسکرایب", say, re.I):
        return say
    return f"{say} {random.choice(SUBSCRIBE[language])}"


def tidy_screen(show: str) -> str:
    """Cut the text where the model began to repeat the same few signs again and again."""
    loop = re.search(r"(.{1,30}?)\1{3,}", show)
    return (show[:loop.start()] if loop and loop[1].strip(" -=*/") else show).strip(' ,“”"')


def plan_scenes(minutes: int) -> list[tuple[str, int]]:
    """The scenes of a video of this length: (kind, number of words to say)."""
    total = minutes * WORDS_PER_MINUTE
    if minutes <= 1:  # A Short has no time for a promise or an exercise.
        return [("Hook", 25), ("Samjhana", total - 65), ("Ending", 40)]
    teach = total - sum(SHORT.values())
    count = max(2, round(teach / 90))
    middle = [("Samjhana", round(teach / count))] * count
    if minutes >= 15:  # A long video needs a small exercise now and then, or people stop watching.
        lesson = []
        for number, scene in enumerate(middle, 1):
            lesson.append(scene)
            if number % PARTS_IN_CHAPTER == 0 and number < count:
                lesson.append(("Practice", SHORT["Practice"]))
        lesson.insert(PARTS_IN_CHAPTER, ("Subscribe", SHORT["Subscribe"]))  # After the first chapter.
        return [("Hook", SHORT["Hook"]), ("Wada", SHORT["Wada"]), *lesson,
                ("Practice", SHORT["Practice"]), ("Ending", SHORT["Ending"])]
    half = (count + 1) // 2  # The subscribe line comes right after something useful, never at the start.
    return [("Hook", SHORT["Hook"]), ("Wada", SHORT["Wada"]), *middle[:half], ("Subscribe", SHORT["Subscribe"]),
            *middle[half:], ("Practice", SHORT["Practice"]), ("Ending", SHORT["Ending"])]


def instructions(video: dict, about_channel: str) -> str:
    """What stays the same for every scene. The engine reads it once and reuses it."""
    angle = video["angle"]
    facts = "\n".join(f"- {fact['text']}" for fact in video["research"]["facts"]) or "- none"
    return (f"You write the script of a YouTube video.\nTopic: {video['topic']}\nTitle: {angle['title']}\n"
            f"Angle: {angle['angle']}\nChannel: {about_channel or 'a friendly teaching channel'}\n"
            f"Checked facts:\n{facts}\n\n"
            f"spoken_words: only what the teacher says, in {WRITE_IN[video['language']]}\n"
            "Never read code aloud. Say in words what it does.\n"
            "points: what stands on the slide: short, exact English key points, 2 to 8 words each. No descriptions of pictures.\n"
            "code: only when the scene teaches code: a short, correct and complete example. Otherwise empty.\n"
            "Do not invent numbers, names, dates or studies. Do not repeat earlier scenes.")


def outline(engine: httpx.Client, video: dict, about_channel: str, step=lambda text: None) -> list[str]:
    """The parts that the teaching scenes explain, one for each."""
    count = sum(kind == "Samjhana" for kind, _ in plan_scenes(video["minutes"]))
    system = instructions(video, about_channel)
    if count > 8:  # So many parts at once would repeat themselves: first the chapters, then the parts of each.
        chapters_needed = -(-count // PARTS_IN_CHAPTER)
        prompt = (f"This is a long video for beginners. Name its {chapters_needed} chapters, from the easiest to the "
                  "hardest, each about something different, each in at most 8 English words.")
        chapters = ask_json(engine, system, prompt, form(chapters=text_list(chapters_needed, 70)), 40 * chapters_needed + 60)["chapters"]
        everything = "; ".join(chapters)
        parts = []
        for number, chapter in enumerate(chapters):
            step(f"Chapter {number + 1} / {chapters_needed} ka naqsha")
            size = min(PARTS_IN_CHAPTER, count - len(parts))
            prompt = (f"Chapters of the video: {everything}\nName the {size} parts of the chapter \"{chapter}\", in a good "
                      "order. Nothing that belongs to another chapter. Each in at most 12 English words.")
            parts += ask_json(engine, system, prompt, form(parts=text_list(size)), 60 * size + 60)["parts"]
        return parts
    prompt = f"Name the {count} parts the video teaches, in a good order, each in at most 12 English words."
    return ask_json(engine, system, prompt, form(parts=text_list(count)), 60 * count)["parts"]


def write_scene(engine: httpx.Client, video: dict, number: int, about_channel: str, wish: str = "") -> dict:
    """Write scene `number` (from 0). `wish` is what you want changed when it is written again."""
    kind, words = plan_scenes(video["minutes"])[number]
    before = [kind for kind, _ in plan_scenes(video["minutes"])[:number]].count("Samjhana")
    goal = GOALS[kind].format(part=video["parts"][before] if kind == "Samjhana" else "")
    if before:  # So an exercise is about what was just taught, and a new part does not teach the last one again.
        goal += f" Taught just before: {video['parts'][before - 1]}."
    earlier = " ".join(scene["say"] for scene in video["scenes"][:number])[-500:]
    prompt = f"Already said: {earlier or 'nothing yet'}\n\nWrite the next scene. {goal}\nLength of spoken_words: about {words} words."
    if wish:
        prompt += f"\nThis scene was: {video['scenes'][number]['say']}\nChange it like this: {wish}"
    shape = form(spoken_words=speech(words * 9, video["language"]), **screen_fields(video, kind))
    scene = ask_json(engine, instructions(video, about_channel), prompt, shape, words * 6 + 450)
    say = scene["spoken_words"].replace("spoken_words", "")
    return {"kind": kind, "say": with_subscribe(kind, whole_sentences(say), video["language"]),
            "show": screen_text(scene), "slide": True}


def screen_fields(video: dict, kind: str) -> dict:
    """What the AI fills in for the slide. Code is only possible when the topic is programming."""
    fields = {"points": text_list(3 if kind == "Samjhana" else 2, 70)}
    if kind == "Samjhana" and video["research"].get("code", bool(video["research"]["questions"])):
        fields["code"] = text(700)  # At 400 a sorting example was cut in the middle.
    return fields


def screen_text(answer: dict) -> str:
    code = re.sub(r"^\s*```.*$\n?", "", answer.get("code", ""), flags=re.M)  # Marks around code do not belong on a slide.
    return write_screen([tidy_screen(point) for point in answer["points"]], tidy_screen(code))


def write_slide(engine: httpx.Client, video: dict, number: int, about_channel: str) -> str:
    """The slide of a scene that has none yet: scripts from before phase 5 only describe the picture."""
    scene = video["scenes"][number]
    shape = form(**screen_fields(video, scene["kind"]))
    prompt = (f"This scene is finished:\n{scene['say']}\nIdea for the screen: {scene['show']}\n\n"
              f"Write only its slide: {' and '.join(shape['required'])}.")
    return screen_text(ask_json(engine, instructions(video, about_channel), prompt, shape, 450))


def translate(engine: httpx.Client, video: dict, sentences: list[str], about_channel: str) -> list[str]:
    """English subtitles: one English sentence for each spoken one, 6 at a time so that none is forgotten."""
    done = []
    for start in range(0, len(sentences), 6):
        some = sentences[start:start + 6]
        numbered = "\n".join(f"{number}. {sentence}" for number, sentence in enumerate(some, 1))
        shape = {"type": "array", "items": {"type": "string", "pattern": "^[A-Za-z0-9\"'(][ -~]{1,250}$"},
                 "minItems": len(some), "maxItems": len(some)}
        prompt = ("Another job: translate these sentences of the script into simple, correct English for the subtitles. "
                  f"One English sentence for each, in the same order, without numbers.\n{numbered}")
        size = 60 + sum(len(sentence) for sentence in some)
        done += ask_json(engine, instructions(video, about_channel), prompt, form(english=shape), size)["english"]
    return done


def write_upload(engine: httpx.Client, video: dict, about_channel: str) -> dict:
    """Title, description, tags and a first comment for YouTube."""
    parts = "; ".join(video["parts"][::max(1, len(video["parts"]) // 10)])  # At most about 10 of them.
    prompt = (f"The script is finished. It teaches: {parts}.\n"
              "title: in English, at most 70 letters, only what the video really shows.\n"
              f"description: 3 or 4 sentences in {video['language']}. The first says what the viewer gains.\n"
              "tags: 10 short English search words.\n"
              f"comment: a first comment in {video['language']} that asks the viewers one question about the topic.")
    shape = form(title=english(80), description=speech(500, video["language"]),
                 tags={"type": "array", "items": english(30), "minItems": 10, "maxItems": 10},
                 comment=speech(160, video["language"]))
    upload = ask_json(engine, instructions(video, about_channel), prompt, shape, 900)
    return tidy_upload({**upload, "description": whole_sentences(upload["description"]),
                        "comment": whole_sentences(upload["comment"])})


def tidy_upload(upload: dict) -> dict:
    """Keep to YouTube's limits: title 100 letters, description 5000, all tags together 500, and no < or >."""
    clean = {name: re.sub(r"[<>]", "", upload[name]).strip() for name in ("title", "description", "comment")}
    tags, used = [], 0
    for tag in dict.fromkeys(re.sub(r"[<>#,]", " ", tag).strip() for tag in upload["tags"]):
        if tag and used + len(tag) + 1 <= 500:
            tags.append(tag)
            used += len(tag) + 1
    return {"title": clean["title"][:100], "description": clean["description"][:5000],
            "comment": clean["comment"][:1000], "tags": tags}
