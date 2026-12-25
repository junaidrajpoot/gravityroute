# /// script
# requires-python = "==3.13.*"
# dependencies = ["kokoro-onnx==0.6.1", "pillow>=11", "imageio-ffmpeg>=0.6"]
# ///
"""Turn your script and your images into a narrated video.

uv run narrate.py start     tells Claude which questions to ask you
uv run narrate.py plan      numbers the sentences of your script and lists the images
uv run narrate.py make      makes the video; images follow each other by file name
uv run narrate.py make british man wide no music 1=shop.jpg 3=oven.mp4
                            the same with your choices: 3=oven.mp4 shows that clip
                            from sentence 3 on

The voice is Kokoro (Apache 2.0). It runs on this computer; nothing is uploaded.
The first run downloads the voice files once, about 142 MB.
"""

import hashlib
import io
import math
import os
import platform
import re
import subprocess
import sys
import urllib.request
import wave
from collections.abc import Iterator
from dataclasses import dataclass
from itertools import groupby
from pathlib import Path

import imageio_ffmpeg
import numpy as np
from kokoro_onnx import Kokoro
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

NATIVE = "cpython-3.13-macos-aarch64-none"
MODEL_URL = (
    "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.1/"
)
MODEL_FILES = {
    "kokoro-v1.0.int8.onnx": "ae315a79b623f244700e4afb9246c46a26066782e049ba174bf3ba433970ee9c",
    "voices-v1.0.bin": "bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d",
}
FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()
CACHE = Path.home() / ".cache" / "gravityroute-kokoro"
SHAPES = {"tall": (1080, 1920), "wide": (1920, 1080), "square": (1080, 1080)}
LANGUAGES = {
    "a": "en-us",
    "b": "en-gb",
    "e": "es",
    "f": "fr-fr",
    "i": "it",
    "p": "pt-br",
}
PHOTOS = (".jpg", ".jpeg", ".png", ".webp")
CLIPS = (".mp4", ".mov", ".webm", ".m4v")
FPS = 30
RATE = 24000
COMMAND = f'uv run "{Path(__file__).resolve()}"'
PAUSE = 0.35  # seconds of silence after each sentence
FADE = 0.4  # seconds of crossfade between images

QUESTIONS = """Your whole reply now is the message between the lines. Copy it, then stop. The user
has not answered yet: do not answer for the user, and use no tool.
---
{questions}

Please answer everything in one message.
---
When the user has answered, {then}run this with the Bash tool, with a timeout of
600000 and the choices of the user in place of the capital letters:
  {command} make VOICE SHAPE MUSIC
Example: {command} make british man wide no music"""
ASK_SCRIPT = """What should the voice say? Paste your script here, word for word."""
FOUND_SCRIPT = """I found your script in {name}: {count} sentences, from "{first}" to "{last}" Use it, or paste another one?"""
ASK_REST = (
    "I found these photos and clips: {media}. They appear in this order. If any are missing, add them to the folder now.",
    "Which voice: American woman, American man, British woman or British man?",
    "Which shape: tall (Shorts, Reels, TikTok), wide (YouTube) or square? With quiet background music, or no music?",
)
SAVE = """save the script that the user pasted, word for word, with the Write tool as
"{script}" (never write a script yourself). Then """
VOICES = {
    ("american", "woman"): "af_heart",
    ("american", "man"): "am_michael",
    ("british", "woman"): "bf_emma",
    ("british", "man"): "bm_george",
}
SPEAKER = r"(?:narrator|narration|voice[ -]?over|voice|v\.?o\.?|speaker|host|spoken(?: text)?|dialogue)"
ASIDE = r"\s*(?:\([^)]*\)|\[[^\]]*\])?\s*"
SPOKEN = re.compile(
    rf"^\[?{SPEAKER}(?: (?:text|script|audio))?\]?{ASIDE}[:\u2013\u2014]\s*(.*)",
    re.IGNORECASE,
)
SPOKEN_TITLE = re.compile(rf"^#*\s*\[?{SPEAKER}\]?{ASIDE}:?$", re.IGNORECASE)
NOTE = (
    r"(?:image|visuals?|video|photo|picture|footage|shot|camera|b-?roll|animation"
    r"|(?:background )?music|sound(?: effects?)?|sfx|audio|transition|duration|time"
    r"|setting|location|title|text(?: on[ -]screen| overlay)?|on[ -]screen(?: text)?"
    r"|overlay|caption|scene|action|notes?)"
)
UNSPOKEN = re.compile(
    rf"^(?:#|\[.*\]$|\(.*\)$|[-*_=]{{3,}}$|(?:scene|part)\s+\d+\b[^.!?]*$"
    rf"|{NOTE}\s*\d*{ASIDE}:|[\[(]?\d+:\d\d\s*(?:-|\u2013|\u2014|to)\s*\d+:\d\d[\])]?:?$)",
    re.IGNORECASE,
)


@dataclass
class Shot:
    """One image or clip and the seconds during which it is on screen."""

    path: Path
    start: float
    end: float


@dataclass
class Caption:
    text: str
    start: float
    end: float


def use_native_python() -> None:
    """An Intel Python on an Apple chip cannot run the voice: start again natively."""
    if sys.platform != "darwin" or platform.machine() != "x86_64":
        return
    chip = subprocess.run(
        ["/usr/sbin/sysctl", "-n", "hw.optional.arm64"], capture_output=True, text=True
    )
    if chip.stdout.strip() == "1" and "NARRATE_NATIVE" not in os.environ:
        command = ["uv", "run", "--python", NATIVE, *sys.argv]
        environment = os.environ | {"NARRATE_NATIVE": "1"}
        sys.exit(subprocess.run(command, env=environment).returncode)


def natural(path: Path) -> list[tuple[int, int, str]]:
    """Sort 2-bread before 10-door."""
    parts = [
        (digits, "".join(letters))
        for digits, letters in groupby(path.name.lower(), str.isdecimal)
    ]
    return [(0, int(part), "") if digits else (1, 0, part) for digits, part in parts]


def find_media(folder: Path) -> list[Path]:
    """The photos and clips in the folder, or else in the folders inside it."""
    for places in ([folder], sorted(f for f in folder.iterdir() if f.is_dir())):
        found = [
            f
            for place in places
            if not place.name.startswith(".") or place == folder
            for f in place.iterdir()
            if f.suffix.lower() in PHOTOS + CLIPS
            and not f.name.startswith(("narrated", "animated", "."))
        ]
        if found:
            return sorted(found, key=natural)
    return []


def find_script(folder: Path) -> Path:
    """script.txt, or the only text file in the folder whatever its name is."""
    script = folder / "script.txt"
    if script.is_file():
        return script
    texts = [
        f
        for f in folder.iterdir()
        if f.suffix.lower() in (".txt", ".md")
        and f.stem.lower() not in ("readme", "claude")
    ]
    named = [f for f in texts if "script" in f.stem.lower()] or texts
    return named[0] if len(named) == 1 else script


def table_lines(lines: list[str]) -> list[str]:
    """Turn the voice column of a table into "Voiceover:" lines."""
    result: list[str] = []
    column: int | None = None
    for line in lines:
        if not line.startswith("|"):
            column = None
            result.append(line)
            continue
        cells = [cell.strip(" *_`") for cell in line.strip("|").split("|")]
        titles = [n for n, cell in enumerate(cells) if SPOKEN_TITLE.match(cell)]
        if titles:
            column = titles[0]
        elif column is None:
            result.append(line)
        elif column < len(cells) and re.search(r"\w", cells[column]):
            result.append(f"Voiceover: {cells[column]}")
    return result


def spoken_blocks(text: str) -> list[str]:
    """What the voice says, one block for each scene or paragraph.

    A script with "Narrator:" or "Voiceover:" lines is spoken only there. Otherwise
    headings and notes such as [Image: a shop] are left out.
    """
    lines: list[tuple[bool, str]] = []
    for raw in table_lines([line.strip() for line in text.splitlines()]):
        line = re.sub(r"\*\*|__|`", "", raw).strip()
        plain = re.sub(r"^(?:[-*•+>]|\d{1,2}[.)])\s+", "", line).strip()
        # *Voiceover:* and _Visual_: are labels too.
        plain = re.sub(r"^[*_]([^*_]+)[*_]", r"\1", plain)
        lines.append((plain != line, plain))
    labelled = any(SPOKEN.match(line) or SPOKEN_TITLE.match(line) for _, line in lines)
    blocks: list[list[str]] = [[]]
    speaking = not labelled
    waiting = False  # The words of a label may start on a later line.
    for bullet, line in lines:
        said = SPOKEN.match(line)
        if said or SPOKEN_TITLE.match(line):
            blocks.append([])
            line = str(said[1]).strip() if said else ""
            speaking, waiting = True, not line
        elif UNSPOKEN.match(line) or (labelled and bullet and not waiting):
            blocks.append([])
            speaking, waiting = not labelled, False
            continue
        elif not line and not waiting:
            blocks.append([])
            speaking = not labelled
            continue
        if speaking and line:
            waiting = False
            before = blocks[-1][-1] if blocks[-1] else ""
            # A short line without a full stop is a sentence, not half of one.
            if (
                before
                and len(before) < 60
                and before[-1].isalnum()
                and line[:1].isupper()
            ):
                blocks[-1][-1] = f"{before}."
            blocks[-1].append(line)
    joined = [re.sub(r"\[[^\]]*\]", " ", " ".join(block)) for block in blocks]
    joined = [re.sub(r"\s+", " ", block).strip() for block in joined]
    # Quotation marks around a whole block are not part of the words.
    joined = [re.sub(r'^["“]([^"“”]*)["”]$', r"\1", block) for block in joined]
    return [block for block in joined if re.search(r"\w", block)]


def split_sentences(block: str) -> list[str]:
    """A new sentence starts after . ! ? unless it ended a short title."""
    pieces = re.split(
        r"(?<!\bMr\.)(?<!\bMs\.)(?<!\bDr\.)(?<!\bMrs\.)(?<!\bSt\.)"
        r"(?<=[.!?…])[\"')\]”\u2019]*\s+(?=[\"'(\[“\u2018]?[A-Z0-9À-Þ])",
        block,
    )
    return [piece for piece in pieces if re.search(r"\w", piece)]


def read_script(script: Path) -> tuple[list[str], list[int]]:
    """The sentences, and the number of the first sentence of each block."""
    sentences: list[str] = []
    firsts: list[int] = []
    for block in spoken_blocks(script.read_text(encoding="utf-8-sig")):
        firsts.append(len(sentences) + 1)
        sentences += split_sentences(block)
    return sentences, firsts


def show_plan(sentences: list[str], firsts: list[int], media: list[Path]) -> None:
    print("SENTENCES")
    for number, sentence in enumerate(sentences, start=1):
        print(f"  {number}. {sentence}")
    print("IMAGES AND CLIPS:", ", ".join(f.name for f in media))
    spread = " ".join(
        f"{number}={path.name}"
        for number, path in spread_media(media, len(sentences), firsts).items()
    )
    print(
        f"""
To choose the images yourself, change NUMBER=FILE: it shows that file from that
sentence on. Add the voice, the shape and "no music" if you like:
  {COMMAND} make american woman tall {spread}"""
    )


def spread_media(
    media: list[Path], sentences: int, firsts: list[int]
) -> dict[int, Path]:
    """One file per scene when the numbers match, or else an even share in order."""
    if len(firsts) == len(media):
        return dict(zip(firsts, media, strict=True))
    shown = media[:sentences]
    return {1 + i * sentences // len(shown): path for i, path in enumerate(shown)}


def download_voice() -> None:
    CACHE.mkdir(parents=True, exist_ok=True)
    for name, digest in MODEL_FILES.items():
        target = CACHE / name
        if target.is_file() and sha256(target) == digest:
            continue
        print(f"Downloading the voice, one time only: {name}", flush=True)
        part = target.with_suffix(".part")
        urllib.request.urlretrieve(MODEL_URL + name, part)
        if sha256(part) != digest:
            part.unlink()
            sys.exit(f"FAILED: {name} did not arrive correctly. Try again.")
        part.replace(target)


def sha256(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def speak(sentences: list[str], voice: str) -> tuple[np.ndarray, list[float]]:
    """The whole narration, and the second at which each sentence starts."""
    kokoro = Kokoro(
        str(CACHE / "kokoro-v1.0.int8.onnx"), str(CACHE / "voices-v1.0.bin")
    )
    if voice not in kokoro.get_voices():
        sys.exit(f"FAILED: there is no voice {voice}. Use af_heart or am_michael.")
    language = LANGUAGES.get(voice[0], "en-us")
    sound = [np.zeros(int(RATE * 0.4), np.float32)]
    starts: list[float] = []
    for number, sentence in enumerate(sentences, start=1):
        starts.append(sum(map(len, sound)) / RATE)
        samples, _ = kokoro.create(sentence, voice=voice, speed=1.0, lang=language)
        sound += [samples.astype(np.float32), np.zeros(int(RATE * PAUSE), np.float32)]
        print(f"Voice: sentence {number} of {len(sentences)}", flush=True)
    sound.append(np.zeros(int(RATE * 0.8), np.float32))
    voice_track = np.concatenate(sound)
    return voice_track / max(0.01, float(np.abs(voice_track).max())) * 0.85, starts


def make_captions(
    sentences: list[str], starts: list[float], end: float
) -> list[Caption]:
    """Short pieces of each sentence, timed by how long they are to say."""
    captions: list[Caption] = []
    for sentence, start, following in zip(
        sentences, starts, [*starts[1:], end - 0.8], strict=True
    ):
        pieces: list[str] = []
        for word in sentence.split():
            last = pieces[-1] if pieces else ""
            full = len(last) + len(word) > 26 or (len(last) > 12 and last[-1] in ",;:")
            if not pieces or full:
                pieces.append(word)
            else:
                pieces[-1] = f"{last} {word}"
        if len(pieces) > 1 and len(pieces[-1]) < 8 and len(pieces[-2]) < 27:
            pieces[-2:] = [f"{pieces[-2]} {pieces[-1]}"]  # No lonely last word.
        weights = [len(piece) + 4 for piece in pieces]
        moment, spoken = start, following - PAUSE - start
        for piece, weight in zip(pieces, weights, strict=True):
            length = spoken * weight / sum(weights)
            captions.append(Caption(piece, moment, moment + length))
            moment += length
    return captions


def make_music(total: int) -> np.ndarray:
    """Soft chords made here, so there is no music file to license."""
    track = np.zeros(total + RATE * 6, np.float32)
    chords = ((45, 57, 61, 64), (42, 54, 57, 61), (38, 54, 57, 62), (40, 56, 59, 64))
    length = 4 * RATE
    moment = np.arange(length + RATE * 2) / RATE
    shape = np.minimum(moment / 1.2, 1) * np.minimum((6 - moment) / 2.2, 1)
    for number in range(math.ceil(total / length)):
        begin = number * length
        for note in chords[number % 4]:
            wave_form = np.sin(2 * np.pi * 440 * 2 ** ((note - 69) / 12) * moment)
            track[begin : begin + len(moment)] += (wave_form * shape * 0.25).astype(
                np.float32
            )
    track = track[:total]
    fade = np.minimum(np.arange(total) / RATE, (total - np.arange(total)) / RATE / 3)
    return track * np.clip(fade, 0, 1).astype(np.float32)


def load_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for name in (
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        "arialbd.ttf",
        "DejaVuSans-Bold.ttf",
        "LiberationSans-Bold.ttf",
    ):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default(size)


def photo_frames(
    path: Path, size: tuple[int, int], count: int, turn: int
) -> Iterator[Image.Image]:
    """A slow zoom. A photo of another shape lies on a blurred copy of itself."""
    width, height = size
    with Image.open(path) as opened:
        photo = ImageOps.exif_transpose(opened).convert("RGB")
    cover = max(width / photo.width, height / photo.height)
    fit = min(width / photo.width, height / photo.height)
    if cover / fit > 1.5:
        back = ImageOps.fit(photo, (width // 8, height // 8)).filter(
            ImageFilter.GaussianBlur(6)
        )
        scene = Image.blend(back.resize(size), Image.new("RGB", size), 0.45)
        front = photo.resize(
            (round(photo.width * fit), round(photo.height * fit)),
            Image.Resampling.LANCZOS,
        )
        scene.paste(front, ((width - front.width) // 2, (height - front.height) // 2))
    else:
        scene = ImageOps.fit(photo, size, Image.Resampling.LANCZOS)
    for number in range(count):
        done = number / max(1, count - 1)
        zoom = 1 + 0.08 * (done if turn % 2 == 0 else 1 - done)
        w, h = width / zoom, height / zoom
        box = ((width - w) / 2, (height - h) / 2, (width + w) / 2, (height + h) / 2)
        yield scene.resize(size, Image.Resampling.BILINEAR, box=box)


def clip_frames(
    path: Path, size: tuple[int, int], count: int, turn: int
) -> Iterator[Image.Image]:
    """The clip in its own shape; a short one starts again. Its sound is not used."""
    width, height = size
    look = [FFMPEG, "-loglevel", "error", "-i", str(path), "-frames:v", "1"]
    look += ["-f", "image2pipe", "-c:v", "png", "-"]
    first = subprocess.run(look, capture_output=True).stdout
    if not first:
        sys.exit(f"FAILED: {path.name} cannot be read as a video.")
    with Image.open(io.BytesIO(first)) as frame:
        shape = (width / height) / (frame.width / frame.height)
    fill = f"scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height}"
    if max(shape, 1 / shape) > 1.5:  # As with photos: show all of it, not a slice.
        small = f"{width // 8 // 2 * 2}:{height // 8 // 2 * 2}"
        fill = (
            f"split[a][b];[a]scale={small}:force_original_aspect_ratio=increase,"
            f"crop={small},gblur=sigma=6,scale={width}:{height},"
            "colorlevels=romax=0.55:gomax=0.55:bomax=0.55[back];"
            f"[b]scale={width}:{height}:force_original_aspect_ratio=decrease[front];"
            "[back][front]overlay=(W-w)/2:(H-h)/2"
        )
    command = [FFMPEG, "-loglevel", "error", "-stream_loop", "-1", "-i", str(path)]
    command += ["-an", "-vf", f"{fill},fps={FPS}", "-frames:v", str(count)]
    command += ["-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    reader = subprocess.Popen(command, stdout=subprocess.PIPE)
    assert reader.stdout is not None
    last: Image.Image | None = None
    try:
        for _ in range(count):
            data = reader.stdout.read(width * height * 3)
            if len(data) == width * height * 3:
                last = Image.frombytes("RGB", size, data)
            if last is None:
                sys.exit(f"FAILED: {path.name} cannot be read as a video.")
            yield last
    finally:
        reader.kill()
        reader.wait()


def draw_caption(text: str, size: tuple[int, int], place: float | None) -> Image.Image:
    width, height = size
    layer = Image.new("RGBA", size)
    pen = ImageDraw.Draw(layer)
    points = round(min(width, height) * 0.062)
    font = load_font(points)
    while pen.textlength(text, font=font) > width * 0.88 and points > 20:
        points -= 4
        font = load_font(points)
    pen.text(
        (width / 2, height * (place or (0.76 if height > width else 0.86))),
        text,
        font=font,
        anchor="mm",
        fill="white",
        stroke_width=max(3, points // 9),
        stroke_fill=(0, 0, 0, 230),
    )
    return layer


def render(
    shots: list[Shot],
    captions: list[Caption],
    size: tuple[int, int],
    seconds: float,
    sound: Path,
    target: Path,
    caption_place: float | None = None,
) -> None:
    total = round(seconds * FPS)
    command = [
        FFMPEG,
        "-y",
        "-loglevel",
        "error",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
    ]
    command += [
        "-s",
        f"{size[0]}x{size[1]}",
        "-r",
        str(FPS),
        "-i",
        "-",
        "-i",
        str(sound),
    ]
    command += [
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "20",
        "-pix_fmt",
        "yuv420p",
    ]
    command += [
        "-c:a",
        "aac",
        "-b:a",
        "160k",
        "-movflags",
        "+faststart",
        "-shortest",
        str(target),
    ]
    writer = subprocess.Popen(command, stdin=subprocess.PIPE)
    assert writer.stdin is not None
    fade = round(FADE * FPS)
    streams: list[tuple[int, int, Iterator[Image.Image]]] = []
    for turn, shot in enumerate(shots):
        first, last = round(shot.start * FPS), min(total, round(shot.end * FPS) + fade)
        source = clip_frames if shot.path.suffix.lower() in CLIPS else photo_frames
        streams.append((first, last, source(shot.path, size, last - first, turn)))
    layers = [(round(c.start * FPS), round(c.end * FPS), c.text) for c in captions]
    shown, layer = "", None
    for number in range(total):
        picture: Image.Image | None = None
        for first, last, frames in streams:
            if first <= number < last:
                fresh = next(frames)
                if picture is None:
                    picture = fresh
                else:
                    picture = Image.blend(
                        picture, fresh, min(1, (number - first + 1) / fade)
                    )
        assert picture is not None
        text = next((t for a, b, t in layers if a <= number < b), "")
        if text != shown:
            shown, layer = (
                text,
                draw_caption(text, size, caption_place) if text else None,
            )
        if layer is not None:
            picture = picture.copy()
            picture.paste(layer, (0, 0), layer)
        writer.stdin.write(picture.tobytes())
        if number and number % (FPS * 10) == 0:
            print(f"Picture: {number // FPS} of {total // FPS} seconds", flush=True)
    writer.stdin.close()
    if writer.wait():
        sys.exit("FAILED: the video could not be written.")


def make(
    folder: Path,
    sentences: list[str],
    firsts: list[int],
    media: list[Path],
    words: list[str],
) -> None:
    choices = dict(word.split("=", 1) for word in words if "=" in word)
    said = re.findall(
        r"[a-z]+", " ".join(w for w in words if not w[0].isdigit()).lower()
    )
    accent = "british" if {"british", "uk", "english"} & set(said) else "american"
    speaker = "man" if {"man", "male"} & set(said) else "woman"
    voice = choices.get("voice", "")
    if "_" not in voice:
        voice = VOICES[accent, speaker]
    shape = next((name for name in SHAPES if name in said), "tall")
    silent = re.search(
        r"no music|without music|music (?:no|none|off)\b", " ".join(said)
    )
    names = {f.name.lower(): f for f in media}
    order = {int(k): v for k, v in choices.items() if k.isdigit()}
    if unknown := [v for v in order.values() if v.lower() not in names]:
        sys.exit(
            f"STOP. Not in this folder: {', '.join(unknown)}. Here are: {', '.join(names)}"
        )
    picked = {n: names[v.lower()] for n, v in order.items() if 1 <= n <= len(sentences)}
    picked = dict(sorted(picked.items())) or spread_media(media, len(sentences), firsts)
    if unused := [f.name for f in media if f not in picked.values()]:
        print("Note: not used in the video:", ", ".join(unused))

    download_voice()
    narration, starts = speak(sentences, voice)
    seconds = len(narration) / RATE
    numbers = list(picked)
    moments = [0.0, *(starts[n - 1] - PAUSE / 2 for n in numbers[1:]), seconds]
    shots = [
        Shot(path, moments[i], moments[i + 1]) for i, path in enumerate(picked.values())
    ]
    mix = narration
    if not silent:
        mix = narration + make_music(len(narration)) * 0.09
    sound = CACHE / "narration.wav"
    with wave.open(str(sound), "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(RATE)
        file.writeframes((np.clip(mix, -1, 1) * 32767).astype("<i2").tobytes())
    target = folder / f"narrated-{shape}.mp4"
    captions = make_captions(sentences, starts, seconds)
    render(shots, captions, SHAPES[shape], seconds, sound, target)
    print(
        f"DONE: {target} ({seconds:.0f} seconds, {target.stat().st_size / 1e6:.1f} MB)"
    )


def find_folder(step: str) -> Path:
    """The folder of the user, also when Claude runs this inside the skill folder."""
    here, skill = Path.cwd().resolve(), Path(__file__).resolve().parent
    note = CACHE / "last-folder.txt"
    if here != skill or find_media(here):
        CACHE.mkdir(parents=True, exist_ok=True)
        note.write_text(str(here), encoding="utf-8")
        return here
    if step != "start" and note.is_file():
        last = Path(note.read_text(encoding="utf-8"))
        if last.is_dir():
            return last
    sys.exit(
        "NEXT STEP, for Claude only: this ran in the folder of the skill, not in the "
        f"folder of the user. Do not use cd. Run exactly this: {COMMAND} start"
    )


def main() -> None:
    words = sys.argv[1:] or ["make"]
    folder = find_folder(words[0])
    script = find_script(folder)
    sentences, firsts = read_script(script) if script.is_file() else ([], [])
    media = find_media(folder)
    if words[0] == "start":
        first = ASK_SCRIPT
        if sentences:
            first = FOUND_SCRIPT.format(
                name=script.name,
                count=len(sentences),
                first=sentences[0],
                last=sentences[-1],
            )
        names = ", ".join(f.name for f in media) or "nothing yet"
        asked = [first, *(question.format(media=names) for question in ASK_REST)]
        print(
            QUESTIONS.format(
                questions="\n".join(f"{n}. {q}" for n, q in enumerate(asked, start=1)),
                then="" if sentences else SAVE.format(script=folder / "script.txt"),
                command=COMMAND,
            )
        )
        return
    if not sentences:
        print(
            f"""NEXT STEP: there is no script in the folder yet.
Did the user paste a script in this chat? Then save it now, word for word, with the
Write tool as "{folder / "script.txt"}" and run the same command again.
Did the user not paste one? Then ask for it and stop. Never write one yourself."""
        )
        return
    if not media:
        sys.exit(
            "STOP. There are no photos (JPG, PNG, WEBP) or clips (MP4) in this folder. Ask the user to add them."
        )
    if words[0] == "plan":
        show_plan(sentences, firsts, media)
    elif words[0] == "make":
        make(folder, sentences, firsts, media, words[1:])
    else:
        sys.exit("STOP. Use: start, plan or make.")


if __name__ == "__main__":
    use_native_python()
    main()
