"""Draw the JARVIS icon and put a JARVIS shortcut on the desktop.  Run once: python make_shortcut.py"""

import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

PROJECT = Path(__file__).resolve().parent
ICON = PROJECT / "app" / "web" / "jarvis.ico"


def draw_icon() -> None:
    """A glowing core with three rings, like the circle on the JARVIS screen."""
    size = 256
    picture = Image.new("RGBA", (size, size), (2, 6, 10, 255))
    glow = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    pen = ImageDraw.Draw(glow)
    middle = size / 2
    for radius, width in ((112, 3), (88, 5), (64, 7)):
        pen.ellipse((middle - radius, middle - radius, middle + radius, middle + radius),
                    outline=(70, 232, 255, 255), width=width)
    pen.ellipse((middle - 36, middle - 36, middle + 36, middle + 36), fill=(154, 244, 255, 255))
    picture.alpha_composite(glow.filter(ImageFilter.GaussianBlur(9)))  # The glow...
    picture.alpha_composite(glow)                                       # ...and the sharp lines on top.
    picture.save(ICON, sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])


def make_shortcut() -> Path:
    """Ask Windows to make a shortcut to start_jarvis.bat on the desktop."""
    script = f"""
$shell = New-Object -ComObject WScript.Shell
$desktop = $shell.SpecialFolders('Desktop')
$link = $shell.CreateShortcut((Join-Path $desktop 'JARVIS.lnk'))
$link.TargetPath = '{PROJECT / "start_jarvis.bat"}'
$link.WorkingDirectory = '{PROJECT}'
$link.IconLocation = '{ICON}'
$link.WindowStyle = 7
$link.Description = 'Start JARVIS'
$link.Save()
Write-Output (Join-Path $desktop 'JARVIS.lnk')
"""
    result = subprocess.run(["powershell", "-NoProfile", "-Command", script], capture_output=True, text=True, check=True)
    return Path(result.stdout.strip())


if __name__ == "__main__":
    draw_icon()
    print(f"Icon: {ICON}")
    print(f"Shortcut: {make_shortcut()}")
