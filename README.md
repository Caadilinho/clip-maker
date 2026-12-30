# Clip Maker

Give Claude a long talking video and get back a series of finished vertical shorts for TikTok, Reels and YouTube Shorts. Free to use, with no API keys.

![Four frames from the demo: a hook, a number card, a comparison card and a list card](docs/preview.jpg)

[Watch the demo clip](docs/demo.mp4). The speaker in it is a drawing and the voice is computer-made.

## What it does

- Turns the speech into text, with the time of every word
- Picks the strongest moments and plans them as Part 1, Part 2, Part 3
- Opens each part with a hook
- Finds the speaker's face and keeps it in the frame
- Adds word-by-word captions and animated cards for numbers, lists and comparisons
- Adds the part progress bar and a "Follow for Part 2" button
- Writes the post captions and hashtags

Claude does the choosing and writing. The scripts in this repo do the cutting, drawing and sound.

## Install

### Claude app (web, desktop or phone)

1. Download [clip-maker.zip](clip-maker.zip).
2. In Claude, turn on code execution in Settings > Capabilities.
3. Upload the zip on Claude's Skills page. [Claude's help page](https://support.claude.com/en/articles/12512180-use-skills-in-claude) shows where it is.

### Claude Code

```
/plugin marketplace add Caadilinho/clip-maker
/plugin install clip-maker@clip-maker
```

## Use

Attach a video and say what you want:

> Clip this podcast into 5 parts. My handle is @yourname. Use a green accent colour.

Claude needs the video as a file; a YouTube link is not enough. If you have a captions file (.srt or .vtt), attach it too, because it saves time.

## Good to know

- **Speech recognition downloads a free model once.** It comes from Hugging Face or GitHub. If your Claude settings block those sites, allow them or attach a captions file.
- **Languages.** The built-in fallback model is English only. Other languages need faster-whisper, which needs access to Hugging Face, or a captions file. The included font covers Latin letters. Right-to-left scripts are not fully supported yet.
- **Speed.** One minute of finished video takes about two minutes to make on two processor cores.
- **Rights.** Only clip videos that are yours or that you have permission to use.

## Use it without Claude

You need Python 3.12 or newer and [ffmpeg](https://ffmpeg.org).

```bash
cd skills/clip-maker
pip install -r requirements.txt
python scripts/transcribe.py talk.mp4 --out work
python scripts/render.py plan.json --preview
python scripts/render.py plan.json
```

You write `plan.json` yourself. See [the plan format](skills/clip-maker/references/plan.md) and [an example](examples/plan.json).

## Tests

```bash
python -m unittest discover tests
```

## License

MIT. Use it, change it and sell what you make with it. Keep the copyright notice with the code.

Included with it: the Poppins font (SIL Open Font License) and the YuNet face detection model (MIT). Their licenses are in `skills/clip-maker/assets`. The speech models are downloaded separately and have their own licenses.
