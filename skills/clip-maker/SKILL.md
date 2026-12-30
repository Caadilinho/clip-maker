---
name: clip-maker
description: Turns a long talking video (podcast, lecture, interview, talk, livestream) into a series of finished vertical shorts for TikTok, Reels and YouTube Shorts. Finds the best moments, writes hooks, frames the speaker's face, adds word-by-word captions, animated explainer cards, part progress and a follow button, and writes the post captions. Free, with no API keys. Use whenever someone wants to clip, cut up or repurpose a long video, make shorts or reels from a podcast or lecture, or make a "Part 1, Part 2" clip series, even if they only say "clip this".
---

# Clip maker

Long video in, a numbered series of vertical shorts out. The scripts do the exact work (timing, face framing, drawing, sound). Your job is the editor's work: choosing moments, writing hooks, and deciding what deserves a card.

## Before you start

- You need the video as a file. If the person gives only a link, ask them to download the video and attach it.
- Clipping someone else's video needs their permission, a clipping campaign that allows it, or a license. If it is unclear whose video it is, ask once.
- Install what is missing: `pip install -r requirements.txt` (add `--break-system-packages` if pip asks). `ffmpeg` must be on the path.

## 1. Get the words

```bash
python scripts/transcribe.py VIDEO --out work
```

This writes `work/transcript.txt`, with a time on every sentence, and `work/words.json`.

- If the person has a captions file, use `--captions FILE.srt` (or `.vtt`). It is faster, and it is the only route when model downloads are blocked.
- For languages other than English, pass `--lang` with the language code. This needs faster-whisper; the fallback model is English only.
- For English, `--engine parakeet-large` is much more accurate than the small fallback model and writes figures as "$600". It downloads about 480 MB once. Use it when faster-whisper is not available and the video is under about an hour.
- For a long video, run this in the background if commands have a time limit.

Read the whole transcript before choosing anything. The best line is often far from where the topic starts.

## 2. Choose the parts

Aim for 3 to 5 parts of 25 to 60 seconds, unless the person asks for another number. A good part:

- **Makes sense alone.** Someone who sees only Part 3 must be able to follow it. Leave out "as I said" and any "he" or "it" that points outside the clip.
- **Holds one idea** with a clear payoff, and ends on a finished sentence.
- **Keeps the speaker's meaning.** Cutting out filler is fine. Joining sentences so that the speaker seems to say something they did not say is not. Keep conditions and warnings that change the meaning.

Read `references/hooks.md` before writing hooks. The first two seconds decide whether anyone watches the rest.

## 3. Write the plan

Write `plan.json` next to the `work` folder. `references/plan.md` has the full format and every card type. In short:

- `segments`: the source times to play, in order. Put a 2 to 4 second teaser of the strongest line first, then the main run. Leave out dead air and side remarks by using more segments.
- `hook`: the big text over the teaser. `title`: the text for the rest of the part.
- `cards`: 1 to 4 per part, timed to the moment the speaker says the thing. A card should make the point easier to see (a number, a list, a comparison), not repeat the captions. Never put a figure on a card that the speaker did not say.
- `caption`: the text for the post.

Fix misheard names and words with `fix`, because captions with a misspelled name look careless.

## 4. Check, preview, render

```bash
python scripts/render.py plan.json --check
python scripts/render.py plan.json --preview
```

Look at every `clips/preview_NN.jpg`. Check that the face is well framed, the text fits, the numbers match the speech, and the first frame would stop someone scrolling. Show the previews to the person before the full render if they are there to answer.

```bash
python scripts/render.py plan.json --part 1
```

Rendering takes about two seconds for each second of video on two processor cores, so render one part at a time if commands have a time limit. `clips/posts.txt` holds the post captions.

## 5. Hand over

Send the MP4 files and the post captions. Say in one or two lines what each part is about, and mention anything you could not check, such as an unclear word. Post nothing unless the person asks.
