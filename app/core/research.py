"""The Research Agent: reads about a topic and suggests 3 angles for a video.

Only the topic goes to the internet (Wikipedia, YouTube's search suggestions, Stack Overflow), never your memory.
The facts are sentences copied from Wikipedia with their link, because a small AI model invents facts.
"""

import html
import re

import httpx

from app.core.ai import WRITE_IN, AgentError, ask_json, english, form, speech, text, text_list, whole_sentences
from app.core.memory import words_of

HEADERS = {"User-Agent": "JARVIS-local-assistant/1.0"}
WIKIPEDIA = "https://en.wikipedia.org/w/api.php"
SUGGESTIONS = "https://suggestqueries.google.com/complete/search"
STACK_OVERFLOW = "https://api.stackexchange.com/2.3/search/advanced"
SENTENCE = re.compile(r"(?<=[a-z0-9)\"][.!?])\s+(?=[A-Z])")

PLAN_SHAPE = form(search=text(60), articles=text_list(3), programming_language=text(20))


def fetch(web: httpx.Client, address: str, params: dict):
    """Read JSON from a website. None when it does not answer, so one broken website never stops the research."""
    for _ in range(2):
        try:
            response = web.get(address, params=params, headers=HEADERS)
            response.raise_for_status()
            data = response.json()
        except (httpx.HTTPError, ValueError):
            continue
        if not (isinstance(data, dict) and "error" in data):  # Wikipedia says "too busy" with code 200.
            return data
    return None


def wikipedia(web: httpx.Client, articles: list[str]) -> list[dict]:
    """The introductions of these Wikipedia articles: title, link and text."""
    data = fetch(web, WIKIPEDIA, {
        "action": "query", "format": "json", "formatversion": 2, "redirects": 1, "titles": "|".join(articles[:3]),
        "prop": "extracts|info|pageprops", "exintro": 1, "explaintext": 1, "exlimit": "max", "inprop": "url"})
    pages = (data or {}).get("query", {}).get("pages", [])
    return [{"title": page["title"], "link": page["fullurl"], "text": page["extract"]} for page in pages
            if page.get("extract") and "disambiguation" not in page.get("pageprops", {})]


def people_search(web: httpx.Client, *phrases: str) -> list[str]:
    """What people type into YouTube's search box about this."""
    found = []
    for phrase in phrases:
        data = fetch(web, SUGGESTIONS, {"client": "firefox", "ds": "yt", "q": phrase})
        if isinstance(data, list) and len(data) > 1:
            found += [text for text in data[1] if isinstance(text, str)]
    return list(dict.fromkeys(found))[:12]  # Without doubles, in the same order.


def people_ask(web: httpx.Client, search: str, language: str) -> list[dict]:
    """Popular Stack Overflow questions, only for programming topics."""
    language = language.strip().lower()
    if not re.fullmatch(r"[a-z][a-z0-9+#.-]{0,20}", language) or language in ("none", "no", "n-a", "null"):
        return []
    # The language is already the tag, so it is taken out of the title: "for loop in C++" -> "for loop".
    title = " ".join(w for w in search.split() if w.lower() not in (language, "in", "programming", "tutorial"))
    data = fetch(web, STACK_OVERFLOW, {"site": "stackoverflow", "order": "desc", "sort": "votes", "pagesize": 5,
                                       "title": title, "tagged": language})
    return [{"title": html.unescape(item["title"]), "link": item["link"]} for item in (data or {}).get("items", [])]


def facts_from(sources: list[dict], topic: str, most: int = 8) -> list[dict]:
    """The first sentences of every article, copied word for word, each with its link."""
    facts = []
    for source in sources:
        sentences = [" ".join(s.split()) for s in SENTENCE.split(source["text"])]
        good = [s for s in sentences if 30 < len(s) < 320]
        facts += [{"text": s, "source": source["title"], "link": source["link"]} for s in good[:3]]
    return facts[:most]


def research(engine: httpx.Client, web: httpx.Client, topic: str, about_channel: str, my_notes: list[str],
             language: str, step=lambda text: None) -> dict:
    """Do the whole research. `step` is told what is going on, for the progress on the page."""
    step("Topic samajh raha hoon")
    plan = ask_json(
        engine, "You prepare research for a YouTube video.",
        f"Topic: {topic}\n\nsearch: this topic as a short English search phrase.\n"
        "articles: the titles of 3 English Wikipedia articles that explain it, most exact first.\n"
        'programming_language: the Stack Overflow tag, such as "c++" or "python", or "none" if it is not about code.',
        PLAN_SHAPE, 150)
    step("Wikipedia, YouTube aur Stack Overflow dekh raha hoon")
    sources = wikipedia(web, plan["articles"])
    searches = people_search(web, topic, plan["search"])
    questions = people_ask(web, plan["search"], plan["programming_language"])
    if not (sources or searches or questions):
        raise AgentError("No website answered. Check the internet connection and try again.")
    # An article that shares no word with the topic was a wrong guess of the AI model.
    words = words_of(f"{topic} {plan['search']}")
    sources = [s for s in sources if words & words_of(f"{s['title']} {s['text']}")]
    facts = facts_from(sources, topic)

    step("3 angles soch raha hoon")
    known = "\n".join(["Facts:", *(f"- {f['text']}" for f in facts),
                       "People search for:", *(f"- {s}" for s in searches[:8]),
                       "People ask:", *(f"- {q['title']}" for q in questions),
                       "Notes of the channel owner:", *(f"- {n}" for n in my_notes)])
    shape = form(angles={"type": "array", "minItems": 3, "maxItems": 3,
                         "items": form(title=english(70), angle=speech(260, language))})
    angles = ask_json(
        engine, "You plan videos for a YouTube teacher.",
        f"{known}\n\nChannel: {about_channel or 'not known yet'}\nTopic: {topic}\n\n"
        f"Suggest 3 clearly different angles for one video about the topic. All are for beginners, unless the channel says otherwise.\n"
        "title: an honest, catchy video title in English, at most 60 letters.\n"
        f"angle: 1 or 2 sentences: what the video shows and for whom, in {WRITE_IN[language]}", shape, 700)["angles"]
    angles = [{"title": angle["title"].strip(), "angle": whole_sentences(angle["angle"])} for angle in angles]
    return {"search": plan["search"], "facts": facts, "searches": searches, "questions": questions,
            "code": plan["programming_language"].strip().lower() not in ("", "none"),
            "sources": [{"title": s["title"], "link": s["link"]} for s in sources], "angles": angles}
