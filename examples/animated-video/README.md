# Animated videos with a voice

Give Claude a topic, or your own script. This skill draws a cartoon for every
sentence, adds a natural voice, captions and music, and saves an MP4. Every scene
lasts exactly as long as the voice needs.

![Scenes from animated videos in tall and wide](preview.png)

Your computer draws the video and speaks the words: no API key, and nothing is
uploaded to make the video. The topic or script that you type in the chat goes to the
model you use in Claude Code.

## 1. Install it once

macOS (Terminal):

```bash
mkdir -p ~/.claude/skills/animated-video && cd ~/.claude/skills/animated-video && B="https://raw.githubusercontent.com/junaidrajpoot/gravityroute/main/examples" && curl -fsSLO "$B/animated-video/SKILL.md" -O "$B/animated-video/animate.py" -O "$B/narrated-video/narrate.py" -O "$B/video-maker/index.html" -O "$B/video-maker/save.py"
```

Windows: open **PowerShell** (not CMD) and paste this:

```powershell
$B="https://raw.githubusercontent.com/junaidrajpoot/gravityroute/main/examples"; mkdir "$HOME\.claude\skills\animated-video" -Force; cd "$HOME\.claude\skills\animated-video"; foreach ($f in "animated-video/SKILL.md","animated-video/animate.py","narrated-video/narrate.py","video-maker/index.html","video-maker/save.py") { irm "$B/$f" -OutFile (Split-Path $f -Leaf) }
```

It then works in every folder. The first video with a voice downloads the voice, about
142 MB, one time only. If you already use [/narrated-video](../narrated-video/README.md),
you have it.

You need Google Chrome or Microsoft Edge, and `uv`, which comes with GravityRoute. A
Mac needs an Apple chip and macOS 14 or later.

## 2. Make a video

1. Make a new folder and open it in Claude Code. In the Claude Desktop app, press
   **Cmd+Shift+M** (Windows: **Ctrl+Shift+M**) and choose **Manual**.
2. Type `/animated-video` and answer the questions: topic or script, voice, pictures,
   shape, length and music. From a
   topic you get about 30 seconds to 1 minute; your own script can be longer.
3. Claude shows you the story first. **Read it and check the facts**, then say yes, or
   say what to change.
4. Click **Allow** when Claude asks.

For your own photos and clips, copy them into the folder before you answer the
questions, and choose *own* or *both*. Name them in the right order: `1-shop.jpg`,
`2-team.jpg`, `3-oven.mp4`. With *both*, cartoons and your pictures take turns.

If the folder has a text file with your script, the skill finds it and says it word for
word. Notes such as `Visual:` and `[Image: ...]` are not spoken.

### Ideas to try

| Kind | Idea |
|---|---|
| Children | a shy dragon who is afraid of fire |
| Science | why the moon seems to change its shape |
| How it works | how a coffee bean travels from the farm to your cup |
| Health | five small habits that help you sleep better |
| Business | why our family bakery starts at five in the morning |
| School | how a seed becomes a tree |

## If something goes wrong

- **You want to change the video?** Say, for example, "In scene 3, use a bus instead of
  a car", and let Claude make it again.
- **Your pictures are missing?** Say "make it again with my own pictures", or run this in
  the video folder: `uv run ~/.claude/skills/animated-video/animate.py make own pictures`.
  iPhone photos are often HEIC files, which don't work: export them as JPG first.
- **Claude stopped halfway?** Send: "Run the last command again and do what it prints."
- **The story is ready, but there is no video?** In the video folder, run:
  `uv run ~/.claude/skills/animated-video/animate.py make`
- **The pictures don't fit the words?** Small free models choose simple pictures. Say
  what you want to see in each scene.

The look is simple on purpose: drawn places with emoji characters. It does not make
realistic film scenes.
