# The plan file

All times are seconds in the source video, as in `work/transcript.txt`. Cuts snap to the nearest word edges, so they do not need to be exact.

```json
{
  "video": "talk.mp4",
  "words": "work/words.json",
  "handle": "@yourname",
  "fix": {"Jon": "John"},
  "parts": [
    {
      "title": "Why your money disappears",
      "hook": "Saving is not about discipline",
      "segments": [[52.9, 55.2], [0, 13.9]],
      "cards": [
        {"at": 6.5, "dur": 4, "type": "stat", "value": 600, "prefix": "$", "label": "earned a month"}
      ],
      "caption": "Your raise vanished too?\n\n#moneytips #saving"
    }
  ]
}
```

File paths are relative to the plan file.

## Top level

| Key | Meaning |
|---|---|
| `video`, `words` | Required |
| `parts` | Required, in posting order |
| `handle` | Small text at the top right |
| `fix` | Words to correct in the captions: `{"heard": "right"}` |
| `end_text` | Button in the last two seconds. Default `Follow for Part {next}` |
| `last_text` | The same for the final part. Default `Follow for more`. Use `""` for no button |
| `captions` | `false` turns off the word captions |
| `theme` | Any of `background`, `accent`, `text`, `card`, `muted` (hex colours), `font_bold`, `font_medium` (paths to .ttf files) |

The included font covers Latin letters. For another script, set both fonts to files that cover it, and check the preview: right-to-left languages are not fully supported.

## Cards

Each card needs `type` and `at` (when it appears). `dur` is how long it stays, 4 seconds by default. Cards cannot overlap. If a teaser repeats the same moment, the card shows in the main run, not in the teaser.

| Type | Needs | Optional |
|---|---|---|
| `text` | `title` | `sub` |
| `stat` | `value` (a number counts up) | `prefix`, `suffix`, `label` |
| `list` | `items`, up to 4, shown one by one | |
| `compare` | `left` and `right`, each `{"label", "value"}` | `prefix`, `suffix` |

`compare` draws bars, so both values need the same unit.
