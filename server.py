"""Start the JARVIS web server.  Run: python server.py   (add --open to open the browser too)"""

import sys
import threading
import webbrowser

import uvicorn

from app.api.routes import create_app
from app.config.settings import DATA_DIR, HOST, PORT, PROJECT, PROJECTS_DIR
from app.core import engine
from app.core.llm import JarvisBrain
from app.core.memory import Memory
from app.core.studio import Studio
from app.core.voice import Voice
from app.core.voiceid import VoiceID
from app.core.wake import WakeWord, check_wake_files


def main() -> None:
    """Load everything, then serve the page until Ctrl+C or the "Shut down" button."""
    if sys.stdout is None:  # Started by the desktop icon (pythonw): no window, so messages go to a file.
        (PROJECT / "logs").mkdir(exist_ok=True)
        sys.stdout = sys.stderr = open(PROJECT / "logs" / "server.log", "w", buffering=1, encoding="utf-8")
    check_wake_files()
    voice = Voice()
    voice_id = VoiceID(DATA_DIR)
    memory = Memory(DATA_DIR)
    memory.backup()  # One copy of the memory a day, in data/backups.
    # New files in data/knowledge are read in the background, so a big PDF does not slow the start.
    threading.Thread(target=memory.read_knowledge, daemon=True).start()
    with engine.running() as client:
        server = uvicorn.Server(uvicorn.Config(None, host=HOST, port=PORT, log_level="warning"))

        def shut_down() -> None:
            server.should_exit = True  # The server stops after answering, then the engine stops too.

        brain = JarvisBrain(client, memory, studio=Studio(client, memory, PROJECTS_DIR))
        threading.Thread(target=brain.warm_up, daemon=True).start()
        server.config.app = create_app(brain, voice, WakeWord, voice_id, shut_down)
        address = f"http://{HOST}:{PORT}"
        print(f"Open {address} in your browser. Ctrl+C = close")
        if "--open" in sys.argv:
            # Opened a moment later, when the server is already listening.
            threading.Timer(1.5, webbrowser.open, [address]).start()
        server.run()


if __name__ == "__main__":
    main()
