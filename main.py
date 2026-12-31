"""Talk to JARVIS in the terminal.  Run: python main.py"""

from app.config.settings import DATA_DIR
from app.core import engine
from app.core.llm import BrainError, JarvisBrain
from app.core.memory import CATEGORIES, Memory


def talk(jarvis: JarvisBrain) -> None:
    """Read messages and print answers until the user leaves."""
    while True:
        text = input("\nYou: ").strip()
        if not text:
            continue
        if text.lower() == "/exit":
            return
        if text.lower() == "/clear":
            jarvis.clear()
            print("JARVIS: Conversation cleared.")
            continue
        if text.lower() == "/memory":
            facts = jarvis.memory.facts
            print("JARVIS: " + ("\n- ".join(["What I remember:", *(f"[{CATEGORIES[f['category']]}] {f['text']}"
                                                                    for f in facts)])
                                if facts else "I do not remember anything yet."))
            continue

        print("JARVIS: ", end="", flush=True)
        try:
            for piece in jarvis.chat(text):
                print(piece, end="", flush=True)
            print()
        except BrainError as error:
            print(error)


def main() -> None:
    """Start the AI engine, then the conversation."""
    print("=" * 50)
    print("  J.A.R.V.I.S  PERSONAL AI")
    print("=" * 50)
    try:
        with engine.running() as client:
            print("Ready. Commands: /clear = new conversation, /memory = what I remember, /exit = close")
            print('Say "interview shuru karo" for the intro interview.')
            talk(JarvisBrain(client, Memory(DATA_DIR)))
    except (KeyboardInterrupt, EOFError):
        pass
    print("\nJARVIS: Goodbye!")


if __name__ == "__main__":
    main()
