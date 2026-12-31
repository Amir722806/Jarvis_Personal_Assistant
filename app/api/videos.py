"""The part of the web API for video projects (all pages from Research to Publishing)."""

import os
import re
from typing import Literal

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

from app.core.ai import AgentError
from app.core.publish import steps
from app.core.studio import Studio, UnknownVideo


class VideoRequest(BaseModel):
    topic: str = Field(min_length=2, max_length=150)
    minutes: Literal[1, 3, 5, 8, 15, 20, 30, 40] = 15
    language: Literal["Urdu", "English"] = "Urdu"


class ScriptRequest(BaseModel):
    angle: int | None = Field(None, ge=0, le=2)  # None = go on with a script that was stopped.


class Scene(BaseModel):
    say: str = Field(max_length=5000)
    show: str = Field(max_length=5000)


class Upload(BaseModel):
    title: str = Field(max_length=300)
    description: str = Field(max_length=6000)
    comment: str = Field(max_length=2000)
    tags: list[str] = Field(max_length=50)


class EditRequest(BaseModel):
    scenes: list[Scene] = Field(max_length=100)
    upload: Upload | None = None


class SceneRequest(BaseModel):
    wish: str = Field("", max_length=300)


class DecisionRequest(BaseModel):
    answer: Literal["yes", "no", "change"]
    comment: str = Field("", max_length=300)
    scene: int | None = Field(None, ge=0)  # Only for "change".
    checked: bool = False  # You ticked the whole checklist. Without it there is no Yes.
    ai_label: bool | None = None  # Your choice for "AI use" on YouTube.


class PublishedRequest(BaseModel):
    link: str = Field("", max_length=300)  # Empty = the video is not on YouTube after all.


def add_video_routes(app: FastAPI, studio: Studio) -> None:
    """Add the addresses under /api/videos."""

    @app.exception_handler(AgentError)
    def agent_error(request: Request, error: AgentError) -> JSONResponse:
        return JSONResponse({"detail": str(error)}, status_code=409)

    @app.exception_handler(UnknownVideo)
    def unknown_video(request: Request, error: UnknownVideo) -> JSONResponse:
        return JSONResponse({"detail": "This video project does not exist."}, status_code=404)

    @app.get("/api/videos")
    def videos() -> dict:
        """All projects, and what the agents do right now."""
        found = studio.videos()
        for video in found:
            if video["status"] in ("approved", "published"):
                video["steps"] = steps(video)
        return {"videos": found, "job": studio.job}

    @app.post("/api/videos")
    def create(request: VideoRequest) -> dict:
        """A new project. The research starts at once."""
        if studio.job:
            raise AgentError("JARVIS is working on a video. Wait until it is finished, or press Stop.")
        video = studio.create(request.topic, request.minutes, request.language)
        studio.start_research(video["id"])
        return {"id": video["id"]}

    @app.post("/api/videos/stop")
    def stop() -> dict:
        """Stop after the current step."""
        studio.stop()
        return {"stopping": True}

    @app.post("/api/videos/{video_id}/research")
    def research_again(video_id: str) -> dict:
        studio.start_research(video_id)
        return {"started": True}

    @app.post("/api/videos/{video_id}/script")
    def write_script(video_id: str, request: ScriptRequest) -> dict:
        """Write the script for an angle, or go on with a stopped one."""
        studio.start_script(video_id, request.angle)
        return {"started": True}

    @app.put("/api/videos/{video_id}/script")
    def edit_script(video_id: str, request: EditRequest) -> dict:
        """Save your own changes."""
        return studio.edit(video_id, [scene.model_dump() for scene in request.scenes],
                           request.upload and request.upload.model_dump())

    @app.post("/api/videos/{video_id}/scenes/{number}")
    def write_scene_again(video_id: str, number: int, request: SceneRequest) -> dict:
        studio.start_scene(video_id, number, request.wish)
        return {"started": True}

    @app.post("/api/videos/{video_id}/approve")
    def approve(video_id: str) -> dict:
        """You checked the script: it is ready for pictures and voice."""
        return studio.approve(video_id)

    @app.post("/api/videos/{video_id}/video")
    def make_video(video_id: str) -> dict:
        """Make the MP4 from the approved script."""
        studio.start_video(video_id)
        return {"started": True}

    @app.post("/api/videos/{video_id}/decision")
    def decide(video_id: str, request: DecisionRequest) -> dict:
        """Your second check: Yes, No, or change one scene."""
        if request.answer == "yes" and (not request.checked or request.ai_label is None):
            raise AgentError("Go through the whole checklist first.")
        return studio.decide(video_id, request.answer, request.comment.strip(), request.scene, bool(request.ai_label))

    @app.post("/api/videos/{video_id}/published")
    def published(video_id: str, request: PublishedRequest) -> dict:
        """The link of the uploaded video."""
        return studio.published(video_id, request.link)

    @app.get("/api/videos/{video_id}/files/{name:path}")
    def made_file(video_id: str, name: str) -> FileResponse:
        """The finished video, thumbnail and slides, to look at them on the page."""
        file = studio.folder / studio.video(video_id)["id"] / name
        if not re.fullmatch(r"video\.mp4|thumbnail\.jpg|slides/\d{2}\.jpg", name) or not file.exists():
            raise HTTPException(status_code=404, detail="This file does not exist yet.")
        return FileResponse(file, headers={"Cache-Control": "no-cache"})

    @app.post("/api/videos/{video_id}/open")
    def open_folder(video_id: str, place: Literal["", "pictures", "upload"] = "") -> dict:
        """Open the project folder in File Explorer, the one for your own pictures, or the package for YouTube."""
        folder = studio.folder / studio.video(video_id)["id"]
        if place == "pictures" and folder.exists():
            (folder / place).mkdir(exist_ok=True)
        folder = folder / place
        if not folder.exists():
            raise HTTPException(status_code=404, detail="The folder does not exist.")
        os.startfile(folder)
        return {"opened": True}

    @app.delete("/api/videos/{video_id}")
    def remove(video_id: str) -> dict:
        studio.remove(video_id)
        return {"removed": True}
