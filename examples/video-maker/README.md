# Make a short video from one idea

Type an idea, and Claude Code plans the video. The page in this folder draws it and
saves a vertical MP4 with music, 30 seconds to 3 minutes long. You need GravityRoute,
Claude Code, and Chrome or Edge. No FFmpeg and no editing app.

One video can mix all of these:

| Scene | Good for |
|---|---|
| **Text** | hooks, facts, announcements |
| **List** | tips, steps, reasons |
| **Chart** | numbers and comparisons |
| **Quote** | sayings and customer words |
| **Photo and clip** | your own pictures and video clips |
| **Cartoon** | stories with people, places and weather |

![Videos written by a free model: money lessons, a shop with a chart, and a cartoon](kinds-preview.png)

## 1. Get the starter page

macOS (Terminal):

```bash
mkdir -p ~/Downloads/my-video && cd ~/Downloads/my-video && curl -fsSLO "https://raw.githubusercontent.com/junaidrajpoot/gravityroute/main/examples/video-maker/index.html" -O "https://raw.githubusercontent.com/junaidrajpoot/gravityroute/main/examples/video-maker/save.py"
```

Windows (PowerShell):

```powershell
mkdir "$HOME\Downloads\my-video" -Force; cd "$HOME\Downloads\my-video"; irm "https://raw.githubusercontent.com/junaidrajpoot/gravityroute/main/examples/video-maker/index.html" -OutFile index.html; irm "https://raw.githubusercontent.com/junaidrajpoot/gravityroute/main/examples/video-maker/save.py" -OutFile save.py
```

## 2. Open the folder in Claude Code

Open the **my-video** folder and start a new chat. In the Claude Desktop app,
press **Cmd+Shift+M** (Windows: **Ctrl+Shift+M**) and choose **Manual**, then
click **Allow** when Claude asks.

## 3. Paste one prompt

If you want your own photos or clips in the video, copy them into the **my-video**
folder first (JPG, PNG, WEBP or MP4). Then paste this:

```text
Make a video with me. Use the Bash tool (on Windows, the PowerShell tool if there is no Bash tool) to run this command in this folder, then do exactly what it prints:
uv run save.py start

Every command prints a NEXT STEP. Always do it, one step at a time, until a command prints DONE. Then tell me the name of the MP4 file and list every text in the video, so I can check it. If a command prints STOP or FAILED, show me the message and stop.

Rules: use my facts exactly and never invent facts, numbers, quotes or experts. Change index.html only with the Edit tool, never with the Write tool, and create no other files. Do not open a browser and do not start a server.
```

Claude asks you five questions: the topic, the facts that must be in it, your
photos, the style and the length. Answer them in one message. Claude then writes
the video, saves the MP4 in the same folder and lists every text for you to check.

- **Styles:** *mix*, *no animation* (text, lists, charts and your own pictures) or
  *cartoon*.
- **Length:** 30 seconds to 3 minutes. Saving takes as long as the video itself.
- Click **Allow** when Claude asks. Auto mode can block these steps, and typing
  "approve" does not change that.

## Ideas to try

| Type | Idea | Style |
|---|---|---|
| Tips | five small habits that help you sleep better | mix |
| Tips | three lessons about money that school never taught you | text |
| Business | our family bakery, open every day since 1998 | mix |
| Business | how our small shop grew from 2024 to 2026 | mix |
| Product | a water bottle that keeps drinks cold for 24 hours | mix |
| Learning | how a coffee bean travels from a farm to your morning cup | mix |
| Learning | why the moon seems to change its shape | mix |
| Event | join our school science fair on 12 March | text |
| Story | a cat who flies to the moon to find cheese | cartoon |
| Story | a man who misses the bus but still gets to work on time | cartoon |
| Celebration | a birthday surprise for my best friend Sara | mix |

Say **who** it is for and **what** they should remember. "Three lessons about money
that school never taught you" works better than "a video about money".

> **Read every word before you share the video.** Free models invent facts. In our
> tests, one wrote that a shop had "3 new locations" and "10 team members", which
> nobody had said. Put the real facts in your idea, and tell Claude what to correct:
> "In scene 3, remove the new locations."

## If Claude gets stuck

- **It stopped halfway?** Send: "Run the last command again and do its NEXT STEP."
- **The video is written but not saved?** Run this yourself in the **my-video**
  folder: `uv run save.py`
- **No Terminal?** Open `index.html` in Chrome or Edge and click **Save video**. This
  does not work for videos with your own photos or clips.
- **It says FAILED?** The video has a typing mistake. Start again in a new folder,
  which takes about a minute.
- **Claude wants to do anything other than run `uv run save.py` or edit
  `index.html`?** Click **Deny** and start a new chat.

Do you have your own script? [Narrated video](../narrated-video/README.md) turns
your words and images into a video with a spoken voice.

## Tips

- In our tests, NVIDIA's Nemotron 3 Nano Omni with **Effort** set to **Off** was
  the fastest and most reliable free model for this.
- **Music:** the page makes it, so there are no music files to license. Claude
  picks a mood: happy, calm, exciting, sad or mystery. To change it, say "Use calm
  music". Click the page once to hear it.
- **A red message under the video?** One part has a typing mistake and is left out.
  The other parts still play and save.
- Something looks wrong? Tell Claude in plain words: "In scene 2, use a bus
  instead of a car."
- **It got slow?** Start a new chat for each step, work on one video at a time, and
  give every video its own folder.
- **Claude stops early or keeps asking questions?** Press Stop and send: "Write all
  5 scenes into index.html now, with the Edit tool. Choose everything yourself and
  do not ask me anything." Run `gr-update` if it says "Asking Failed".
- **The page is blank or broken?** Claude may have replaced the whole file.
  Download the starter page again and start over: that is much faster than letting
  Claude rebuild it.
- For a new video, download the starter page again into a new folder.
- The result is a designed video: text, charts, cartoons and your own pictures. It
  does not generate realistic film footage.
