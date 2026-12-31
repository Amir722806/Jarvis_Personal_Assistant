"""The web API. The browser page uses it now; the Android app will use it later."""

import os
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Request, WebSocket
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.api.videos import add_video_routes
from app.config.settings import MAX_AUDIO_BYTES, MAX_IMPORT_CHARS, PORT
from app.core.interview import QUESTIONS
from app.core.llm import BrainError, JarvisBrain
from app.core.memory import CATEGORIES, PrivateError
from app.core.voice import Voice, VoiceError
from app.core.voiceid import VoiceID
from app.core.wake import WakeWord

WEB = Path(__file__).parent.parent / "web"
PAGE = WEB / "index.html"
# Only the JARVIS page itself may open the wake word connection.
OUR_PAGES = {f"http://127.0.0.1:{PORT}", f"http://localhost:{PORT}"}
MAX_WAKE_PIECE = 32_000  # One piece of microphone sound, in bytes (the browser sends about 2560).


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=8000)


Category = Literal["life", "channel", "work", "knowledge"]


class FactRequest(BaseModel):
    text: str = Field(min_length=1, max_length=300)
    category: Category | None = None  # None = JARVIS chooses.


class ChangeRequest(BaseModel):
    text: str = Field(min_length=1, max_length=300)
    category: Category


class NotesRequest(BaseModel):
    text: str = Field(min_length=1, max_length=MAX_IMPORT_CHARS)
    category: Category | None = None


class SpeakRequest(BaseModel):
    text: str = Field(min_length=1, max_length=8000)
    voice: Literal["male", "female"]
    context: str = Field("", max_length=8000)  # The whole answer, to choose the language.


def create_app(brain: JarvisBrain, voice: Voice, wake_word: Callable[[], WakeWord], voice_id: VoiceID,
               shut_down: Callable[[], None] = lambda: None) -> FastAPI:
    """Build the web API around one brain and one voice. wake_word makes a new listener.
    voice_id knows your voice, so commands in other voices are ignored. shut_down closes JARVIS."""
    app = FastAPI(title="JARVIS")

    @app.middleware("http")
    async def only_our_page(request: Request, call_next):
        """A browser tells which page sent a request (Origin). Another website open in the same browser
        may send requests to JARVIS, so anything that changes something must come from our own page."""
        origin = request.headers.get("origin")
        if request.method not in ("GET", "HEAD") and origin is not None and origin not in OUR_PAGES:
            return JSONResponse({"detail": "Only the JARVIS page may do this."}, status_code=403)
        return await call_next(request)

    # Stops other websites from reaching JARVIS through a fake domain name.
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])

    @app.get("/")
    def home() -> FileResponse:
        """Send the chat page."""
        return FileResponse(PAGE)

    @app.get("/studio.js")
    def studio_script() -> FileResponse:
        """The code of the Research and Content pages."""
        return FileResponse(WEB / "studio.js", media_type="text/javascript")

    if brain.studio:
        add_video_routes(app, brain.studio)

    @app.post("/api/chat")
    def chat(request: ChatRequest) -> StreamingResponse:
        """Stream the answer as plain text."""
        pieces = brain.chat(request.message)
        try:
            # Wait for the first piece, so a failure can still be sent as a proper 503 error.
            first = next(pieces, "")
        except BrainError as error:
            raise HTTPException(status_code=503, detail=str(error)) from error

        def body() -> Iterator[str]:
            """Send the first piece, then the rest as they arrive."""
            yield first
            try:
                yield from pieces
            except BrainError as error:
                yield f"\n[{error}]"

        # Tells the page that JARVIS asked for permission, so it shows Allow and Don't allow buttons,
        # and that the interview is going on, so "bas" is sent to JARVIS and not only to the page.
        headers = {"X-Jarvis-Waiting": "yes" if brain.waiting else "no",
                   "X-Jarvis-Interview": "yes" if brain.interview else "no"}
        return StreamingResponse(body(), media_type="text/plain; charset=utf-8", headers=headers)

    @app.post("/api/clear")
    def clear() -> dict:
        """Start a new conversation."""
        brain.clear()
        return {"cleared": True}

    @app.get("/api/history")
    def history() -> dict:
        """The saved conversation, so the page can show it again after a restart."""
        return {"messages": brain.history}

    @app.get("/api/memory")
    def facts() -> dict:
        """Everything JARVIS remembers about you, the 4 categories, and how far the interview got."""
        done = min(int(brain.memory.get_state("interview", "0")), len(QUESTIONS))
        return {"facts": brain.memory.facts, "categories": CATEGORIES,
                "interview": {"done": done, "total": len(QUESTIONS)}}

    @app.post("/api/memory")
    def add_fact(request: FactRequest) -> dict:
        """Remember a new note."""
        try:
            return brain.memory.add_fact(request.text, request.category)
        except PrivateError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error

    @app.put("/api/memory/{fact_id}")
    def change_fact(fact_id: str, request: ChangeRequest) -> dict:
        """Change the text or the category of a note."""
        try:
            fact = brain.memory.change_fact(fact_id, request.text, request.category)
        except PrivateError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        if fact is None:
            raise HTTPException(status_code=404, detail="This note does not exist.")
        return fact

    @app.post("/api/memory/import")
    def add_notes(request: NotesRequest) -> dict:
        """Save a long text about you as many notes."""
        return brain.memory.add_notes(request.text, request.category)

    @app.delete("/api/memory/{fact_id}")
    def remove_fact(fact_id: str) -> dict:
        """Forget one note."""
        if not brain.memory.remove_fact(fact_id):
            raise HTTPException(status_code=404, detail="This note does not exist.")
        return {"removed": True}

    @app.get("/api/knowledge")
    def knowledge() -> dict:
        """The files JARVIS has read from the knowledge folder."""
        return {"folder": str(brain.memory.knowledge_folder), "files": brain.memory.knowledge_files()}

    @app.post("/api/knowledge/read")
    def read_knowledge() -> dict:
        """Read the new and changed files in the knowledge folder."""
        result = brain.memory.read_knowledge()
        return {**result, "files": brain.memory.knowledge_files()}

    @app.post("/api/knowledge/open")
    def open_knowledge() -> dict:
        """Open the knowledge folder in File Explorer, so you can put files into it."""
        brain.memory.knowledge_folder.mkdir(parents=True, exist_ok=True)
        os.startfile(brain.memory.knowledge_folder)
        return {"opened": True}

    @app.delete("/api/interview")
    def stop_interview() -> dict:
        """End the interview, for example when you said "bas" in a conversation."""
        brain.stop_interview()
        return {"stopped": True}

    @app.post("/api/listen")
    async def listen(request: Request) -> dict:
        """Turn the recording in the request body into text."""
        audio = b""
        async for part in request.stream():
            audio += part
            if len(audio) > MAX_AUDIO_BYTES:
                raise HTTPException(status_code=413, detail="The recording is too long.")
        if not audio:
            raise HTTPException(status_code=400, detail="The recording is empty.")
        try:
            sound = await run_in_threadpool(voice.decode, audio)
        except VoiceError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        if not await run_in_threadpool(voice_id.is_owner, sound):
            raise HTTPException(status_code=403, detail="That was not your voice.")
        # Whisper is slow, so it runs on another thread and the server stays free.
        return {"text": await run_in_threadpool(voice.listen, sound)}

    @app.get("/api/voiceprint")
    def voiceprint() -> dict:
        """How many recordings of your voice JARVIS knows. 0 = it listens to everyone."""
        return {"samples": voice_id.samples}

    @app.post("/api/voiceprint")
    async def learn_voice(request: Request, first: bool = False) -> dict:
        """Learn your voice from one recording. first=true starts again from nothing."""
        audio = await request.body()
        if not audio or len(audio) > MAX_AUDIO_BYTES:
            raise HTTPException(status_code=400, detail="The recording is empty or too long.")
        try:
            sound = await run_in_threadpool(voice.decode, audio)
            return {"samples": await run_in_threadpool(voice_id.learn, sound, first)}
        except VoiceError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error

    @app.delete("/api/voiceprint")
    def forget_voice() -> dict:
        """Forget your voice: JARVIS listens to everyone again."""
        voice_id.forget()
        return {"samples": 0}

    @app.post("/api/speak")
    def speak(request: SpeakRequest) -> Response:
        """Send the text back as a WAV sound file."""
        try:
            return Response(voice.speak(request.text, request.voice, request.context), media_type="audio/wav")
        except VoiceError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error

    @app.post("/api/shutdown")
    def shutdown() -> dict:
        """Close JARVIS: the server and the AI engine stop."""
        shut_down()
        return {"closing": True}

    @app.websocket("/api/wake")
    async def wake(socket: WebSocket) -> None:
        """Receive the microphone all the time and send "wake" when "Hey JARVIS" is heard."""
        # Browsers let any website open a WebSocket, so the page's address is checked here.
        if socket.headers.get("origin") not in OUR_PAGES:
            return await socket.close(code=1008)
        await socket.accept()
        listener = await run_in_threadpool(wake_word)
        while True:
            message = await socket.receive()
            if message["type"] == "websocket.disconnect":
                return
            sound = message.get("bytes")
            if not sound or len(sound) > MAX_WAKE_PIECE or len(sound) % 2:
                return await socket.close(code=1003)  # Not microphone sound.
            if await run_in_threadpool(listener.hear, sound):
                owner = await run_in_threadpool(voice_id.is_owner, listener.recent_sound())
                await socket.send_text("wake" if owner else "stranger")

    return app
