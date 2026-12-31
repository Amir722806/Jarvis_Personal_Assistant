"""The Pictures agent: draws the slides and the thumbnail.

app/web/slide.html is the design. A hidden Microsoft Edge draws it, because it joins Urdu letters correctly.
"""

import base64
import itertools
import json
import subprocess
import tempfile
import time
from pathlib import Path

import httpx
from websockets.exceptions import WebSocketException
from websockets.sync.client import connect

from app.config.settings import EDGE_FILE, PROJECT, VIDEO_COLOURS, VIDEO_FONT
from app.core.ai import AgentError

PICTURES = (".jpg", ".jpeg", ".png", ".webp")
CODE_MARK = "CODE:"  # In the "Screen par" box, everything below this line is code.
HEADINGS = {
    # In Roman letters, so viewers in Pakistan and India can both read them.
    "Urdu": {"Wada": "Aaj kya seekhenge", "Subscribe": "Channel subscribe karein", "Practice": "Ab aap ki baari", "Ending": "Khulasa"},
    "English": {"Wada": "What you will learn", "Subscribe": "Subscribe", "Practice": "Your turn", "Ending": "Summary"},
}


def read_screen(show: str) -> tuple[list[str], str]:
    """Split the text of "Screen par" into its points and its code."""
    before, _, code = f"\n{show}".partition(f"\n{CODE_MARK}")
    points = [line.strip().lstrip("-•* ").strip() for line in before.splitlines()]
    return [point for point in points if point], code.strip("\n")


def write_screen(points: list[str], code: str) -> str:
    """The other way round: points and code as one text that you can edit."""
    text = "\n".join(f"- {point.strip()}" for point in points if point.strip())
    return f"{text}\n{CODE_MARK}\n{code.strip()}" if code.strip() else text


def own_picture(folder: Path, number: int) -> Path | None:
    """Your own picture for a scene: pictures/3.jpg is shown in scene 3."""
    return next((file for ending in PICTURES if (file := folder / f"{number + 1}{ending}").exists()), None)


def slide_for(video: dict, number: int, pictures: Path) -> dict:
    """What the slide of one scene shows. slide.html draws it."""
    scene = video["scenes"][number]
    points, code = read_screen(scene["show"])
    if scene["kind"] == "Samjhana":
        part = [s["kind"] for s in video["scenes"][:number]].count("Samjhana")
        heading = video["parts"][part] if part < len(video["parts"]) else video["topic"]
    else:
        heading = HEADINGS[video["language"]].get(scene["kind"], video["angle"]["title"])
    picture = own_picture(pictures, number)
    return {"kind": scene["kind"], "heading": heading, "points": points, "code": code, "topic": video["topic"],
            "picture": picture.as_uri() if picture else "", "progress": (number + 1) / len(video["scenes"])}


class Camera:
    """A hidden Edge window that takes pictures of slides. Use it with `with`, so it is always closed."""

    def __enter__(self) -> "Camera":
        self.temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.edge = self.line = None
        try:
            self.edge = subprocess.Popen(
                [EDGE_FILE, "--headless=new", "--remote-debugging-port=0", f"--user-data-dir={self.temp.name}",
                 "--no-first-run", "--disable-extensions", "--hide-scrollbars", "about:blank"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self.line = connect(self._address(), max_size=None, proxy=None)
            self.numbers = itertools.count(1)
            self._ask("Page.enable")
            self._ask("Page.navigate", url=(PROJECT / "app" / "web" / "slide.html").as_uri())
            end = time.monotonic() + 20
            while self._run("document.readyState === 'complete' && typeof draw === 'function'") is not True:
                if time.monotonic() > end:
                    raise AgentError("The slide design could not be opened.")
                time.sleep(0.1)
            self._run(f"setLook({json.dumps(VIDEO_COLOURS)}, {json.dumps(VIDEO_FONT)})")
        except (OSError, WebSocketException) as error:
            self.__exit__()
            raise AgentError("Microsoft Edge did not start, so the slides cannot be drawn.") from error
        except BaseException:
            self.__exit__()
            raise
        return self

    def __exit__(self, *error) -> None:
        try:
            if self.line:
                self._ask("Browser.close")
                self.line.close()
        except (OSError, WebSocketException, AgentError):
            pass
        if self.edge:
            try:
                self.edge.wait(5)
            except subprocess.TimeoutExpired:
                self.edge.kill()
                self.edge.wait()
        self.temp.cleanup()

    def _address(self) -> str:
        """Edge writes its port into a file. Then ask it for the address of its page."""
        file, end = Path(self.temp.name) / "DevToolsActivePort", time.monotonic() + 30
        while time.monotonic() < end:
            try:
                port = file.read_text().split()[0]
                pages = httpx.get(f"http://127.0.0.1:{port}/json", trust_env=False, timeout=5).json()
                return next(page["webSocketDebuggerUrl"] for page in pages if page["type"] == "page")
            except (OSError, IndexError, StopIteration, httpx.HTTPError, ValueError):
                time.sleep(0.2)
        raise OSError("Edge did not open")

    def _ask(self, method: str, **details) -> dict:
        """Send one command to Edge and wait for its answer."""
        number = next(self.numbers)
        self.line.send(json.dumps({"id": number, "method": method, "params": details}))
        while True:
            answer = json.loads(self.line.recv(timeout=30))
            if answer.get("id") == number:
                if "error" in answer:
                    raise AgentError("Microsoft Edge could not draw a slide.")
                return answer["result"]

    def _run(self, code: str):
        """Run a line of JavaScript on the slide page."""
        answer = self._ask("Runtime.evaluate", expression=code, awaitPromise=True, returnByValue=True)
        if "exceptionDetails" in answer:
            raise AgentError("A slide could not be drawn. Is your own picture damaged?")
        return answer["result"].get("value")

    def take(self, slide: dict, width: int = 1920, height: int = 1080) -> bytes:
        """Draw a slide and return it as a JPEG picture."""
        try:
            self._ask("Emulation.setDeviceMetricsOverride", width=width, height=height, deviceScaleFactor=1, mobile=False)
            self._run(f"draw({json.dumps(slide)})")
            return base64.b64decode(self._ask("Page.captureScreenshot", format="jpeg", quality=93)["data"])
        except (OSError, WebSocketException) as error:  # TimeoutError is an OSError.
            raise AgentError("Microsoft Edge stopped while drawing. Press the button again.") from error
