"""Program 1: turns a sermon video into text with a time for every word.

Run: python3 transcribe.py <video> [--language de-DE or en-US] [--again]

Writes into sermons/<name of the video>/:
  transcript.json   every word and every sentence with start and end, for program 2
  transcript.txt    numbered sentences with times, for reading and picking moments
"""
import argparse
import base64
import json
import re
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

from tools import FFMPEG, key

HERE = Path(__file__).parent
URL = "https://generativelanguage.googleapis.com/v1beta/interactions"
MAX_SOUND = 70_000_000  # bytes. Google takes 100 MB per request, and the sound grows by a third on the way
SENTENCE_END = re.compile(r"[.!?…][\"'”“»«)]*$")
LONG_PAUSE = 2.0  # seconds without a word also end a sentence


def names():
    """names.txt has the Bible names, my-names.txt the own ones. That one stays out of git. Own names first, there is a limit."""
    files = [HERE / "my-names.txt", HERE / "names.txt"]
    lines = [line for file in files if file.is_file() for line in file.read_text().splitlines()]
    return [line.strip() for line in lines if line.strip() and not line.startswith("#")][:1000]


def sound_of(video):
    """Only the sound, small: one channel, enough quality for speech."""
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "sound.mp3"
        done = subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-i", video, "-vn", "-ac", "1",
                               "-ar", "16000", "-b:a", "48k", path], capture_output=True, text=True)
        if done.returncode:
            sys.exit(f"Could not read the sound of {video}:\n{done.stderr.strip()}")
        return path.read_bytes()


def ask_gemini(sound, language):
    config = {"custom_vocabulary": names(),
              "mode": {"type": "verbatim", "timestamp_granularities": ["word"]}}
    if language:
        config["language_codes"] = [language]
    body = {"model": "gemini-transcribe-1",
            "input": [{"type": "audio", "data": base64.b64encode(sound).decode(), "mime_type": "audio/mp3"}],
            "generation_config": {"transcription_config": config}}
    request = urllib.request.Request(URL, json.dumps(body).encode(),
                                     {"Content-Type": "application/json", "x-goog-api-key": key()})
    try:
        with urllib.request.urlopen(request, timeout=900) as answer:
            return json.load(answer)
    except urllib.error.HTTPError as error:
        sys.exit(f"Gemini said no ({error.code}): {error.read().decode()[:600]}")
    except (urllib.error.URLError, TimeoutError) as error:
        sys.exit(f"Could not reach Gemini: {error}")


def words_in(node):
    """Gemini hides the words deep in its answer. Find them wherever they are."""
    if isinstance(node, dict):
        if node.get("type") == "word_info" and "start_offset" in node:
            yield {"text": node["text"], "start": float(node["start_offset"].rstrip("s")),
                   "end": float(node["end_offset"].rstrip("s"))}
        for value in node.values():
            yield from words_in(value)
    elif isinstance(node, list):
        for value in node:
            yield from words_in(value)


def sentences_from(words):
    sentences, current = [], []
    for i, word in enumerate(words):
        current.append(word)
        last = i == len(words) - 1
        if last or SENTENCE_END.search(word["text"]) or words[i + 1]["start"] - word["end"] > LONG_PAUSE:
            sentences.append({"number": len(sentences) + 1, "start": current[0]["start"], "end": current[-1]["end"],
                              "text": " ".join(w["text"] for w in current)})
            current = []
    return sentences


def clock(seconds):
    return f"{int(seconds // 60):02d}:{int(seconds % 60):02d}"


def main():
    parser = argparse.ArgumentParser(description="Sermon video to text with times")
    parser.add_argument("video", type=Path)
    parser.add_argument("--language", help="de-DE or en-US. Without it Gemini finds out by itself")
    parser.add_argument("--again", action="store_true", help="transcribe again although a transcript exists")
    args = parser.parse_args()
    video = args.video.expanduser().resolve()
    if not video.is_file():
        sys.exit(f"There is no video at {video}")

    folder = HERE / "sermons" / video.stem
    saved = folder / "transcript.json"
    if saved.exists() and not args.again:
        if json.loads(saved.read_text())["video"] != str(video):
            sys.exit(f"{folder} belongs to another video with the same name. Rename one of them.")
        print(f"Already done, nothing sent to Google: {folder / 'transcript.txt'}")
        return

    sound = sound_of(video)
    if len(sound) > MAX_SOUND:
        sys.exit("The video is too long (over about 3 hours). Cut it down to the sermon first.")
    print(f"Sending {len(sound) / 1e6:.1f} MB of sound to Gemini ...")
    words = list(words_in(ask_gemini(sound, args.language)))
    if not words:
        sys.exit("Gemini heard no words in this video.")
    sentences = sentences_from(words)

    folder.mkdir(parents=True, exist_ok=True)
    saved.write_text(json.dumps({"video": str(video), "sentences": sentences, "words": words},
                                ensure_ascii=False, indent=1))
    (folder / "transcript.txt").write_text(
        "".join(f"{s['number']} [{clock(s['start'])}-{clock(s['end'])}] {s['text']}\n" for s in sentences))
    print(f"{len(words)} words, {len(sentences)} sentences, last word at {clock(words[-1]['end'])}: "
          f"{folder / 'transcript.txt'}")


if __name__ == "__main__":
    main()
