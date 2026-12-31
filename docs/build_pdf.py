"""Create the two PDF guides in docs from their HTML files.  Run: python docs/build_pdf.py"""

import html
import re
import subprocess
import tempfile
from pathlib import Path

DOCS = Path(__file__).resolve().parent
PROJECT = DOCS.parent
# The text of each guide, and the PDF it becomes: how the code works, and how to use JARVIS every day.
GUIDES = {"guide.html": "JARVIS_Guide.pdf", "start_guide.html": "JARVIS_Start_Guide.pdf"}
EDGE = Path("C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe")


def insert_code(match: re.Match) -> str:
    """Replace a {{code:file}} mark with the current content of that file."""
    code = (PROJECT / match[1]).read_text(encoding="utf-8")
    return f"<pre>{html.escape(code.strip())}</pre>"


def build(source_name: str, pdf_name: str) -> None:
    """Fill one guide with code and the project's address, then let Microsoft Edge print it to PDF."""
    pdf = DOCS / pdf_name
    guide = (DOCS / source_name).read_text(encoding="utf-8").replace("{{project}}", html.escape(str(PROJECT)))
    page = re.sub(r"\{\{code:(.+?)\}\}", insert_code, guide)
    pdf.unlink(missing_ok=True)  # So an old PDF is never mistaken for a new one.
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        source = Path(folder) / "guide.html"
        source.write_text(page, encoding="utf-8")
        subprocess.run(
            [EDGE, "--headless", "--disable-gpu", "--no-pdf-header-footer",
             f"--user-data-dir={folder}/edge", f"--print-to-pdf={pdf}", source.as_uri()],
            check=True, capture_output=True, timeout=120,
        )
    if not pdf.exists():
        raise SystemExit("Edge did not create the PDF. Close the PDF if it is open and try again.")
    print(f"Created {pdf}")


if __name__ == "__main__":
    for source_name, pdf_name in GUIDES.items():
        build(source_name, pdf_name)
