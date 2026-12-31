"""All JARVIS settings live here, so no other file needs editing to change them."""

from pathlib import Path

PROJECT = Path(__file__).resolve().parents[2]

# The program that runs the AI model, and the model itself.
ENGINE_FILE = PROJECT / "engine" / "llama-server.exe"
# Gemma writes better Urdu. For faster but weaker answers use "Llama-3.2-3B-Instruct-Q4_K_M.gguf".
MODEL_FILE = PROJECT / "models" / "llm" / "gemma-3-4b-it-Q4_K_M.gguf"

# How much text the model can read at once, in tokens (a token is about 4 English letters).
CONTEXT_SIZE = 8192

# How many recent messages the model sees: at least 12, at most 17. The oldest ones are dropped
# 6 at a time, so for most questions the engine can reuse its work on the earlier messages (much faster).
HISTORY_LIMIT = 12
HISTORY_STEP = 6

# The longest answer, in tokens (about 200 words). Short answers come faster and sound natural.
MAX_ANSWER_TOKENS = 300

# 0 to 1. Lower = calmer and more exact answers, higher = more varied but more mistakes.
TEMPERATURE = 0.3

# Permanent memory: data/jarvis.db (your notes), data/knowledge (your files), data/history.json.
DATA_DIR = PROJECT / "data"
MAX_FACTS = 5000
# Only the notes that fit the question go with it, at most this many letters. The model reads about
# 15 to 20 tokens a second here, so 1200 letters (about 300 tokens) cost up to 20 seconds. Keep it small.
NOTES_CHARS = 1200
ABOUT_ME_CHARS = 2500  # For questions about yourself ("what do you know about me?").
MAX_IMPORT_CHARS = 20000  # The longest text you can paste into "Tell JARVIS about you" at once.
KNOWLEDGE_TYPES = (".txt", ".md", ".pdf", ".docx")  # Files JARVIS can read in data/knowledge.
FILE_NOTE_CHARS = 600  # Files are cut into notes of this size.
BACKUPS_KEPT = 8  # One copy of jarvis.db a day is kept in data/backups, the newest 8.
INTERVIEW_MINUTES = 10  # An interview left alone this long ends, so a later message is not taken as an answer.
SAVED_MESSAGES = 60  # Shown again in the browser after a restart.

# Video projects: one folder each. JARVIS plans the script with this many spoken words a minute.
PROJECTS_DIR = PROJECT / "projects"
WORDS_PER_MINUTE = 120

# The voice of the videos: Microsoft's free online voices. Without internet, Piper's male voice speaks.
# A Hindi voice (hi-IN-...) gets the Urdu script in Hindi letters. Others: hi-IN-SwaraNeural, ur-PK-AsadNeural, ur-PK-UzmaNeural.
VIDEO_VOICES = {"Urdu": "hi-IN-MadhurNeural", "English": "en-US-AndrewNeural"}
# The look of the slides. The colours are for: background, a lighter part of it, text, lines, and points.
VIDEO_FONT = "Times New Roman"
VIDEO_COLOURS = {"back": "#0b1526", "panel": "#1b3354", "text": "#f6f3ea", "accent": "#f0b83c", "second": "#37c48f"}
EDGE_FILE = Path("C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe")  # Draws the slides, hidden.

# Speech to text (Whisper) and the voices that speak (Piper).
WHISPER_DIR = PROJECT / "models" / "faster-whisper-small"
PIPER_DIR = PROJECT / "models" / "piper"
VOICES = {
    ("male", "en"): "en_US-ryan-medium.onnx",
    ("female", "en"): "en_US-amy-medium.onnx",
    ("male", "ur"): "ur_PK-fasih-medium.onnx",
    ("female", "ur"): "ur_PK-aegis_female-medium.onnx",
}

# Laptop control: how long JARVIS waits for your "yes" before it forgets the question.
APPROVAL_SECONDS = 120

# The "Hey JARVIS" wake word (openWakeWord). The browser sends the microphone here all the time.
WAKE_DIR = PROJECT / "models" / "wakeword"
WAKE_MODEL = "hey_jarvis_v0.1.onnx"
WAKE_HELPERS = ("melspectrogram.onnx", "embedding_model.onnx")  # They turn sound into numbers.
WAKE_THRESHOLD = 0.5  # 0 to 1. Higher = fewer false wake-ups, but you may need to speak more clearly.

# Voice ID: recognises your voice, so other people cannot command JARVIS by voice.
VOICEID_MODEL = PROJECT / "models" / "voiceid" / "wespeaker_en_voxceleb_resnet34_LM.onnx"
VOICEID_THRESHOLD = 0.45  # 0 to 1. In tests one voice matched itself at 0.66-0.77, others at 0.2 or less. Ignored? Try 0.35.

# The longest recording the browser may send, in bytes (about 10 minutes of speech).
MAX_AUDIO_BYTES = 5_000_000

# 127.0.0.1 means only this laptop can connect. Login must exist before the phone connects.
HOST = "127.0.0.1"
PORT = 8000
