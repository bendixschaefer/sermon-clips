"""What both programs need: where ffmpeg is and the Gemini key.

Run: python3 tools.py        checks if everything is installed. No costs, sends nothing
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path


def find_ffmpeg():
    """The full version first: the normal one from Homebrew can't write subtitles."""
    places = [Path.home() / ".local/bin/ffmpeg", Path("/opt/homebrew/opt/ffmpeg-full/bin/ffmpeg"),
              Path("/usr/local/opt/ffmpeg-full/bin/ffmpeg"), Path(shutil.which("ffmpeg") or "/usr/local/bin/ffmpeg")]
    return next((place for place in places if place.is_file()), places[-1])


FFMPEG = find_ffmpeg()


def key():
    if os.environ.get("GEMINI_API_KEY"):
        return os.environ["GEMINI_API_KEY"].strip()
    file = Path.home() / ".claude/.env"
    for line in file.read_text().splitlines() if file.is_file() else []:
        name, _, value = line.strip().removeprefix("export ").partition("=")
        if name.strip() == "GEMINI_API_KEY" and value.strip().strip("\"'"):
            return value.strip().strip("\"'")
    sys.exit("The Gemini key is missing. Put this line into the file ~/.claude/.env:  GEMINI_API_KEY=your key")


def check():
    problems = []

    def say(good, what, fix):
        print(("OK      " if good else "MISSING ") + what + ("" if good else f"\n        {fix}"))
        if not good:
            problems.append(what)

    say(sys.platform == "darwin", "A Mac", "Finding the preacher in the picture only works on a Mac")
    install = "brew install ffmpeg-full"
    say(FFMPEG.is_file() and FFMPEG.with_name("ffprobe").is_file(), "ffmpeg and ffprobe", install)
    if FFMPEG.is_file():
        done = subprocess.run([FFMPEG, "-hide_banner", "-filters"], capture_output=True, text=True)
        have = {line.split()[1] for line in done.stdout.splitlines() if len(line.split()) > 2}
        need = {"subtitles", "zscale", "tonemap", "loudnorm", "sidechaincompress", "afftdn", "sendcmd"}
        say(need <= have, "ffmpeg can do subtitles, colours and sound",
            f"This one can't: {', '.join(sorted(need - have))}. Install the full version: {install}")
    done = subprocess.run(["xcode-select", "-p"], capture_output=True) if shutil.which("xcode-select") else None
    say(bool(done and done.returncode == 0), "Apple's command line tools (swift)", "xcode-select --install")
    try:
        key()
        say(True, "Gemini key (only that it's there, not that it works)", "")
    except SystemExit as error:
        say(False, "Gemini key", error)
    print("\nEverything is there." if not problems else f"\nStill missing: {len(problems)}")
    return not problems


if __name__ == "__main__":
    sys.exit(0 if check() else 1)
