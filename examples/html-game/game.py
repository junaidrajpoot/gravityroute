# /// script
# requires-python = ">=3.12"
# ///
"""Turn an idea into a tested 2D game in one HTML file.

uv run game.py start                    tells Claude which questions to ask you
uv run game.py plan maze easy phone     tells Claude how to write game.json
uv run game.py build                    makes the game, plays it and saves it

Claude only describes the game: the hero, the enemies, the items and the rules. A
finished engine runs it, and a robot plays it in a hidden Chrome or Edge window before
you get it. Nothing is uploaded.
"""

import contextlib
import http.server
import json
import re
import subprocess
import sys
import tempfile
import threading
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import override

HERE = Path(__file__).resolve().parent
# Installed, all files lie together. In the repository save.py has its own example.
sys.path.append(str(HERE.parent / "video-maker"))

import save  # noqa: E402

type Json = str | int | float | bool | list[Json] | dict[str, Json] | None

COMMAND = f'uv run "{Path(__file__).resolve()}"'
SLOT = "let game = null; // THE GAME GOES HERE"

# Every kind of game: what it is, and the words in an idea that point to it.
KINDS = {
    "dodger": (
        "move in every direction, collect things and get away from enemies. Also the best"
        " choice when nothing else fits",
        "dodge avoid escape survive survival eat eats steal steals swim"
        " swims zombie zombies away chase chases explore",
    ),
    "runner": (
        "run by yourself, jump over things, slide under signs",
        "run runs running runner endless cactus dino dinosaur hurdle jump jumps slide slides",
    ),
    "flyer": ("tap to fly through gaps", "fly flying flappy bird plane helicopter"),
    "shooter": (
        "seen from above, shoot what comes down, boss at the end",
        "shoot shooter shooting space spaceship alien galaxy laser boss",
    ),
    "platformer": (
        "run and jump over platforms to a flag",
        "platform platforms platformer mario adventure climb climbs roof roofs jump jumps",
    ),
    "maze": (
        "find everything in a maze while others look for you",
        "maze labyrinth pacman pac ghost dungeon",
    ),
    "catcher": ("catch what falls down", "catch catches catching fall falling basket"),
    "racer": (
        "drive on a road and overtake",
        "race racer racing car taxi truck drive driving road traffic overtake",
    ),
    "bricks": (
        "ball and paddle, hit everything",
        "brick bricks breakout ball paddle arkanoid",
    ),
    "snake": ("eat and grow longer", "snake worm grow"),
    "quiz": (
        "questions with four answers",
        "quiz question questions trivia learn answer math",
    ),
    "memory": ("find the pairs of cards", "memory pairs cards remember"),
    "clicker": (
        "tap, chop, pop or hit the right things quickly, not the wrong ones",
        "click clicker chop slice hit tap tapping whack mole pop reaction",
    ),
    "match": (
        "swap to make three in a row",
        "match match3 three row candy swap puzzle",
    ),
    "tower": (
        "place helpers beside a path to stop enemies",
        "tower defence defense defend protect guard castle base path wave stop",
    ),
    "slingshot": (
        "aim and shoot at targets on blocks",
        "slingshot angry catapult throw aim cannon physics knock knocks",
    ),
}
# Points that finish a game of these kinds. The others end by themselves.
TARGETS = {
    "runner": 450,
    "flyer": 330,
    "shooter": 520,
    "dodger": 700,
    "catcher": 360,
    "racer": 450,
    "clicker": 420,
}
PLACES = (
    "forest, space, sea, city, desert, snow, candy, night, volcano, farm, home, sky"
)
GIFTS = {
    "shield": "shield",
    "slow": "⏰",
    "double": "star",
    "magnet": "🧲",
    "life": "heart",
}
CARDS = ["🍎", "🍌", "🍇", "🍓", "🍋", "🥝", "🍒", "🍍", "🥕", "🌽", "🍄", "🌻"]
SWEETS = ["🍬", "🍭", "🍩", "🧁", "🍫", "🍪", "🍓", "🍰", "🍒", "🍦", "🍯", "🍇"]

QUESTIONS = """NEXT STEP: send the user this message with all 5 questions, word for word. Then stop.
---
To make your game, I need five answers:

1. What is your game about? Who is the hero, what does the hero collect, and who are the
   enemies? One sentence is enough. (I make 2D games, not 3D worlds, online multiplayer
   or very big games.)
2. Characters: shall I draw them, or do you want your own pictures? For your own, copy
   them into this folder before you answer: hero.png, enemy1.png, enemy2.png, item1.png,
   item2.png. {photos}
3. How difficult: easy, medium or hard?
4. Where will you play it: phone or computer?
5. Which style: cartoon (bright and friendly) or neon (glowing lines in the dark)?

Please answer everything in one message.
---
FOR CLAUDE ONLY: never answer these questions yourself. Later, when the user has answered,
choose the ONE kind of game that fits the idea best and run this with the Bash tool:
  {command} plan KIND DIFFICULTY DEVICE STYLE IDEA
KIND is one of these words:
{kinds}
DIFFICULTY is easy, medium or hard. DEVICE is phone or computer. STYLE is cartoon or
neon. IDEA is the idea of the user in one sentence, without quotation marks or apostrophes.
Example: {command} plan maze easy phone neon a mouse looks for cheese
If the idea needs 3D, online multiplayer or a huge world, tell the user in one sentence
that this skill makes smaller 2D games, and choose the kind that comes closest."""
PLAN = """NEXT STEP: describe the game. Use the Write tool once to save this file:
"{target}"
It is JSON in exactly this format. Replace every word in capitals:
{format}

{help}
The looks. Take a name from this list whenever one fits, because these are drawn and move:
  {drawn}
For anything else use ONE emoji character, for example for food. Hero, good and bad
things all look different and come from the user's idea.
{own}Do not write any code: the engine is finished.
Then run this with the Bash tool and a timeout of 600000:
  {command} build"""
OWN_PICTURES = """The user has these pictures: {names}. Use the file name as the look of the hero, a good
or a bad thing. Files that start with hero, enemy, item or card are used by themselves.
"""
COMMON = """{{
  "title": "AT MOST 4 WORDS",
  "story": "ONE SHORT SENTENCE THAT SAYS WHAT THE PLAYER HAS TO DO.",
  "place": "PLACE",
  "hero": "CHARACTER",
{more}
}}"""
THINGS = """  "good": [ { "look": "THING", "points": 10 }, { "look": "THING", "points": 20 } ],
  "bad": [ { "look": "CHARACTER", "speed": "normal" }, { "look": "CHARACTER", "speed": "fast" } ],
  "powers": [ { "gives": "shield" } ]"""
THINGS_HELP = """place     {places}
good      1 to 4 things to collect, points 5 to 50
bad       1 to 4 enemies or obstacles: what the hero jumps over, avoids or fights.
          Never the same look as a good thing. speed: slow, normal, fast. size: small, normal, big.
          "hits": 2 needs two hits. "follows": true runs after the hero
powers    0 to 3 things that help. gives: shield, slow, double, magnet, life"""
CARDS_MORE = '  "cards": [ "EMOJI", "EMOJI", ... ]'
CARDS_HELP = """place     {places}
cards     exactly 10 different emoji that fit the idea and are easy to tell apart"""
QUIZ_MORE = """  "questions": [
    { "ask": "QUESTION?", "right": "RIGHT ANSWER", "wrong": [ "WRONG", "WRONG", "WRONG" ] }
  ]"""
QUIZ_HELP = """place     {places}
questions exactly 9, from easy to difficult. Only facts that you are completely sure of.
          Answers have at most 5 words. Exactly one answer is right"""
MOVE = ("the arrow keys or the mouse", "a finger that you drag")
TAP = ("Space, or a click", "a tap")
CLICK = ("a click", "a tap")
CONTROLS = {
    "runner": (
        "Jump with {}. Again in the air makes a second jump.",
        (
            "Space, and slide under the signs with the Down key",
            "a tap on the right side, and slide under the signs by holding the left side",
        ),
    ),
    "flyer": ("Fly up with {}, and go through the gaps.", TAP),
    "shooter": ("Move with {}. Shooting works by itself.", MOVE),
    "platformer": (
        "Move and jump with {}. Jump on enemies to beat them and reach the flag.",
        ("the arrow keys and Space", "the buttons on the screen"),
    ),
    "dodger": ("Move in every direction with {}.", MOVE),
    "maze": (
        "Move with {}. Collect everything, then go to the door.",
        ("the arrow keys", "swipes"),
    ),
    "catcher": ("Move left and right with {}.", MOVE),
    "racer": ("Steer left and right with {}.", MOVE),
    "bricks": ("Move the paddle with {} and keep the ball in the game.", MOVE),
    "snake": (
        "Turn with {}. Eat, and don't hit walls or yourself.",
        ("the arrow keys", "swipes"),
    ),
    "quiz": ("Choose the right answer with {} before the time is up.", CLICK),
    "memory": ("Turn two cards with {} and find all pairs.", CLICK),
    "clicker": ("Hit the good things with {}, not the bad ones.", CLICK),
    "match": (
        "Swap two neighbours with {} to get three in a row.",
        ("two clicks", "a swipe"),
    ),
    "tower": (
        "Place helpers beside the path with {}. The same on a helper makes it stronger.",
        CLICK,
    ),
    "slingshot": ("Pull back, aim and let go with {}.", ("the mouse", "a finger")),
}
DONE = """
FOR CLAUDE ONLY: tell the user the name of the file, that a double-click opens it, and
this: {how} {extra}Then ask what to change.
For a change, edit "{target}" with the Edit tool and run {command} build again. It can
also have: "lives": 1 to 6, "levels": 1 to 6, "difficulty", "screen": "tall" or "wide",
"style": "neon" or "cartoon", "shoots": true (runner, dodger, platformer), "boss": "CHARACTER" (shooter).
New pictures in the folder (hero.png, enemy1.png, item1.png) are used by the next build.
For another kind of game, run {command} plan KIND."""

TESTER = """<script>
(async () => {
  let report = { errors: [], runs: [], pictures: [] };
  function play(robot, seconds, start, pictures) {
    seed = start; begin(); let steps = 0;
    while (state == "play" && steps < seconds * 60) {
      if (robot) { input.left = input.right = input.up = input.down = false; mode.bot(); }
      else if (steps % 20 == 0) { ["left", "right", "up", "down"].forEach(k => { input[k] = random() < 0.35; }); input.press = pick(["up", "left", "right", "down"]); input.tap = { x: between(0, W), y: between(100, H) }; input.release = { dx: between(-200, 60), dy: between(-60, 200) }; }
      step(1 / 60); if (steps % 30 == 0) draw(); steps++;
      if (pictures && [150, 900, 2400].includes(steps)) report.pictures.push(canvas.toDataURL("image/jpeg", 0.8));
    }
    draw(); return { won: state == "over" && won, over: state == "over", score, level, seconds: Math.round(steps / 60) };
  }
  try {
    draw(); report.pictures.push(canvas.toDataURL("image/jpeg", 0.8));
    for (let n = 1; n <= 4; n++) report.runs.push(play(true, 420, n * 7919, n == 1));
    report.careless = [1, 2, 3].map(n => play(false, 240, n * 104729));
    // Losing, starting again and real keys have to work in every game.
    begin(); lives = 1; safe = 0; shield = false; hurt(W / 2, H / 2); if (state != "over" || won) report.errors.push("the game does not end without lives");
    draw(); clock = 1; click(W / 2, H / 2); if (state != "play" || score != 0 || lives != (game.lives || 3)) report.errors.push("the game does not start again");
    let press = (kind, x, y) => { let r = canvas.getBoundingClientRect(); canvas.dispatchEvent(new PointerEvent(kind, { pointerId: 7, clientX: r.left + x * r.width / W, clientY: r.top + y * r.height / H, bubbles: true })); };
    state = "menu"; press("pointerdown", W / 2, H / 2); if (state != "play") report.errors.push("a click on Play does not start the game"); press("pointerup", W / 2, H / 2); press("pointerdown", W - 125, 44); if (state != "pause") report.errors.push("the pause button does not work"); press("pointerdown", W / 2, H / 2); if (state != "play") report.errors.push("the game does not go on after a pause");
    dispatchEvent(new KeyboardEvent("keydown", { code: "ArrowLeft" })); if (!input.left) report.errors.push("the keys do not work"); dispatchEvent(new KeyboardEvent("keyup", { code: "ArrowLeft" }));
  } catch (e) { report.errors.push(String(e && e.stack || e)); }
  await fetch("/report", { method: "POST", body: JSON.stringify(report) });
})();
</script>"""


# Makes pictures small. A plain background becomes transparent, a photo becomes round.
SHRINKER = """<!DOCTYPE html><script>
(async () => {
  let result = [];
  for (let n = 0; n < COUNT; n++) try {
    let view = await createImageBitmap(await (await fetch("/" + n)).blob()), k = Math.min(1, 320 / Math.max(view.width, view.height)), w = Math.round(view.width * k), h = Math.round(view.height * k);
    let canvas = document.createElement("canvas"), ctx = canvas.getContext("2d"); canvas.width = w; canvas.height = h; ctx.drawImage(view, 0, 0, w, h);
    let image = ctx.getImageData(0, 0, w, h), d = image.data, at = (x, y) => (y * w + x) * 4, corners = [at(1, 1), at(w - 2, 1), at(1, h - 2), at(w - 2, h - 2)];
    let far = (a, b) => Math.abs(d[a] - d[b]) + Math.abs(d[a + 1] - d[b + 1]) + Math.abs(d[a + 2] - d[b + 2]);
    let solid = true; for (let i = 3; i < d.length; i += 4) if (d[i] < 200) { solid = false; break; }
    if (solid) {
      let plain = corners.every(c => far(c, corners[0]) < 45), gone = 0;
      if (plain) {
        let seen = new Uint8Array(w * h), stack = [], back = [d[corners[0]], d[corners[0] + 1], d[corners[0] + 2]]; for (let x = 0; x < w; x++) stack.push([x, 0], [x, h - 1]); for (let y = 0; y < h; y++) stack.push([0, y], [w - 1, y]);
        while (stack.length) { let [x, y] = stack.pop(); if (x < 0 || y < 0 || x >= w || y >= h || seen[y * w + x]) continue; let i = at(x, y); if (Math.abs(d[i] - back[0]) + Math.abs(d[i + 1] - back[1]) + Math.abs(d[i + 2] - back[2]) > 70) continue; seen[y * w + x] = 1; gone++; stack.push([x + 1, y], [x - 1, y], [x, y + 1], [x, y - 1]); }
        if (gone > w * h * 0.1 && gone < w * h * 0.95) { for (let i = 0; i < seen.length; i++) if (seen[i]) d[i * 4 + 3] = 0; ctx.putImageData(image, 0, 0); } else gone = 0;
      }
      if (!gone) { let size = Math.min(w, h), round = document.createElement("canvas"), c = round.getContext("2d"); round.width = round.height = size; c.beginPath(); c.arc(size / 2, size / 2, size / 2 - 3, 0, 7); c.save(); c.clip(); c.drawImage(canvas, (size - w) / 2, (size - h) / 2); c.restore(); c.lineWidth = 6; c.strokeStyle = "#fff"; c.stroke(); canvas = round; }
    }
    result.push(canvas.toDataURL("image/webp", 0.9));
  } catch (e) { result.push(""); }
  await fetch("/", { method: "POST", body: JSON.stringify(result) });
})();
</script>"""


class GameError(Exception):
    """A mistake in game.json that Claude has to correct."""


@dataclass
class Report:
    """What the robot found out."""

    errors: list[str] = field(default_factory=list)
    wins: int = 0
    runs: int = 0
    seconds: int = 0
    scores: list[int] = field(default_factory=list)
    careless_lost: bool = False
    pictures: list[str] = field(default_factory=list)


def note_path(folder: Path) -> Path:
    """Where the choices of the user for this folder are remembered."""
    name = re.sub(r"\W+", "-", str(folder)).strip("-")[-120:]
    return Path.home() / ".cache" / "gravityroute-games" / f"{name}.txt"


def read_choices(folder: Path) -> list[str]:
    note = note_path(folder)
    return note.read_text(encoding="utf-8").split() if note.is_file() else []


def kind_of(words: list[str]) -> str:
    """The kind that was named, unless the idea clearly says something else."""
    named = next((word for word in words if word in KINDS), "")
    idea = {word.removesuffix("s") for word in words if word != named}
    points = {
        kind: len(idea & {hint.removesuffix("s") for hint in hints.split()})
        for kind, (_, hints) in KINDS.items()
    }
    best = max(points, key=lambda kind: points[kind])
    # Small models like the first names in the list, whatever the idea is.
    if named and points[named] >= points[best]:
        return named
    return best if points[best] else "dodger"


def plan(folder: Path, said: list[str]) -> None:
    words = words_in(" ".join(said))
    old = read_choices(folder)
    level = next((w for w in (*words, *old) if w in ("easy", "medium", "hard")), "easy")
    phone = {"phone", "mobile", "tall", "portrait", "android", "iphone"}
    desk = {"computer", "desktop", "wide", "laptop", "pc", "landscape", "browser"}
    screen = next(
        ("tall" if w in phone else "wide" for w in (*words, *old) if w in phone | desk),
        "wide",
    )
    glowing = {"neon", "glow", "glowing", "cyberpunk", "synthwave"}
    style = next(
        (
            "neon" if w in glowing else w
            for w in (*words, *old)
            if w in glowing | {"cartoon"}
        ),
        "cartoon",
    )
    kind = kind_of(words)
    note = note_path(folder)
    note.parent.mkdir(parents=True, exist_ok=True)
    note.write_text(f"{kind} {level} {screen} {style}", encoding="utf-8")
    more, text = THINGS, THINGS_HELP
    if kind in ("memory", "match"):
        more, text = CARDS_MORE, CARDS_HELP
    elif kind == "quiz":
        more, text = QUIZ_MORE, QUIZ_HELP
    elif kind == "shooter":
        more += ',\n  "boss": "CHARACTER"'
        text += "\nboss      the big enemy at the end"
    photos = find_photos(folder)
    print(
        PLAN.format(
            target=folder / "game.json",
            format=COMMON.format(more=more),
            help=text.format(places=PLACES),
            drawn=", ".join(DRAWN),
            own=OWN_PICTURES.format(names=", ".join(photos)) if photos else "",
            command=COMMAND,
        )
    )


# Names that small models use and Unicode calls something else.
ALSO = {
    "bunny": "🐇",
    "tortoise": "🐢",
    "lion": "🦁",
    "fox": "🦊",
    "bear": "🐻",
    "wolf": "🐺",
    "chick": "🐥",
    "car": "🚗",
    "plane": "✈️",
    "boat": "⛵",
    "ship": "🚢",
    "ufo": "🛸",
    "robot": "🤖",
    "ghost": "👻",
    "zombie": "🧟",
    "ninja": "🥷",
    "knight": "🤺",
    "wizard": "🧙",
    "pirate": "🏴‍☠️",
    "star": "⭐",
    "coin": "🪙",
    "gem": "💎",
    "diamond": "💎",
    "heart": "❤️",
    "sun": "☀️",
    "moon": "🌙",
    "rock": "🪨",
    "stone": "🪨",
    "tree": "🌳",
    "cactus": "🌵",
    "flower": "🌼",
    "apple": "🍎",
    "carrot": "🥕",
    "cheese": "🧀",
    "bread": "🍞",
    "bone": "🦴",
    "key": "🔑",
    "shield": "🛡️",
    "clock": "⏰",
    "magnet": "🧲",
    "ball": "⚽",
    "fire": "🔥",
    "snow": "❄️",
    "lightning": "⚡",
    "house": "🏠",
    "trash": "🗑️",
    "bottle": "🍾",
    "wave": "🌊",
    "cloud": "☁️",
    "asteroid": "☄️",
    "meteor": "☄️",
    "comet": "☄️",
    "planet": "🪐",
    "alien": "👽",
    "monster": "👾",
}
PICTURE = "[\u00a9\u00ae\u203c-\u3299\U0001f000-\U0001faff]"
ONE_EMOJI = re.compile(
    "[\U0001f1e6-\U0001f1ff]{2}"
    f"|{PICTURE}[\ufe0f\U0001f3fb-\U0001f3ff]*"
    f"(?:\u200d{PICTURE}[\ufe0f\U0001f3fb-\U0001f3ff]*)*"
)


def to_emoji(value: Json) -> str:
    """One emoji, also when a small model wrote "shark" or two of them."""
    text = str(value or "")
    if found := ONE_EMOJI.search(text):
        return found[0]
    names = re.sub(r"[^a-z ]", " ", text.lower()).split()
    for one in (" ".join(names), *reversed(names)):
        for form in dict.fromkeys((one, one.removesuffix("s"))):
            if form in ALSO:
                return ALSO[form]
            for full in (form, f"{form} face"):
                try:
                    sign = unicodedata.lookup(full.upper())
                except KeyError:
                    continue
                if ord(sign) >= 0x1F300:
                    return sign
    return ""


# Characters and things that the engine draws. Everything else is shown as an emoji.
DRAWN = [
    "cat",
    "kitten",
    "dog",
    "rabbit",
    "fox",
    "wolf",
    "bear",
    "panda",
    "lion",
    "tiger",
    "mouse",
    "monkey",
    "pig",
    "cow",
    "frog",
    "dragon",
    "dinosaur",
    "penguin",
    "bird",
    "chick",
    "chicken",
    "owl",
    "boy",
    "girl",
    "hero",
    "ninja",
    "knight",
    "astronaut",
    "wizard",
    "king",
    "princess",
    "pirate",
    "farmer",
    "driver",
    "chef",
    "doctor",
    "police",
    "thief",
    "zombie",
    "vampire",
    "skeleton",
    "robot",
    "slime",
    "ghost",
    "monster",
    "alien",
    "bat",
    "spider",
    "octopus",
    "virus",
    "devil",
    "fish",
    "bluefish",
    "shark",
    "whale",
    "dolphin",
    "car",
    "bluecar",
    "yellowcar",
    "greencar",
    "rocket",
    "ufo",
    "plane",
    "ship",
    "coin",
    "gem",
    "star",
    "heart",
    "key",
    "bomb",
    "shield",
    "rock",
    "spikes",
    "meteor",
]
# Emoji and words that mean one of them.
MEANS = {
    "cat": "🐱🐈😺😸 kitty",
    "dog": "🐶🐕🐩 puppy",
    "rabbit": "🐰🐇 bunny hare",
    "fox": "🦊",
    "wolf": "🐺",
    "bear": "🐻",
    "panda": "🐼",
    "lion": "🦁",
    "tiger": "🐯🐅🐆 leopard",
    "mouse": "🐭🐁🐀🐹 rat hamster",
    "monkey": "🐵🐒🦍 ape gorilla",
    "pig": "🐷🐖🐗",
    "cow": "🐮🐄🐂🐃 bull",
    "frog": "🐸",
    "dragon": "🐲🐉",
    "dinosaur": "🦖🦕 dino trex",
    "penguin": "🐧",
    "bird": "🐦🦜🕊 parrot",
    "chick": "🐤🐥🐣",
    "chicken": "🐔🐓 hen rooster",
    "owl": "🦉",
    "boy": "👦🧒👨🧑🏃🧍 man child kid person player runner",
    "girl": "👧👩 woman",
    "hero": "🦸 superhero superman",
    "ninja": "🥷",
    "knight": "🤺 warrior soldier",
    "astronaut": "👨‍🚀👩‍🚀 spaceman",
    "wizard": "🧙 witch magician",
    "king": "🤴",
    "princess": "👸 queen",
    "pirate": "🏴",
    "farmer": "👨‍🌾👩‍🌾",
    "police": "👮 cop policeman",
    "chef": "👨‍🍳👩‍🍳🧑‍🍳 cook baker",
    "doctor": "👨‍⚕️👩‍⚕️🧑‍⚕️ nurse",
    "thief": "🦹 robber burglar",
    "zombie": "🧟",
    "vampire": "🧛 dracula",
    "skeleton": "💀☠ skull",
    "robot": "🤖",
    "ghost": "👻",
    "monster": "👾👹👺",
    "alien": "👽",
    "bat": "🦇",
    "spider": "🕷",
    "octopus": "🐙🦑 squid",
    "virus": "🦠 germ",
    "devil": "😈👿 demon",
    "fish": "🐠🐡",
    "bluefish": "🐟",
    "shark": "🦈",
    "whale": "🐳🐋",
    "dolphin": "🐬",
    "car": "🚗🏎🚘",
    "bluecar": "🚙🚓",
    "yellowcar": "🚕 taxi",
    "greencar": "🚐🛻 truck",
    "rocket": "🚀 spaceship",
    "ufo": "🛸",
    "plane": "✈🛩 airplane jet",
    "ship": "⛵🚢🛶 boat",
    "coin": "🪙💰 gold money",
    "gem": "💎 diamond crystal jewel",
    "star": "⭐🌟",
    "heart": "❤💖💗 life",
    "key": "🔑🗝",
    "bomb": "💣",
    "shield": "🛡",
    "rock": "🪨 stone boulder",
    "meteor": "☄ asteroid comet",
    "spikes": "spike thorns",
}
PHOTOS = (".png", ".jpg", ".jpeg", ".webp")


def to_look(value: Json, photos: dict[str, Path]) -> str:
    """The user's picture, a drawn character or else one emoji."""
    text = str(value or "").strip()
    for name in photos:
        if text.lower() in (name.lower(), Path(name).stem.lower()):
            return name
    words = words_in(text)
    for word in (*reversed(words), *(w.removesuffix("s") for w in reversed(words))):
        if word in DRAWN:
            return word
        for name, meant in MEANS.items():
            if word in meant.split():
                return name
    emoji = to_emoji(text)
    first = emoji.removesuffix("\ufe0f")
    for name, meant in MEANS.items():
        if first and first in meant:
            return name
    return emoji


def words_in(text: str) -> list[str]:
    return [found[0] for found in re.finditer(r"[a-z0-9]+", text.lower())]


def number(value: Json, low: int, high: int, normal: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return normal
    return max(low, min(high, round(value)))


def read_things(
    game: dict[str, Json], role: str, most: int, photos: dict[str, Path]
) -> list[Json]:
    """Good things, bad things or powers, cleaned."""
    given = game.get(role)
    things: list[Json] = []
    for item in given if isinstance(given, list) else [given]:
        entry: dict[str, Json] = item if isinstance(item, dict) else {"emoji": item}
        emoji = to_look(entry.get("emoji") or entry.get("look"), photos)
        gift = str(entry.get("gives")).lower()
        if role == "powers":  # Always the same signs, so players know them.
            emoji = next(
                (sign for name, sign in GIFTS.items() if name in gift), "shield"
            )
        if not emoji or Path(emoji).stem.lower() in ("hero", "hero1"):
            continue
        thing: dict[str, Json] = {"emoji": emoji}
        thing["points"] = number(entry.get("points"), 5, 50, 10)
        if role == "bad":
            thing["points"] = min(20, number(entry.get("points"), 5, 50, 10))
            thing["hits"] = number(entry.get("hits"), 1, 4, 1)
            thing["follows"] = entry.get("follows") is True
        if role == "powers":
            thing["gives"] = next((g for g in GIFTS if g in gift), "shield")
        # "faster" and "very big" are clear enough.
        for key, allowed in (("speed", ("slow", "fast")), ("size", ("small", "big"))):
            wish = str(entry.get(key)).lower()
            if found := next((word for word in allowed if word in wish), ""):
                thing[key] = found
        things.append(thing)
    return things[:most]


def read_questions(game: dict[str, Json]) -> list[Json]:
    questions: list[Json] = []
    given = game.get("questions")
    for item in given if isinstance(given, list) else []:
        if not isinstance(item, dict):
            continue
        ask, right, wrong = item.get("ask"), item.get("right"), item.get("wrong")
        others = [str(w) for w in wrong] if isinstance(wrong, list) else []
        others = [w for w in dict.fromkeys(others) if w and w != str(right)][:3]
        if ask and right is not None and others:
            texts = [t[:1].upper() + t[1:] for t in (str(right), *others)]
            questions.append(
                {"ask": str(ask), "right": texts[0], "wrong": list[Json](texts[1:])}
            )
    if len(questions) < 3:
        raise GameError(
            'game.json needs at least 3 "questions", each with "ask", "right" and "wrong"'
        )
    return questions


def parse(text: str) -> dict[str, Json]:
    """Read JSON, and forgive what small models often add to it."""
    text = re.sub(r"^\s*```\w*\s*|\s*```\s*$", "", text)
    text = re.sub(r",(\s*[}\]])", r"\1", text)
    try:
        game: Json = json.loads(text)
    except json.JSONDecodeError as error:
        rows = text.splitlines()
        row = rows[error.lineno - 1].strip() if error.lineno <= len(rows) else ""
        raise GameError(
            f"game.json is not correct JSON: {error.msg} in line {error.lineno}: {row}"
        ) from error
    if not isinstance(game, dict):
        raise GameError("game.json has to start with { and end with }")
    return game


def tell_apart(
    kind: str, good: list[Json], bad: list[Json]
) -> tuple[list[Json], list[Json]]:
    """Nothing is good and bad at the same time: players could not see the difference."""

    def looks(things: list[Json]) -> set[str]:
        return {str(t["emoji"]) for t in things if isinstance(t, dict)}

    both = looks(good) & looks(bad)
    if not both:
        return good, bad
    # What you jump over or fly around is bad. Elsewhere, a rotten apple is a problem.
    if kind in ("runner", "flyer", "platformer"):
        kept = [t for t in good if isinstance(t, dict) and t["emoji"] not in both]
        coin: dict[str, Json] = {"emoji": "coin", "points": 10}
        return list[Json](kept or [coin]), bad
    kept = [t for t in bad if isinstance(t, dict) and t["emoji"] not in both]
    germ: dict[str, Json] = {"emoji": "virus", "points": 10, "hits": 1}
    return good, list[Json](kept or [germ])


def load(folder: Path) -> dict[str, Json]:
    """The complete, clean description of the game."""
    source = folder / "game.json"
    if not source.is_file():
        raise GameError(f"there is no game.json yet. Run {COMMAND} start")
    given = parse(source.read_text(encoding="utf-8-sig"))
    choices = [*read_choices(folder), "", "", "", ""]
    kind = str(given.get("kind") or choices[0] or "dodger").lower()
    kind = kind if kind in KINDS else kind_of(words_in(kind))
    level = str(given.get("difficulty") or choices[1]).lower()
    screen = str(given.get("screen") or choices[2]).lower()
    style = str(given.get("style") or "").lower()
    title = calm(str(given.get("title") or ""))
    if not re.search(r"\w", title) or "at most 4" in title.lower():
        raise GameError('game.json has no "title"')
    story = calm(str(given.get("story") or ""))
    if "one short sentence" in story.lower():
        raise GameError('replace the words in capitals in "story"')
    photos = find_photos(folder)
    hero = to_look(given.get("hero"), photos)
    if own := [name for name in photos if Path(name).stem.lower().startswith("hero")]:
        hero = own[0]
    wanted = str(given.get("place"))
    place = next((p for p in PLACES.split(", ") if p in wanted), "forest")
    game: dict[str, Json] = {
        "title": title[:40],
        "story": story[:140],
        "kind": kind,
        "hero": hero or "hero",
        "place": place,
        "difficulty": level if level in ("easy", "medium", "hard") else "easy",
        "screen": "tall" if screen == "tall" else "wide",
        "style": "neon" if "neon" in (style or choices[3]) else "cartoon",
        "lives": number(given.get("lives"), 1, 6, 3),
        "levels": number(given.get("levels"), 1, 6, 5 if kind == "slingshot" else 3),
        "shoots": given.get("shoots") is True,
    }
    if boss := to_look(given.get("boss"), photos):
        game["boss"] = boss
    good = own_first(read_things(given, "good", 4, photos), photos, "item", "good")
    bad = own_first(read_things(given, "bad", 4, photos), photos, "enemy", "bad")
    game["powers"] = read_things(given, "powers", 3, photos)
    if kind == "quiz":
        game["questions"] = read_questions(given)
    elif kind in ("memory", "match"):
        cards = given.get("cards") or given.get("good")
        listed = cards if isinstance(cards, list) else []
        looks = [c.get("look") if isinstance(c, dict) else c for c in listed]
        own = [n for n in photos if Path(n).stem.lower().startswith("card")]
        found = [*own, *(to_card(look, photos) for look in looks)]
        unique = [c for c in dict.fromkeys(found) if c]
        # Small models often repeat the same few: fill up instead of asking again.
        more = [c for c in (SWEETS if place == "candy" else CARDS) if c not in unique]
        game["cards"] = list[Json]((unique + more)[: max(10, min(16, len(unique)))])
    elif not bad or not (good or kind in ("tower", "slingshot")):
        raise GameError('game.json needs "good" and "bad" things, each with an emoji')
    good, bad = tell_apart(kind, good, bad)
    cars = ("bluecar", "greencar", "yellowcar", "car")
    if kind == "racer" and all(t["emoji"] in cars for t in bad if isinstance(t, dict)):
        bad.clear()
        for car in cars:
            if car != hero:
                bad.append({"emoji": car, "points": 10, "hits": 1})
    if not good:
        good.append({"emoji": "star", "points": 10})
    if not bad:
        bad.append({"emoji": "monster", "points": 10, "hits": 1})
    game["good"], game["bad"] = good, bad
    if kind in TARGETS:
        points = [t["points"] for t in good if isinstance(t, dict)]
        usual = sum(p for p in points if isinstance(p, int)) / max(1, len(points))
        if kind == "shooter":
            usual = 10
        game["target"] = round(TARGETS[kind] * (0.4 + 0.6 * usual / 10))
    return game


def to_card(value: Json, photos: dict[str, Path]) -> str:
    """Emoji are easier to tell apart than drawn animals of one family."""
    return value if value in photos else to_emoji(value) or to_look(value, photos)


def find_photos(folder: Path) -> dict[str, Path]:
    """The user's own pictures, by name."""
    return {
        f.name: f
        for f in sorted(folder.iterdir())
        if f.suffix.lower() in PHOTOS and not f.name.startswith(".")
    }


def own_first(things: list[Json], photos: dict[str, Path], *starts: str) -> list[Json]:
    """item1.png and enemy1.png replace the first things, whatever the model chose."""
    own = [n for n in photos if Path(n).stem.lower().startswith(starts)]
    result = [t for t in things if isinstance(t, dict)]
    for place, name in enumerate(own[:4]):
        if place < len(result):
            result[place]["emoji"] = name
        else:
            result.append({"emoji": name, "points": 10, "hits": 1})
    # With own pictures, only those are shown.
    return list[Json](result[: len(own)] if own else result)


def used_photos(game: dict[str, Json], photos: dict[str, Path]) -> dict[str, Path]:
    text = json.dumps(game, ensure_ascii=False)
    return {
        n: f for n, f in photos.items() if json.dumps(n, ensure_ascii=False) in text
    }


def calm(text: str) -> str:
    """Small models copy the capitals of the instructions."""
    text = re.sub(r"\s+", " ", text).strip()
    return text[:1] + text[1:].lower() if text.isupper() else text


def page_of(game: dict[str, Json], test: bool = False) -> str:
    text = (HERE / "engine.html").read_text(encoding="utf-8")
    code = json.dumps(game, ensure_ascii=False).replace("</", "<\\/")
    page = text.replace(SLOT, f"let game = {code};")
    title = str(game["title"]).replace("&", "&amp;").replace("<", "&lt;")
    page = page.replace("<title>Game</title>", f"<title>{title}</title>")
    if test:
        page = page.replace(
            "<script>", "<script>window.testing = true;</script><script>", 1
        )
        page = page.replace("</body>", TESTER + "</body>")
    return page


def read_report(body: bytes) -> Report:
    data: Json = json.loads(body)
    if not isinstance(data, dict):
        return Report(errors=["the robot sent no report"])

    def rows(key: str) -> list[dict[str, Json]]:
        found = data.get(key)
        return (
            [r for r in found if isinstance(r, dict)] if isinstance(found, list) else []
        )

    def texts(key: str) -> list[str]:
        found = data.get(key)
        return [str(t) for t in found] if isinstance(found, list) else []

    runs = rows("runs")
    won = [number(run.get("seconds"), 0, 9999, 0) for run in runs if run.get("won")]
    return Report(
        errors=texts("errors"),
        wins=len(won),
        runs=len(runs),
        seconds=max(won, default=0),
        scores=[number(run.get("score"), 0, 10**9, 0) for run in runs],
        careless_lost=any(
            run.get("over") and not run.get("won") for run in rows("careless")
        ),
        pictures=texts("pictures"),
    )


def in_browser(page: str, files: dict[str, bytes] | None = None) -> bytes:
    """Open a page in a hidden browser and return what it sends back."""
    browser = save.find_browser()
    if browser is None:
        sys.exit("FAILED: install Google Chrome or Microsoft Edge first.")
    answer: list[bytes] = []
    done = threading.Event()
    served = {"/": page.encode(), **(files or {})}

    class Handler(http.server.BaseHTTPRequestHandler):
        @override
        def log_message(self, format: str, *args: object) -> None:
            pass

        def reply(self, body: bytes) -> None:
            self.send_response(200)
            kind = "text/html; charset=utf-8" if self.path == "/" else "image/png"
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            with contextlib.suppress(OSError):  # The window may be closed already.
                self.wfile.write(body)

        def do_GET(self) -> None:
            self.reply(served.get(self.path, b""))

        def do_POST(self) -> None:
            answer.append(self.rfile.read(int(self.headers.get("Content-Length") or 0)))
            self.reply(b"")
            done.set()

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as profile:
        window = subprocess.Popen(
            [
                browser,
                "--headless=new",
                "--no-first-run",
                f"--user-data-dir={profile}",
                f"http://127.0.0.1:{server.server_port}/",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            for _ in range(180):
                if done.wait(1) or window.poll() is not None:
                    break
        finally:
            window.terminate()
            window.wait()
            server.shutdown()
    return answer[0] if answer else b""


def add_pictures(game: dict[str, Json], photos: dict[str, Path]) -> list[str]:
    """Put the user's pictures into the game, small and without a plain background."""
    used = used_photos(game, photos)
    if not used:
        return []
    files = {f"/{n}": path.read_bytes() for n, path in enumerate(used.values())}
    sent = in_browser(SHRINKER.replace("COUNT", str(len(used))), files)
    small: Json = json.loads(sent) if sent else []
    if not isinstance(small, list) or len(small) != len(used):
        raise GameError("the pictures cannot be read. Use PNG, JPG or WEBP files")
    broken = [n for n, data in zip(used, small, strict=True) if not data]
    if broken:
        raise GameError(f"these pictures cannot be read: {', '.join(broken)}")
    game["pictures"] = dict(zip(used, small, strict=True))
    return list(used)


def try_out(game: dict[str, Json]) -> Report:
    """Let the robot play the game."""
    sent = in_browser(page_of(game, test=True))
    if not sent:
        return Report(errors=["the robot did not finish: the game hangs"])
    return read_report(sent)


def tune(game: dict[str, Json], report: Report) -> str:
    """Make a game that nobody can win a little easier. Says what changed."""
    target = game.get("target")
    if isinstance(target, int) and report.scores:
        reached = sorted(report.scores)[len(report.scores) // 2]
        game["target"] = max(60, min(round(target * 0.75), round(reached * 0.9)))
        return "fewer points to win"
    if game["difficulty"] != "easy":
        game["difficulty"] = "medium" if game["difficulty"] == "hard" else "easy"
        return "slower"
    lives = game["lives"]
    game["lives"] = min(6, (lives if isinstance(lives, int) else 3) + 2)
    return "more lives"


def build(folder: Path) -> Report:
    game = load(folder)
    shown = add_pictures(game, find_photos(folder))
    print("The robot is playing your game...", flush=True)
    report = try_out(game)
    changes: list[str] = []
    while not report.errors and not report.wins and len(changes) < 4:
        changes.append(tune(game, report))
        report = try_out(game)
    if report.errors:
        sys.exit(f"FAILED: {report.errors[0]}\nThe last working game was not changed.")
    if not report.wins:
        raise GameError(
            'nobody can win this game. Set "difficulty" to "easy" and use fewer fast enemies'
        )
    name = re.sub(r"[^\w]+", "-", str(game["title"]).lower()).strip("-")[:40] or "game"
    target = folder / f"{name}.html"
    target.write_text(page_of(game), encoding="utf-8")
    print(f"DONE: {target}")
    print(
        f"The robot won {report.wins} of {report.runs} games and needed up to "
        f"{report.seconds} seconds. Starting, points, losing and playing again work."
    )
    print(f"Pictures of the user in the game: {', '.join(shown) or 'none'}")
    text, ways = CONTROLS[str(game["kind"])]
    how = "How to play: " + text.format(ways[game["screen"] == "tall"])
    if changes:
        print("To make it possible to win, the game now has:", ", ".join(changes))
    extra = ""
    if game["kind"] == "quiz":
        extra = (
            "Show the questions with the right answers and ask the user to check them. "
        )
        given = game["questions"]
        for item in given if isinstance(given, list) else []:
            if isinstance(item, dict):
                print(f"  {item['ask']} -> {item['right']}")
    print(
        DONE.format(target=folder / "game.json", command=COMMAND, extra=extra, how=how)
    )
    return report


def main() -> None:
    step, *words = sys.argv[1:] or ["build"]
    folder = Path.cwd().resolve()
    if folder == HERE:
        sys.exit(
            "NEXT STEP, for Claude only: this ran in the folder of the skill, not in the "
            f"folder of the user. Do not use cd. Run exactly this: {COMMAND} start"
        )
    if step == "start":
        kinds = "\n".join(f"  {kind:<11} {text}" for kind, (text, _) in KINDS.items())
        names = ", ".join(find_photos(folder))
        found = f"I found {names}." if names else "I found no pictures yet."
        print(QUESTIONS.format(command=COMMAND, kinds=kinds, photos=found))
    elif step == "plan":
        plan(folder, words)
    elif step == "build":
        try:
            build(folder)
        except GameError as error:
            print(
                f"NEXT STEP: {error}.\nCorrect only that in "
                f'"{folder / "game.json"}", then run: {COMMAND} build'
            )
    else:
        sys.exit("STOP. Use: start, plan or build.")


if __name__ == "__main__":
    main()
