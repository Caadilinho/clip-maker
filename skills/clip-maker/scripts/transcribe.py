#!/usr/bin/env python3
"""Turn a video into word-timed text.

  python transcribe.py talk.mp4 --out work
  python transcribe.py talk.mp4 --captions talk.vtt --out work

Writes work/words.json (every word with start/end seconds) and
work/transcript.txt (numbered sentences with times, easy to read).

Sources, in order: a captions file you pass, faster-whisper if it is installed
and its model can be downloaded, then a small English model from the
sherpa-onnx GitHub releases. Nothing is sent to a paid service.
"""
import argparse, json, re, subprocess, sys, tarfile, urllib.request
from pathlib import Path

CACHE = Path.home() / ".cache" / "clip-maker"
MODELS = {"parakeet": ("sherpa-onnx-nemo-parakeet_tdt_ctc_110m-en-36000-int8", "100 MB"),
          "parakeet-large": ("sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8", "480 MB")}
MODEL_URL = "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/{}.tar.bz2"
RATE = 16000


def seconds(stamp):
    parts = stamp.strip().replace(",", ".").split(":")
    return sum(float(p) * 60 ** i for i, p in enumerate(reversed(parts)))


def spread(text, start, end):
    """Share a cue's time between its words by length."""
    words = text.split()
    total = sum(len(w) + 1 for w in words) or 1
    out, t = [], start
    for w in words:
        d = (end - start) * (len(w) + 1) / total
        out.append({"w": w, "s": round(t, 3), "e": round(t + d, 3)})
        t += d
    return out


def read_captions(path):
    text = Path(path).read_text(encoding="utf-8-sig", errors="replace")
    word_timed = bool(re.search(r"<\d+:\d\d:\d\d\.\d+>", text))
    words = []
    for block in re.split(r"\n{2,}", text.replace("\r", "")):
        lines = block.split("\n")
        for i, line in enumerate(lines):
            m = re.match(r"\s*([\d:.,]+)\s*-->\s*([\d:.,]+)", line)
            if not m:
                continue
            start, end = seconds(m[1]), seconds(m[2])
            body = lines[i + 1:]
            if word_timed:  # YouTube auto captions repeat each line; keep the timed copy
                for ln in (b for b in body if re.search(r"<\d", b)):
                    t = start
                    for bit in re.split(r"(<\d+:\d\d:\d\d\.\d+>)", ln):
                        if re.fullmatch(r"<[\d:.]+>", bit):
                            t = seconds(bit[1:-1])
                            continue
                        for w in re.sub(r"<[^>]+>", "", bit).split():
                            words.append({"w": w, "s": round(t, 3), "e": round(end, 3)})
            else:
                words += spread(re.sub(r"<[^>]+>|\{[^}]+\}", "", " ".join(body)), start, end)
            break
    words = [w for w in words if not re.fullmatch(r"[\[(].*[\])]|>>|♪+", w["w"])]
    words.sort(key=lambda w: w["s"])
    for a, b in zip(words, words[1:]):
        a["e"] = round(max(a["s"] + 0.05, min(a["e"], b["s"], a["s"] + 1.2)), 3)
    return words


def load_audio(video):
    import numpy as np
    run = subprocess.run(["ffmpeg", "-v", "error", "-i", str(video), "-vn", "-ac", "1", "-ar", str(RATE),
                          "-f", "s16le", "-"], stdout=subprocess.PIPE)
    raw = run.stdout
    if run.returncode or not raw:
        sys.exit("This video has no readable sound.")
    return np.frombuffer(raw, np.int16).astype("float32") / 32768


def with_whisper(audio, size, lang):
    from faster_whisper import WhisperModel
    model = WhisperModel(size, device="auto", compute_type="int8")
    segments, info = model.transcribe(audio, language=lang, word_timestamps=True, vad_filter=True)
    print(f"faster-whisper {size}, language: {info.language}")
    return [{"w": w.word.strip(), "s": round(w.start, 3), "e": round(w.end, 3)}
            for seg in segments for w in seg.words if w.word.strip()]


def chunks(audio, longest=60):
    """Cut at the quietest moment before each limit, so no word is split."""
    import numpy as np
    pos, step = 0, RATE // 50
    while pos < len(audio):
        end = pos + longest * RATE
        if end < len(audio):
            zone = audio[end - 10 * RATE:end]
            n = len(zone) // step
            loud = np.abs(zone[:n * step]).reshape(n, step).mean(1)
            loud = np.convolve(loud, np.ones(9) / 9, "same")
            loud[:5] = loud[-5:] = 9
            end = end - 10 * RATE + int(loud.argmin()) * step
        yield pos / RATE, audio[pos:end]
        pos = end


def with_parakeet(audio, which):
    import sherpa_onnx
    name, size = MODELS[which]
    folder = CACHE / name
    if not (folder / "tokens.txt").exists():
        CACHE.mkdir(parents=True, exist_ok=True)
        print(f"Downloading the free English speech model (about {size}, one time)...")
        pack = CACHE / "model.tar.bz2"
        urllib.request.urlretrieve(MODEL_URL.format(name), pack)
        with tarfile.open(pack) as tar:
            tar.extractall(CACHE, filter="data")
        pack.unlink()
    tokens = str(folder / "tokens.txt")
    if which == "parakeet":
        rec = sherpa_onnx.OfflineRecognizer.from_nemo_ctc(
            model=str(folder / "model.int8.onnx"), tokens=tokens, num_threads=2)
    else:
        part = {k: str(folder / f"{k}.int8.onnx") for k in ("encoder", "decoder", "joiner")}
        rec = sherpa_onnx.OfflineRecognizer.from_transducer(
            **part, tokens=tokens, num_threads=2, model_type="nemo_transducer")
    words = []
    for offset, piece in chunks(audio):
        stream = rec.create_stream()
        stream.accept_waveform(RATE, piece)
        rec.decode_stream(stream)
        fresh = True
        for tok, t in zip(stream.result.tokens, stream.result.timestamps):
            t = round(offset + max(0, t - 0.06), 3)
            if tok.startswith((" ", "\u2581")) or fresh:
                words.append({"w": "", "s": t, "e": t})
            fresh = False
            words[-1]["w"] += tok.strip(" \u2581")
            words[-1]["e"] = round(t + 0.2, 3)
    words = [w for w in words if w["w"]]
    for a, b in zip(words, words[1:]):
        a["e"] = max(a["s"] + 0.05, min(a["e"] + 0.1, b["s"]))
    return words


def sentences(words):
    line = []
    for i, w in enumerate(words):
        line.append(w)
        gap = words[i + 1]["s"] - w["e"] if i + 1 < len(words) else 9
        if re.search(r"[.?!…]$", w["w"]) or gap > 0.9 or len(line) >= 40:
            yield line
            line = []


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("video")
    ap.add_argument("--captions", help=".srt or .vtt file, used instead of speech recognition")
    ap.add_argument("--engine", choices=["auto", "whisper", *MODELS], default="auto")
    ap.add_argument("--model", default="small", help="faster-whisper size (default: small)")
    ap.add_argument("--lang", help="language code, such as en, so, ar (default: detect)")
    ap.add_argument("--out", default="work")
    a = ap.parse_args()
    if not Path(a.video).is_file():
        sys.exit(f"Video not found: {a.video}")
    words = []
    if a.captions:
        words = read_captions(a.captions)
    else:
        audio = load_audio(a.video)
        if a.engine in ("auto", "whisper"):
            try:
                words = with_whisper(audio, a.model, a.lang)
            except Exception as err:
                if a.engine == "whisper":
                    sys.exit(f"faster-whisper could not run: {err}")
                print(f"faster-whisper is not available here ({type(err).__name__}); trying the small English model.")
        if not words:
            if a.lang and a.lang != "en":
                sys.exit("The fallback model is English only. Pass a captions file with --captions.")
            try:
                words = with_parakeet(audio, a.engine if a.engine in MODELS else "parakeet")
            except Exception as err:
                sys.exit(f"Speech recognition could not run ({err}).\n"
                         "Pass a captions file with --captions, or allow github.com / huggingface.co downloads.")
    if not words:
        sys.exit("No speech found in this video.")
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "words.json").write_text(json.dumps(words, ensure_ascii=False), encoding="utf-8")
    lines = [f"[{s[0]['s']:8.2f} - {s[-1]['e']:8.2f}] " + " ".join(w["w"] for w in s) for s in sentences(words)]
    (out / "transcript.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"{len(words)} words, {words[-1]['e'] / 60:.1f} minutes -> {out}/transcript.txt and {out}/words.json")


if __name__ == "__main__":
    main()
