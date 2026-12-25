# Your script and your images, with a voice

You bring the words and the pictures. This skill adds a natural voice, moving
images, captions and quiet music, and gives you a finished MP4. The words stay
exactly as you wrote them.

The voice is [Kokoro](https://github.com/hexgrad/kokoro). It is free, also for
commercial videos (Apache 2.0), and it runs on your own computer: no API key, and
your script and images are not uploaded to make the video. Your script does go to
the model you use in Claude Code when you paste it in the chat.

## 1. Install it once

macOS (Terminal):

```bash
mkdir -p ~/.claude/skills/narrated-video && cd ~/.claude/skills/narrated-video && curl -fsSLO "https://raw.githubusercontent.com/junaidrajpoot/gravityroute/main/examples/narrated-video/SKILL.md" -O "https://raw.githubusercontent.com/junaidrajpoot/gravityroute/main/examples/narrated-video/narrate.py"
```

Windows (PowerShell):

```powershell
mkdir "$HOME\.claude\skills\narrated-video" -Force; cd "$HOME\.claude\skills\narrated-video"; irm "https://raw.githubusercontent.com/junaidrajpoot/gravityroute/main/examples/narrated-video/SKILL.md" -OutFile SKILL.md; irm "https://raw.githubusercontent.com/junaidrajpoot/gravityroute/main/examples/narrated-video/narrate.py" -OutFile narrate.py
```

It then works in every folder. The first video downloads the voice, about 142 MB,
one time only. You need `uv`, which comes with GravityRoute. A Mac needs an Apple
chip and macOS 14 or later.

## 2. Make a video

1. Make a new folder and put your photos (JPG, PNG, WEBP) and clips (MP4) in it.
   Name them in order: `1-shop.jpg`, `2-bread.jpg`, `3-oven.mp4`.
2. Open the folder in Claude Code. In the Claude Desktop app, press
   **Cmd+Shift+M** (Windows: **Ctrl+Shift+M**) and choose **Manual**.
3. Type `/narrated-video` and answer the questions: your script, your images, the
   voice, the shape and the music.
4. Click **Allow** when Claude asks.

**Already have a script file?** Put it in the folder as a text file, with any name.
The skill finds it, and no model touches your words. It understands scripts with
scenes: headings and notes such as `[Image: a meadow]` are not spoken, and if there
are lines that start with `Narrator:`, the voice says only those. With one image for
each scene, every image appears with its own scene.

**No script yet?** Ask Claude for one in a normal chat first, and say "Only write the
script and save it as script.txt. Do not make a video." Then start a **new chat** and
type `/narrated-video`.

## Without Claude

The same script works by itself. In a folder with your images and your text file:

```bash
uv run ~/.claude/skills/narrated-video/narrate.py make british man wide no music
```

Choose *american* or *british*, *woman* or *man*, and *tall* (Shorts), *wide*
(YouTube) or *square*. Leave out *no music* for quiet background music.

To choose when each image appears, first run the command with `plan` instead of
`make`. It numbers your sentences. Then add, for example, `1=1-shop.jpg 4=3-oven.mp4`.

## Tips

- Write the way you speak, in short sentences. Write out unusual names and
  abbreviations the way they sound.
- Plan one image for about every 5 to 8 seconds of speech.
- The sound of your clips is not used.
- iPhone photos are often HEIC files. Export them as JPG first.
- Use only photos, clips and words that you are allowed to use.
- Claude stopped halfway? Save your text as `script.txt` and use the command above.
- "Asking questions: Failed"? Press Stop, run `gr-update`, install the skill again
  (step 1) and start a new chat.
- The voice is best in English.
