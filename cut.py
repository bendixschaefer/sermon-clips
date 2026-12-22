"""Program 2: cuts the approved clips, makes them vertical, adds subtitles and music.

Run: python3 cut.py "<name of the sermon folder>" [--music <file>] [--stills] [--show] [--questions]

Reads   sermons/<name>/transcript.json   from program 1
        sermons/<name>/clips.json        the approved clips:
          {"language": "en" or "de",
           "clips": [{"from": 41, "to": 47, "title": "Keep the song", "look": "close" or "wide",
                      "questions": ["easy start", "go deeper", "for this week"]}]}
          The picture follows the preacher by itself, separately after every camera change.
          "position": 0 (left edge) to 1 (right edge) holds it still for the whole clip.
          "shots": {"2": [[5.0, 0.49, 0.45], [9.0, 0.55, 0.45]]} says where the preacher is in shot 2: second in the
          clip, x from the left, y from the top. Needed where the preacher is tiny or others stand in front.
Writes  Finished/<name>/                 one video per clip and the questions, ready for the small group leaders
        sermons/<name>/finished.json     which files this program wrote, so that it never deletes any others
--show   only prints the exact words, the length and the sentences around each clip
--questions only writes the questions again, without cutting
--stills only lists the shots of each clip and saves one picture per shot: a frame per second, four per row, with a
         line at every tenth of the width and height
"""
import argparse
import json
import math
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from tools import FFMPEG

HERE = Path(__file__).parent
FONT, FONT_FILE = "Nimbus Sans", HERE / "font/NimbusSans-Bold.otf"
# size: letters, line: most characters per line, height: where the middle of the text sits (0 top, 1 bottom)
LOOKS = {"close": {"size": 120, "line": 14, "height": 0.74},
         "wide": {"size": 72, "line": 24, "height": 0.74}}
AIR_BEFORE, AIR_AFTER = 0.25, 0.5  # seconds of space around the words
PAUSE = 0.6  # a longer pause always starts a new subtitle
LOOKS_PER_SECOND = 5  # how often the preacher is looked for
SWAY = 0.03  # the picture stands still while the preacher moves less than this part of the width
CALM = 0.4  # seconds. Higher: the picture follows more slowly and smoothly
NEW_SHOT = 0.5  # how different two pictures must be for a camera change. Real ones scored 0.98 and up, movement 0.31 at most
FAR = 0.12  # a shot is far away if bodies are narrower than this part of the width
FAR_ZOOM = 1.6  # far shots are enlarged by this much
# file name, the line on top, the three kinds of questions
WORDS = {"en": ("Questions.txt", "Three questions per clip, from easy to deep. Pick what fits your group, one can be enough.",
                ("Easy start", "Go deeper", "For this week")),
         "de": ("Fragen.txt", "Drei Fragen pro Clip, von leicht bis tief. Nimm, was zu deiner Gruppe passt, eine kann reichen.",
                ("Zum Einstieg", "Tiefer", "Für diese Woche"))}
QUALITY, MOST = 23, 28  # picture quality (lower: better and bigger) and the most megabytes per clip, for phones
VOICE, MUSIC = -16, -20  # loudness in LUFS. Music further down (-24) is quieter
# Deep bass is only rumbling: phones can't play it, but it counts as loudness and covers the voice
MUSIC_CLEAN = "highpass=f=90:p=2,highpass=f=90:p=2"
# without hum and room noise, less boom, clearer consonants. For voices recorded from far away
VOICE_CLEAN = ("highpass=f=90:p=2,highpass=f=90:p=2,afftdn=nr=10:nf=-50:tn=1,"
               "equalizer=f=250:t=q:w=1:g=-3,equalizer=f=3000:t=q:w=0.8:g=5")


def run(*args, folder=None):
    done = subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-y", *map(str, args)],
                          cwd=folder, capture_output=True, text=True)
    if done.returncode:
        sys.exit(f"ffmpeg failed:\n{done.stderr.strip()[-1500:]}")


def load(folder):
    for name in ("transcript.json", "clips.json"):
        if not (folder / name).is_file():
            sys.exit(f"{folder / name} is missing")
    transcript = json.loads((folder / "transcript.json").read_text())
    plan = json.loads((folder / "clips.json").read_text())
    clips, language = plan["clips"], plan.get("language", "en")
    if language not in WORDS:
        sys.exit(f"clips.json: language has to be one of {', '.join(WORDS)}")
    if not Path(transcript["video"]).is_file():
        sys.exit(f"The video is gone: {transcript['video']}")
    last = len(transcript["sentences"])
    for i, clip in enumerate(clips, 1):
        clip.setdefault("look", "close")
        if not 1 <= clip["from"] <= clip["to"] <= last:
            sys.exit(f"Clip {i}: sentences {clip['from']} to {clip['to']} don't exist, there are {last}")
        if clip["look"] not in LOOKS:
            sys.exit(f"Clip {i}: look has to be one of {', '.join(LOOKS)}")
        if not 0 <= clip.get("position", 0.5) <= 1:
            sys.exit(f"Clip {i}: position has to be between 0 and 1")
    return transcript, clips, language


def times(transcript, clip):
    """Start and end with a little air, but never into the words next to the clip."""
    first, last = transcript["sentences"][clip["from"] - 1], transcript["sentences"][clip["to"] - 1]
    before = max((w["end"] for w in transcript["words"] if w["end"] <= first["start"]), default=0)
    after = min((w["start"] for w in transcript["words"] if w["start"] >= last["end"]), default=last["end"] + 9)
    return (max(first["start"] - AIR_BEFORE, (before + first["start"]) / 2),
            min(last["end"] + AIR_AFTER, (last["end"] + after) / 2))


def people_in(video, start, length):
    """Everybody in the picture, LOOKS_PER_SECOND times a second: (second, [(x, y, width of the body)])."""
    with tempfile.TemporaryDirectory() as folder:
        run("-ss", f"{start:.6f}", "-t", f"{length:.6f}", "-i", video,
            "-vf", f"fps={LOOKS_PER_SECOND},scale=960:-2", Path(folder) / "%05d.jpg")
        done = subprocess.run(["swift", HERE / "people.swift", folder], capture_output=True, text=True)
    if done.returncode:
        sys.exit(f"Looking for people failed:\n{done.stderr.strip()[-1500:]}")
    looks = []
    for i, line in enumerate(done.stdout.splitlines()):
        parts = [(p[0], *map(float, p.split(",")[1:])) for p in line.split()[1:]]
        faces = [p[1:] for p in parts if p[0] == "F"]
        people = []
        for _, x, y, width in (p for p in parts if p[0] == "B"):
            own = min((f for f in faces if abs(f[0] - x) < width / 2), key=lambda f: abs(f[0] - x), default=None)
            if own:  # between face and body, so a stretched out arm doesn't push the face out of the picture
                faces.remove(own)
                x = (x + own[0]) / 2
            people.append((x, y, width))
        people += [(x, y + width, width * 2.7) for x, y, width in faces]  # a body is about 2.7 faces wide
        looks.append((i / LOOKS_PER_SECOND, people))
    return looks


def camera_changes(video, start, length):
    """Numbers of the pictures that start a new shot."""
    wide, high = 48, 27
    done = subprocess.run([FFMPEG, "-loglevel", "error", "-ss", f"{start:.6f}", "-t", f"{length:.6f}", "-i", video, "-vf",
                           f"scale={wide}:{high}:flags=area,format=gray", "-f", "rawvideo", "-"], capture_output=True)
    size, changes = wide * high, [0]
    pictures = [done.stdout[i:i + size] for i in range(0, len(done.stdout), size)]
    for i in range(1, len(pictures)):
        mean = sum(pictures[i]) / size
        contrast = max(4, math.sqrt(sum((x - mean) ** 2 for x in pictures[i]) / size))
        if sum(abs(x - y) for x, y in zip(pictures[i - 1], pictures[i])) / size / contrast > NEW_SHOT:
            changes.append(i)
    return changes, len(pictures)


def shots_in(video, start, length, rate):
    """The shots of a clip: first picture, picture after the last, far or not, looks at the people in it."""
    looks = people_in(video, start, length)
    changes, count = camera_changes(video, start, length)

    def near_share(some):
        sizes = [max(p[2] for p in people) for _, people in some if people]
        return sum(size >= FAR for size in sizes) / len(sizes) if sizes else 0

    # a soft crossfade has no hard change. It shows when everybody is suddenly far away, or close
    for first, after in zip(changes[:], changes[1:] + [count]):
        inside = [look for look in looks if first <= look[0] * rate < after]
        window = 2 * LOOKS_PER_SECOND
        jumps = [(abs(near_share(inside[i - window:i]) - near_share(inside[i:i + window])), -i)
                 for i in range(window, len(inside) - window)]
        if jumps and max(jumps)[0] >= 0.8:
            i = -max(jumps)[1]
            was_near = near_share(inside[i - window:i]) > 0.5
            same = [second for second, people in inside if people and (near_share([(0, people)]) > 0.5) == was_near]
            other = [second for second, people in inside if people and (near_share([(0, people)]) > 0.5) != was_near]
            later = [second for second in other if second >= inside[i][0]]
            if later:  # halfway between the last look at the old shot and the first at the new one
                last = max((second for second in same if second < later[0]), default=later[0])
                changes.append(round((last + later[0]) / 2 * rate))
    changes.sort()
    shots = []
    for first, after in zip(changes, changes[1:] + [count]):
        inside = [look for look in looks if first <= look[0] * rate < after]
        shots.append({"first": first, "after": after, "far": near_share(inside) < 0.5, "looks": inside})
    return shots


def preacher_in(looks):
    """Picks one person through a close shot: large, and never jumping. [(second, x, y)]"""
    looks = [look for look in looks if look[1]]
    if not looks:
        return []
    largest = max(p[2] for _, people in looks for p in people)
    best = [[(1 - p[2] / largest, None) for p in looks[0][1]]]
    for (_, before), (_, people) in zip(looks, looks[1:]):
        row = []
        for p in people:
            cost, i = min((best[-1][i][0] + 4 * abs(p[0] - q[0]), i) for i, q in enumerate(before))
            row.append((cost + 1 - p[2] / largest, i))
        best.append(row)
    i = min(range(len(best[-1])), key=lambda i: best[-1][i][0])
    path = []
    for (second, people), row in zip(reversed(looks), reversed(best)):
        path.append((second, people[i][0], people[i][1]))
        i = row[i][1]
    return path[::-1]


def camera_path(seen, times):
    """The middle of the crop at each of the times. Like a calm camera operator: ignores swaying, starts and stops softly."""
    held, middle = [], seen[0][1]
    for second, x in seen:
        middle = min(max(middle, x - SWAY), x + SWAY)
        held.append((second, middle))
    path = []
    for t in times:
        weights = [(math.exp(-((t - second) / CALM) ** 2 / 2) + 1e-12 / (1 + abs(t - second)), x) for second, x in held]
        path.append(sum(w * x for w, x in weights) / sum(w for w, _ in weights))
    return path


def between(points, column, t):
    """Straight line between the points given by hand."""
    before = max((p for p in points if p[0] <= t), default=points[0], key=lambda p: p[0])
    after = min((p for p in points if p[0] >= t), default=points[-1], key=lambda p: p[0])
    part = (t - before[0]) / (after[0] - before[0]) if after[0] > before[0] else 0
    return before[column] + (after[column] - before[column]) * part


def aim(clip, shots, rate):
    """Where the crop looks in every picture: [(x, y)]. Every shot gets its own path, so nothing slides across a change."""
    path = []
    for number, shot in enumerate(shots, 1):
        times = [i / rate for i in range(shot["first"], shot["after"])]
        points = clip.get("shots", {}).get(str(number))
        seen = preacher_in(shot["looks"])
        if points:
            steps = [times[0] + i / LOOKS_PER_SECOND for i in range(int((times[-1] - times[0]) * LOOKS_PER_SECOND) + 1)]
            seen = [(t, between(points, 1, t), between(points, 2, t)) for t in steps]
        elif shot["far"] or not seen:
            everybody = [p for _, people in shot["looks"] for p in people] or [(0.5, 0.5, 0)]
            seen = [(times[0], *(sorted(p[i] for p in everybody)[len(everybody) // 2] for i in (0, 1)))]
            print(f"{clip['title']}, shot {number} ({times[0]:.1f} to {times[-1]:.1f} s): can't tell who the preacher is, "
                  "the picture shows the middle of the group. Set \"shots\" for it.")
        path += zip(camera_path([(t, x) for t, x, _ in seen], times), camera_path([(t, y) for t, _, y in seen], times))
    return path


def pictures_per_second(video):
    done = subprocess.run([FFMPEG.with_name("ffprobe"), "-v", "error", "-select_streams", "v:0", "-show_entries",
                           "stream=r_frame_rate", "-of", "csv=p=0", video], capture_output=True, text=True)
    try:
        over, under = done.stdout.strip().strip(",").split("/")
        return int(over) / int(under)
    except (ValueError, ZeroDivisionError):
        sys.exit(f"Could not read the frame rate of {video}:\n{done.stderr.strip()}")


def is_hdr(video):
    done = subprocess.run([FFMPEG.with_name("ffprobe"), "-v", "error", "-select_streams", "v:0", "-show_entries",
                           "stream=color_transfer", "-of", "csv=p=0", video], capture_output=True, text=True)
    return done.stdout.strip().strip(",") in ("arib-std-b67", "smpte2084")


def crop_commands(name, path, rate):
    """One crop position for every single picture. Fewer would make the picture stagger."""
    return "".join(f"{max(0, (i - 0.5) / rate):.4f} {name} x 'clip(iw*{x:.6f}-ow/2,0,iw-ow)', "
                   f"{name} y 'clip(ih*{y:.6f}-oh/2,0,ih-oh)';\n" for i, (x, y) in enumerate(path))


def two_lines(words, limit):
    """The words on one line, or on two lines of similar length. None if they don't fit."""
    options = [[" ".join(words)]] + [[" ".join(words[:i]), " ".join(words[i:])] for i in range(1, len(words))]
    fitting = [lines for lines in options if max(map(len, lines)) <= limit]
    if not fitting:
        return [words[0]] if len(words) == 1 else None  # one very long word has to stay whole
    return min(fitting, key=lambda lines: (len(lines), max(map(len, lines))))


def subtitles(words, look):
    """Groups of words that fit the look, each with start, end and lines."""
    limit, phrases = look["line"], [[]]

    def shown(group):
        return [re.sub(r"[.,;:…]+$", "", w["text"]).upper() for w in group]

    for word in words:
        last = phrases[-1][-1] if phrases[-1] else None
        if last and (word["start"] - last["end"] > PAUSE or re.search(r"[.!?;:…]$", last["text"])):
            phrases.append([])
        phrases[-1].append(word)

    def divide(phrase):
        """As few subtitles as possible, all about equally long, so no word is left over at the end."""
        best = {len(phrase): (0, 0, [])}  # from this word on: (number of subtitles, unevenness, subtitles)
        for i in reversed(range(len(phrase))):
            options = []
            for j in range(i + 1, len(phrase) + 1):
                if two_lines(shown(phrase[i:j]), limit) is None:
                    break
                count, uneven, rest = best[j]
                letters = len(" ".join(shown(phrase[i:j])))
                comma = 0 if phrase[j - 1]["text"].endswith(",") or j == len(phrase) else 150  # better to break at a comma
                options.append((count + 1, uneven + letters ** 2 + comma, [phrase[i:j]] + rest))
            best[i] = min(options, key=lambda option: option[:2])
        return best[0][2]

    groups = [group for phrase in phrases if phrase for group in divide(phrase)]
    result = []
    for i, group in enumerate(groups):
        end = group[-1]["end"] + 0.2
        if i + 1 < len(groups) and groups[i + 1][0]["start"] - group[-1]["end"] <= PAUSE:
            end = groups[i + 1][0]["start"]
        result.append((group[0]["start"], end, two_lines(shown(group), limit)))
    return result


def subtitle_file(groups, start, look):
    def stamp(seconds):
        hundredths = max(0, round((seconds - start) * 100))
        return f"{hundredths // 360000}:{hundredths // 6000 % 60:02d}:{hundredths // 100 % 60:02d}.{hundredths % 100:02d}"

    lines = ["[Script Info]", "ScriptType: v4.00+", "PlayResX: 1080", "PlayResY: 1920", "WrapStyle: 2", "",
             "[V4+ Styles]",
             "Format: Name, Fontname, Fontsize, PrimaryColour, Bold, BorderStyle, Outline, Shadow, Alignment",
             f"Style: Text,{FONT},{look['size']},&H00FFFFFF,-1,1,0,0,5",
             f"Style: Glow,{FONT},{look['size']},&H30000000,-1,1,{look['size'] / 8:.0f},0,5", "",
             "[Events]", "Format: Layer, Start, End, Style, Text"]
    y = round(1920 * look["height"])
    for begin, end, text in groups:
        text = r"\N".join(text).replace("{", "(").replace("}", ")")
        # a wide, blurred dark copy underneath keeps white letters readable, even on a white shirt
        lines.append(f"Dialogue: 0,{stamp(begin)},{stamp(end)},Glow,{{\\pos(540,{y + 2})\\blur14}}{text}")
        lines.append(f"Dialogue: 1,{stamp(begin)},{stamp(end)},Text,{{\\pos(540,{y})}}{text}")
    return "\n".join(lines) + "\n"


def exact_times(transcript, clip):
    start, end = times(transcript, clip)
    rate = pictures_per_second(transcript["video"])
    # start just before a picture, never halfway between two: otherwise crop positions land on the wrong picture
    start = max(0, (math.floor(start * rate) - 0.25) / rate)
    return start, end - start, rate


def sound_chain(length, music):
    """The voice, cleaned and equally loud everywhere, and the music under it, a little quieter while somebody speaks."""
    same = "aresample=48000,aformat=channel_layouts=stereo"
    voice = f"[0:a:0]{same},{VOICE_CLEAN},loudnorm=I={VOICE}:TP=-1.5,{same}"
    if not music:
        return voice
    return (f"{voice},asplit=2[voice][listen];[1:a:0]{same},{MUSIC_CLEAN},atrim=0:{length:.3f},loudnorm=I={MUSIC}:TP=-3,{same}[music];"
            "[music][listen]sidechaincompress=threshold=0.05:ratio=2:attack=80:release=700,"
            f"afade=t=in:d=1,afade=t=out:st={max(0, length - 1.5):.3f}:d=1.5[quiet];"
            "[voice][quiet]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.89:level=0")


def cut(transcript, clip, music, target):
    start, length, rate = exact_times(transcript, clip)
    end = start + length
    look = LOOKS[clip["look"]]
    first, last = transcript["sentences"][clip["from"] - 1], transcript["sentences"][clip["to"] - 1]
    words = [w for w in transcript["words"] if first["start"] <= w["start"] and w["end"] <= last["end"]]
    if "position" in clip:
        shots, path = [], [(clip["position"], 0.5)] * (int(length * rate) + 2)
    else:
        shots = shots_in(transcript["video"], start, length, rate)
        path = aim(clip, shots, rate)
    far = "+".join(f"between(t,{(s['first'] - 0.5) / rate:.4f},{(s['after'] - 0.5) / rate:.4f})" for s in shots if s["far"])
    # iPhone HDR to normal colours, otherwise they look pale
    colours = ("zscale=t=linear:npl=203,format=gbrpf32le,zscale=p=bt709,"
               "tonemap=mobius:param=0.8:desat=0:peak=4.9,zscale=p=bt709:t=bt709:m=bt709:r=tv,format=yuv420p,") if is_hdr(transcript["video"]) else ""

    def crop(name):
        x, y = path[0]
        return (f"sendcmd=f={name}.txt,crop@{name}=w=1080:h=1920:x='clip(iw*{x:.6f}-ow/2,0,iw-ow)':"
                f"y='clip(ih*{y:.6f}-oh/2,0,ih-oh)':exact=1")

    # enlarge first, then crop: that way the crop moves in steps of one finished pixel
    picture = f"[0:v:0]{colours}scale=1080:1920:force_original_aspect_ratio=increase:flags=lanczos,setsar=1"
    if far:  # a second, enlarged picture is laid over the first one during the far shots
        picture += (f",split[a][b];[a]{crop('near')}[near];[b]scale=iw*{FAR_ZOOM}:-2:flags=lanczos,setsar=1,{crop('far')}[far];"
                    f"[near][far]overlay=enable='{far}'")
    else:
        picture += f",{crop('near')}"
    picture += ",subtitles=text.ass:fontsdir=.,format=yuv420p[picture]"
    sound = sound_chain(length, music)
    inputs = ["-ss", f"{start:.6f}", "-t", f"{length:.6f}", "-i", transcript["video"]]
    if music:
        inputs += ["-stream_loop", "-1", "-i", music]
    with tempfile.TemporaryDirectory() as folder:
        shutil.copy(FONT_FILE, folder)  # without this, another font would be used without a warning
        (Path(folder) / "text.ass").write_text(subtitle_file(subtitles(words, look), start, look))
        for name in ("near", "far"):
            (Path(folder) / f"{name}.txt").write_text(crop_commands(f"crop@{name}", path, rate))
        bits = f"{min(4500, int(MOST * 8000 / length - 200))}k"  # 200: the sound and a little reserve
        run(*inputs, "-filter_complex", f"{picture};{sound}[sound]", "-map", "[picture]", "-map", "[sound]",
            "-t", f"{length:.3f}", "-c:v", "libx264", "-preset", "medium", "-crf", QUALITY, "-maxrate", bits,
            "-bufsize", bits, "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", target, folder=folder)
    return length


def write_questions(out, name, clips, language):
    file, top, kinds = WORDS[language]
    lines = [name, top]
    for i, clip in enumerate(clips, 1):
        lines += ["", f"{i}. {clip['title']}"] + [f"{kind}: {q}" for kind, q in zip(kinds, clip["questions"])]
    (out / file).write_text("\n".join(lines) + "\n")
    return file


def main():
    parser = argparse.ArgumentParser(description="Cuts the approved clips")
    parser.add_argument("sermon", help="name of the folder in sermons/")
    parser.add_argument("--music", type=Path, help="music file for all clips")
    parser.add_argument("--stills", action="store_true", help="only list the shots and save pictures of them")
    parser.add_argument("--show", action="store_true", help="only print the words of each clip")
    parser.add_argument("--questions", action="store_true", help="only write the questions again")
    args = parser.parse_args()
    folder = HERE / "sermons" / args.sermon
    transcript, clips, language = load(folder)
    music = args.music and args.music.expanduser().resolve()
    if music and not music.is_file():
        sys.exit(f"There is no music at {music}")

    if args.show:
        sentences = transcript["sentences"]
        for i, clip in enumerate(clips, 1):
            start, end = times(transcript, clip)
            first, last = clip["from"] - 1, clip["to"]
            print(f"\n{i}. {clip['title']}: {int(start // 60)}:{int(start % 60):02d}, {end - start:.0f} seconds")
            print("   before:", " ".join(s["text"] for s in sentences[max(0, first - 3):first]) or "-")
            print("   CLIP:  ", " ".join(s["text"] for s in sentences[first:last]))
            print("   after: ", " ".join(s["text"] for s in sentences[last:last + 3]) or "-")
        return

    if args.stills:
        (folder / "stills").mkdir(exist_ok=True)
        for old in (folder / "stills").glob("clip*.jpg"):
            old.unlink()
        for i, clip in enumerate(clips, 1):
            start, length, rate = exact_times(transcript, clip)
            print(f"{i}. {clip['title']}, {length:.1f} seconds")
            for number, shot in enumerate(shots_in(transcript["video"], start, length, rate), 1):
                begin, end = shot["first"] / rate, shot["after"] / rate
                rows = max(1, math.ceil((end - begin) / 4))
                run("-ss", f"{start + begin:.3f}", "-t", f"{end - begin:.3f}", "-i", transcript["video"], "-vf",
                    f"fps=1:start_time=0:round=up,scale=640:-2,drawgrid=w=iw/10:h=ih/10:c=yellow@0.4,eq=gamma=1.6,tile=4x{rows}", "-frames:v", "1",
                    folder / "stills" / f"clip{i}-shot{number}.jpg")
                print(f"   shot {number}: {begin:.1f} to {end:.1f} s, {'FAR, set where the preacher is' if shot['far'] else 'close, followed by itself'}")
        print(f"Pictures are in {folder / 'stills'}")
        return

    for i, clip in enumerate(clips, 1):
        if len(clip.get("questions", [])) != 3:
            sys.exit(f"Clip {i} needs three questions in clips.json")
    out = HERE / "Finished" / args.sermon
    out.mkdir(parents=True, exist_ok=True)
    if args.questions:
        print(f"Done: {out / write_questions(out, args.sermon, clips, language)}")
        return
    record = folder / "finished.json"
    for old in json.loads(record.read_text()) if record.is_file() else []:  # clips of an earlier round
        (out / old).unlink(missing_ok=True)
    made = []
    for i, clip in enumerate(clips, 1):
        name = re.sub(r"[^\w -]", "", clip["title"]).strip() or "clip"
        made.append(f"{i} {name}.mp4")
        record.write_text(json.dumps(made, ensure_ascii=False))
        length = cut(transcript, clip, music, out / made[-1])
        print(f"{made[-1]}: {length:.1f} seconds")
    write_questions(out, args.sermon, clips, language)
    print(f"Done: {out}")


if __name__ == "__main__":
    main()
