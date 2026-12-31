"""Starts the AI engine (llama.cpp) with JARVIS and stops it afterwards."""

import os
import secrets
import socket
import subprocess
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

import httpx

from app.config.settings import CONTEXT_SIZE, ENGINE_FILE, MODEL_FILE, PROJECT

CHECK_SECONDS = 3   # How often JARVIS looks whether the engine is still running.
LONGEST_WAIT = 60   # When the engine keeps stopping, the time between two tries grows up to this.


def free_port() -> int:
    """Ask Windows for a port that nobody is using."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def start(port: int, key: str, log_file: Path, mode: str) -> subprocess.Popen:
    """Start the engine program. Its messages go to the log file."""
    with log_file.open(mode) as log:
        return subprocess.Popen(
            [ENGINE_FILE, "--model", MODEL_FILE, "--ctx-size", str(CONTEXT_SIZE),
             "--swa-full",  # Lets Gemma reuse what it read before. Without it every answer starts much later.
             "--cache-ram", "512",  # MB for earlier conversations. The default (8192) would fill this laptop.
             # Measured here: these three bring the engine from 5.0 GB to 3.1 GB of RAM, at the same speed.
             "--cache-type-k", "q8_0", "--cache-type-v", "q8_0", "--ubatch-size", "128", "--no-repack",
             "--parallel", "1", "--host", "127.0.0.1", "--port", str(port)],
            env={**os.environ, "LLAMA_API_KEY": key}, stdout=log, stderr=log,
        )


@contextmanager
def running() -> Iterator[httpx.Client]:
    """Run the engine while the `with` block is active. Gives a connection to it."""
    for file in (ENGINE_FILE, MODEL_FILE):
        if not file.exists():
            raise SystemExit(f"Missing file: {file}")

    port = free_port()
    key = secrets.token_hex()  # A new password each time, so only JARVIS can use the engine.
    log_file = PROJECT / "logs" / "engine.log"
    log_file.parent.mkdir(exist_ok=True)

    print("Loading the AI model...")
    process = start(port, key, log_file, "w")
    client = httpx.Client(
        base_url=f"http://127.0.0.1:{port}",
        headers={"Authorization": f"Bearer {key}"},
        timeout=httpx.Timeout(10, read=600),  # A laptop without a GPU can be slow to begin.
        trust_env=False,  # Never send local messages through a proxy.
    )
    tried_again = False
    try:
        while not is_ready(client):
            if process.poll() is not None:
                print(f"The AI engine stopped with code {process.returncode}.")
                if tried_again:
                    raise SystemExit(f"The AI engine does not start. Details: {log_file}")
                tried_again = True  # It once stopped for no visible reason, and started well the next time.
                process = start(port, key, log_file, "a")
            time.sleep(0.5)
        closing = threading.Event()
        watcher = threading.Thread(target=watch, args=(process, lambda: start(port, key, log_file, "a"), closing), daemon=True)
        watcher.start()
        try:
            yield client
        finally:
            closing.set()  # First the watcher, or it would start the engine again.
            watcher.join()
    finally:
        client.close()
        process.terminate()  # Does nothing when it has already stopped.
        process.wait()


def watch(process: subprocess.Popen, start_again: Callable[[], subprocess.Popen], closing: threading.Event) -> None:
    """Start the engine again whenever it stops while JARVIS is open. It keeps its port and password,
    so the rest of JARVIS notices nothing. Stops the engines it started when JARVIS closes."""
    first, wait = process, CHECK_SECONDS
    while not closing.wait(wait):
        if process.poll() is None:
            wait = CHECK_SECONDS
            continue
        print(f"{time.strftime('%Y-%m-%d %H:%M:%S')} The AI engine stopped with code {process.returncode}. Starting it again...")
        wait = min(wait * 2, LONGEST_WAIT)
        try:
            process = start_again()
        except OSError as error:  # Windows could not start the program now. The next round tries again.
            print(f"The AI engine could not be started: {error}")
    if process is not first:
        process.terminate()
        process.wait()


def is_ready(client: httpx.Client) -> bool:
    """Tell whether the model has finished loading."""
    try:
        return client.get("/health").status_code == 200
    except httpx.HTTPError:
        return False
