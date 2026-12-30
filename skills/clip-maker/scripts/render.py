#!/usr/bin/env python3
"""Render a clip plan into finished 1080x1920 parts.

  python render.py plan.json --check      # find mistakes in the plan, no rendering
  python render.py plan.json --preview    # still frames only, takes seconds
  python render.py plan.json              # every part, with sound
  python render.py plan.json --part 2     # one part

The plan format is in references/plan.md.
"""
import argparse, json, math, os, re, subprocess, sys
from functools import lru_cache
from pathlib import Path

os.environ.setdefault("OPENCV_LOG_LEVEL", "ERROR")
import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
W, H, FPS = 1080, 1920, 30
X0, BW = 80, 920                       # left edge and width of everything on screen
BOX_Y, BOX_FULL, BOX_SMALL = 450, 920, 600
CARD_Y, CARD_H = 1080, 270
CAP_Y = 1455                           # middle of the captions, above the app buttons
THEME = {"background": "#0E1116", "accent": "#E8B84A", "text": "#FFFFFF", "card": "#1A2029", "muted": "#9AA5B4",
         "font_bold": str(ROOT / "assets/fonts/Poppins-Bold.ttf"),
         "font_medium": str(ROOT / "assets/fonts/Poppins-Medium.ttf")}
CARD_NEEDS = {"text": ["title"], "stat": ["value"], "list": ["items"], "compare": ["left", "right"]}


def ease(x):
    x = min(1.0, max(0.0, x))
    return 1 - (1 - x) ** 3


def rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


# ---------- plan ----------

def load_plan(path):
    plan = json.loads(Path(path).read_text(encoding="utf-8"))
    base = Path(path).resolve().parent
    for key in ("video", "words"):
        if key not in plan:
            sys.exit(f'The plan has no "{key}".')
        plan[key] = str((base / plan[key]).resolve())
        if not Path(plan[key]).is_file():
            sys.exit(f"File not found: {plan[key]}")
    plan["theme"] = {**THEME, **plan.get("theme", {})}
    fixes = plan.get("fix", {})
    words = json.loads(Path(plan["words"]).read_text(encoding="utf-8"))
    for w in words:
        core = w["w"].strip(".,?!;:\"")
        if core in fixes:
            w["w"] = w["w"].replace(core, fixes[core])
    plan["word_list"] = words
    return plan


def snap(words, start, end):
    """Move a cut to word edges, with a little air that never reaches the next word."""
    inside = [i for i, w in enumerate(words) if (w["s"] + w["e"]) / 2 >= start and w["s"] < end]
    if not inside:
        return start, end, []
    a, b = inside[0], inside[-1]
    lo = words[a - 1]["e"] if a else 0
    hi = words[b + 1]["s"] if b + 1 < len(words) else words[b]["e"] + 0.5
    return (max(0, lo, words[a]["s"] - 0.1), max(words[b]["e"], min(hi - 0.02, words[b]["e"] + 0.25)), words[a:b + 1])


def build(plan, part):
    """Work out the output timeline of one part."""
    segs, caps, t = [], [], 0.0
    for start, end in part["segments"]:
        s, e, words = snap(plan["word_list"], start, end)
        s = round(s, 3)
        n = max(1, round((e - s) * FPS))
        segs.append({"s": s, "e": s + n / FPS, "t": t, "n": n})
        caps += [{"w": w["w"], "s": t + w["s"] - s, "e": t + w["e"] - s, "seg": len(segs)} for w in words]
        t += n / FPS
    cards = []
    for c in part.get("cards", []):
        home = [g for g in segs if g["s"] - 0.3 <= c["at"] < g["e"]]
        if home:  # a teaser can repeat a moment; the card belongs to the later, full telling
            at = home[-1]["t"] + max(0, c["at"] - home[-1]["s"])
            cards.append({**c, "t0": at, "t1": min(at + c.get("dur", 4), t - 0.1)})
    return {"segs": segs, "words": caps, "cards": cards, "len": t,
            "hook_end": segs[0]["n"] / FPS if len(segs) > 1 and part.get("hook") else 0}


def check(plan):
    bad, warn = [], []
    for n, part in enumerate(plan["parts"], 1):
        name = f"Part {n}"
        if not part.get("segments"):
            bad.append(f"{name}: no segments")
            continue
        if any(len(s) != 2 or s[1] <= s[0] for s in part["segments"]):
            bad.append(f"{name}: every segment needs [start, end] with end after start")
            continue
        tl = build(plan, part)
        if not tl["words"]:
            bad.append(f"{name}: no speech inside its segments")
            continue
        if not part.get("title"):
            bad.append(f"{name}: no title")
        if not part.get("hook"):
            warn.append(f"{name}: no hook")
        if not 15 <= tl["len"] <= 90:
            warn.append(f"{name}: {tl['len']:.0f} s long; 25-60 s usually works best")
        if not re.search(r"[.?!…]$", tl["words"][-1]["w"]):
            warn.append(f"{name}: ends on \"{tl['words'][-1]['w']}\", which may be mid-sentence")
        first = [w for w in tl["words"] if w["seg"] == 1]
        if first and first[0]["s"] > 0.5:
            warn.append(f"{name}: {first[0]['s']:.1f} s of silence before the first word")
        for key in ("hook", "title"):
            if len(part.get(key, "")) > 60:
                warn.append(f"{name}: the {key} is over 60 characters and will be small")
        if len(tl["cards"]) < len(part.get("cards", [])):
            bad.append(f"{name}: a card's \"at\" is outside the part's segments")
        for c in part.get("cards", []):
            kind = c.get("type")
            if kind not in CARD_NEEDS:
                bad.append(f"{name}: unknown card type {kind!r}")
            elif [k for k in CARD_NEEDS[kind] if k not in c]:
                bad.append(f"{name}: {kind} card needs {CARD_NEEDS[kind]}")
        order = sorted(tl["cards"], key=lambda c: c["t0"])
        for a, b in zip(order, order[1:]):
            if b["t0"] < a["t1"]:
                bad.append(f"{name}: the cards at {a['at']} and {b['at']} overlap")
        for c in order:
            if c["t1"] - c["t0"] < 1.2:
                warn.append(f"{name}: the card at {c['at']} shows for under 1.2 s")
    for m in bad:
        print("ERROR  ", m)
    for m in warn:
        print("warning", m)
    if not bad and not warn:
        print("Plan looks good.")
    return not bad


# ---------- source video ----------

def probe(video):
    info = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-of", "json", video],
                                     stdout=subprocess.PIPE, check=True).stdout)["streams"]
    v = next((s for s in info if s["codec_type"] == "video"), None)
    if not v or not any(s["codec_type"] == "audio" for s in info):
        sys.exit("The video needs both picture and sound.")
    w, h = v["width"], v["height"]
    turn = next((abs(int(float(d["rotation"]))) for d in v.get("side_data_list", []) if "rotation" in d), 0)
    if turn in (90, 270):
        w, h = h, w
    return w, h


def frames(video, start, count, w, h, fps=FPS):
    """Yield exactly `count` RGB frames, repeating the last one if the video runs out."""
    cmd = ["ffmpeg", "-v", "error", "-ss", f"{start:.3f}", "-i", video, "-an",
           "-vf", f"fps={fps},scale={w}:{h},setsar=1", "-frames:v", str(count), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, bufsize=w * h * 3)
    last = np.zeros((h, w, 3), np.uint8)
    for _ in range(count):
        raw = p.stdout.read(w * h * 3)
        if len(raw) == w * h * 3:
            last = np.frombuffer(raw, np.uint8).reshape(h, w, 3)
        yield last
    p.stdout.close()
    p.wait()


def track(video, seg, sw, sh):
    """Face centre and height (0-1 of the frame) for each output frame of a segment."""
    rate = 6
    dw = 640 if sw >= sh else 360
    dh = round(dw * sh / sw / 2) * 2
    n = max(1, math.ceil(seg["n"] * rate / FPS))
    det = cv2.FaceDetectorYN.create(str(ROOT / "assets/face_detection_yunet_2023mar.onnx"), "", (dw, dh), 0.7)
    seen, cuts, prev, last = [], [0], None, None
    for i, f in enumerate(frames(video, seg["s"], n, dw, dh, rate)):
        small = cv2.resize(f, (32, 18)).astype(np.int16)
        if prev is not None and np.abs(small - prev).mean() > 28:
            cuts.append(i)
            last = None
        prev = small
        _, faces = det.detect(cv2.cvtColor(f, cv2.COLOR_RGB2BGR))
        pick = None
        if faces is not None:
            def rank(b):
                near = 1 if last is None else 1 / (1 + 6 * abs((b[0] + b[2] / 2) / dw - last[0]))
                return b[2] * b[3] * near
            b = max(faces, key=rank)
            pick = last = ((b[0] + b[2] / 2) / dw, (b[1] + b[3] / 2) / dh, b[3] / dh)
        seen.append(pick)
    out = np.zeros((n, 3))
    for a, b in zip(cuts, cuts[1:] + [n]):         # each camera shot is smoothed alone
        known = [i for i in range(a, b) if seen[i]]
        if not known:
            out[a:b] = (0.5, 0.42, 0)
            continue
        for k in range(3):
            v = np.interp(range(a, b), known, [seen[i][k] for i in known])
            hold, still = v[0], []
            for x in v:                            # ignore small head movement
                hold = hold if abs(x - hold) < (0.035 if k < 2 else 0.05) else hold + (x - hold) * 0.5
                still.append(hold)
            pad = np.pad(still, 4, "edge")
            out[a:b, k] = np.convolve(pad, np.ones(9) / 9, "valid")
    src = np.arange(seg["n"]) * rate / FPS
    if len(cuts) > 1:
        return out[np.minimum(src.round().astype(int), n - 1)], bool(any(seen))
    return np.stack([np.interp(src, range(n), out[:, k]) for k in range(3)], 1), bool(any(seen))


def crop(frame, face, bw, bh, zoom):
    fh, fw = frame.shape[:2]
    cx, cy, size = face
    ch = fh if size <= 0 else min(fh, max(fh * 0.5, size * fh / 0.36))
    ch = ch / zoom
    cw = ch * bw / bh
    if cw > fw:
        cw, ch = fw, fw * bh / bw
    x = min(max(cx * fw - cw / 2, 0), fw - cw)
    y = min(max(cy * fh - ch * 0.42, 0), fh - ch)
    m = np.float32([[bw / cw, 0, -x * bw / cw], [0, bh / ch, -y * bh / ch]])
    return cv2.warpAffine(frame, m, (bw, bh), flags=cv2.INTER_AREA if cw > bw else cv2.INTER_CUBIC,
                          borderMode=cv2.BORDER_REPLICATE)


# ---------- drawing ----------

class Look:
    def __init__(self, plan, number, part, total):
        self.th, self.part, self.no, self.total = plan["theme"], part, number, total
        self.handle = plan.get("handle", "")
        self.end_text = plan.get("end_text", "Follow for Part {next}")
        self.last_text = plan.get("last_text", "Follow for more")
        self.show_words = plan.get("captions", True)
        self.base = self.background()

    @lru_cache(maxsize=None)
    def font(self, size, bold=True):
        return ImageFont.truetype(self.th["font_bold" if bold else "font_medium"], size)

    def col(self, name):
        return rgb(self.th[name])

    def wrap(self, text, font, width):
        lines, line = [], ""
        for w in text.split():
            if line and font.getlength(f"{line} {w}") > width:
                lines.append(line)
                line = w
            else:
                line = f"{line} {w}".strip()
        return lines + [line]

    def fit(self, text, width, height, biggest, smallest=24, bold=True):
        for size in range(biggest, smallest - 1, -2):
            f = self.font(size, bold)
            lines = self.wrap(text, f, width)
            if len(lines) * size * 1.2 <= height and all(f.getlength(ln) <= width for ln in lines):
                break
        return f, lines, size

    def background(self):
        c = np.array(self.col("background"), float)
        glow = np.array(self.col("accent"), float)
        yy, xx = np.mgrid[0:H, 0:W]
        d = np.clip(1 - np.hypot((xx - W / 2) / 900, (yy - 820) / 1100), 0, 1)[..., None] ** 2
        img = Image.fromarray(np.clip(c + (glow - c) * d * 0.13, 0, 255).astype(np.uint8))
        dr = ImageDraw.Draw(img)
        gap = 12
        bar = (BW - gap * (self.total - 1)) / self.total
        for i in range(self.total if self.total > 1 else 0):
            x = X0 + i * (bar + gap)
            on = i < self.no
            faint = tuple(int(b + (t - b) * 0.22) for b, t in zip(self.col("background"), self.col("text")))
            dr.rounded_rectangle((x, 140, x + bar, 150), 5, fill=self.col("accent") if on else faint)
        if self.total > 1:
            dr.text((X0, 192), f"PART {self.no}/{self.total}", self.col("accent"), self.font(34), anchor="lm")
        if self.handle:
            dr.text((X0 + BW, 192), self.handle, self.col("muted"), self.font(32, False), anchor="rm")
        return np.array(img)

    @lru_cache(maxsize=4)
    def headline(self, text, hook):
        im = Image.new("RGBA", (BW, 200))
        f, lines, size = self.fit(text, BW, 196, 74)
        dr = ImageDraw.Draw(im)
        y = 100 - len(lines) * size * 0.6
        for ln in lines:
            dr.text((BW / 2, y + size * 0.6), ln, self.col("accent" if hook else "text"), f, anchor="mm")
            y += size * 1.2
        return np.array(im)

    @lru_cache(maxsize=8)
    def caption(self, words, active):
        im = Image.new("RGBA", (BW + 40, 150))
        dr = ImageDraw.Draw(im)
        text = " ".join(words)
        size = 76
        while size > 30 and self.font(size).getlength(text) > BW:
            size -= 2
        f = self.font(size)
        x = (BW + 40 - f.getlength(text)) / 2
        for i, w in enumerate(words):
            dr.text((x, 75), w, self.col("accent" if i == active else "text"), f, anchor="lm",
                    stroke_width=7, stroke_fill=(0, 0, 0))
            x += f.getlength(w + " ")
        return np.array(im)

    @lru_cache(maxsize=40)
    def shape(self, w, h, radius, grow=0):
        im = Image.new("L", (w * 2, h * 2))
        ImageDraw.Draw(im).rounded_rectangle((0, 0, w * 2 - 1, h * 2 - 1), (radius + grow) * 2, fill=255)
        return np.array(im.resize((w, h), Image.LANCZOS))

    def panel(self):
        im = Image.new("RGBA", (BW, CARD_H))
        ImageDraw.Draw(im).rounded_rectangle((1, 1, BW - 2, CARD_H - 2), 32, fill=self.col("card"),
                                             outline=self.col("accent"), width=3)
        return im, ImageDraw.Draw(im)

    def number(self, card, p):
        v = card["value"]
        if not isinstance(v, (int, float)):
            return str(v)
        places = len(str(v).split(".")[1]) if isinstance(v, float) else 0
        return f"{card.get('prefix', '')}{v * p:,.{places}f}{card.get('suffix', '')}"

    def card(self, c, t):
        """One card at time t seconds after it opened."""
        length = c["t1"] - c["t0"]
        im, dr = self.panel()
        kind, tx, ac, mu = c["type"], self.col("text"), self.col("accent"), self.col("muted")
        inner = BW - 100
        if kind == "text":
            room = 150 if c.get("sub") else 220
            f, lines, size = self.fit(c["title"], inner, room, 64)
            y = (CARD_H - (60 if c.get("sub") else 0)) / 2 - len(lines) * size * 0.6
            for ln in lines:
                dr.text((BW / 2, y + size * 0.6), ln, tx, f, anchor="mm")
                y += size * 1.2
            if c.get("sub"):
                g, sub, gs = self.fit(c["sub"], inner, 44, 34, 20, False)
                dr.text((BW / 2, CARD_H - 48), sub[0], mu, g, anchor="mm")
        elif kind == "stat":
            f, _, _ = self.fit(self.number(c, 1), inner, 150, 116)
            label = c.get("label")
            dr.text((BW / 2, 108 if label else CARD_H / 2), self.number(c, ease(t / 0.9)), ac, f, anchor="mm")
            if label:
                g, lines, _ = self.fit(label, inner, 48, 40, 20, False)
                dr.text((BW / 2, 212), lines[0], tx, g, anchor="mm")
        elif kind == "list":
            items = c["items"][:4]
            step = min(1.6, (length - 0.8) / len(items))
            row = (CARD_H - 40) / len(items)
            size = min(self.fit(it, inner - 70, 60, min(48, int(row * 0.62)), 20)[2] for it in items)
            for i, it in enumerate(items):
                p = ease((t - 0.2 - i * step) / 0.3)
                if p <= 0:
                    continue
                y = 20 + row * (i + 0.5)
                x = 50 - 40 * (1 - p)
                r = min(24, row * 0.36)
                dr.ellipse((x, y - r, x + 2 * r, y + r), fill=ac)
                dr.text((x + r, y), str(i + 1), self.col("card"), self.font(int(r * 1.2)), anchor="mm")
                dr.text((x + 70, y), it, tx, self.font(size), anchor="lm")
        elif kind == "compare":
            sides = [c["left"], c["right"]]
            nums = [s["value"] for s in sides]
            top = max([abs(n) for n in nums if isinstance(n, (int, float))] or [1]) or 1
            for i, s in enumerate(sides):
                y = 40 + i * 108
                p = ease((t - 0.2 - i * 0.35) / 0.7)
                colour = ac if i else mu
                g, lines, _ = self.fit(s["label"], inner * 0.6, 40, 32, 18, False)
                dr.text((50, y + 14), lines[0], tx, g, anchor="lm")
                shown = self.number({**{k: c[k] for k in ("prefix", "suffix") if k in c}, **s}, p)
                dr.text((BW - 50, y + 14), shown, colour, self.font(40), anchor="rm")
                full = abs(s["value"]) / top if isinstance(s["value"], (int, float)) else 1
                dr.rounded_rectangle((50, y + 46, 50 + inner, y + 66), 10, fill=self.col("background"))
                if full * p > 0.02:
                    dr.rounded_rectangle((50, y + 46, 50 + inner * full * p, y + 66), 10, fill=colour)
        return np.array(im)

    @lru_cache(maxsize=2)
    def pill(self, text):
        f = self.font(44)
        w = int(f.getlength(text)) + 90
        im = Image.new("RGBA", (w, 96))
        dr = ImageDraw.Draw(im)
        dr.rounded_rectangle((0, 0, w - 1, 95), 48, fill=self.col("accent"))
        dr.text((w / 2, 48), text, self.col("background"), f, anchor="mm")
        return np.array(im)


def paste(img, patch, x, y, alpha=1.0):
    x, y = int(round(x)), int(round(y))
    x1, y1 = max(0, x), max(0, y)
    x2, y2 = min(W, x + patch.shape[1]), min(H, y + patch.shape[0])
    if x2 <= x1 or y2 <= y1 or alpha <= 0:
        return
    p = patch[y1 - y:y2 - y, x1 - x:x2 - x]
    a = p[..., 3:].astype(np.float32) * (alpha / 255)
    spot = img[y1:y2, x1:x2]
    spot[:] = (spot + (p[..., :3] - spot.astype(np.float32)) * a + 0.5).astype(np.uint8)


def group_words(words):
    """Two or three words at a time, never across a cut, a full stop or a pause."""
    groups, cur = [], []
    for w in words:
        if cur and (len(cur) == 3 or len(" ".join(c["w"] for c in cur)) + len(w["w"]) > 18
                    or w["s"] - cur[-1]["e"] > 0.45 or w["seg"] != cur[-1]["seg"]
                    or re.search(r"[.?!,;:…]$", cur[-1]["w"])):
            groups.append(cur)
            cur = []
        cur.append(w)
    return groups + ([cur] if cur else [])


def paint(look, tl, groups, t, seg, frame, face):
    img = look.base.copy()
    part = look.part
    hook_end = tl["hook_end"]
    in_hook = bool(part.get("hook")) and (t < hook_end or hook_end == 0 and t < 3)
    if in_hook:
        paste(img, look.headline(part["hook"], True), X0, 232)
    else:
        p = ease((t - (hook_end or 3)) / 0.3)
        paste(img, look.headline(part["title"], False), X0, 232 + 24 * (1 - p), p)

    live = next((c for c in tl["cards"] if c["t0"] <= t < c["t1"]), None)
    p = min(ease((t - live["t0"]) / 0.35), ease((live["t1"] - t) / 0.3)) if live else 0
    bh = int(round((BOX_FULL + (BOX_SMALL - BOX_FULL) * p) / 2)) * 2
    punch = 0.09 * (1 - ease((t - seg["t"]) / 0.45))
    drift = 0.05 * (t - seg["t"]) / max(4, seg["n"] / FPS)
    pic = crop(frame, face, BW, bh, 1 + punch + drift)
    edge = 6
    ring = look.shape(BW + 2 * edge, bh + 2 * edge, 40, edge)
    paste(img, np.dstack([np.broadcast_to(np.uint8(look.col("accent")), ring.shape + (3,)), ring]), X0 - edge, BOX_Y - edge)
    paste(img, np.dstack([pic, look.shape(BW, bh, 40)]), X0, BOX_Y)
    if live:
        paste(img, look.card(live, t - live["t0"]), X0, CARD_Y + 60 * (1 - p), p)

    if look.show_words:
        for i, g in enumerate(groups):
            stop = groups[i + 1][0]["s"] if i + 1 < len(groups) else tl["len"]
            if g[0]["s"] <= t < min(stop, g[-1]["e"] + 0.5):
                active = max(k for k, w in enumerate(g) if w["s"] <= t)
                rise = 14 * (1 - ease((t - g[0]["s"]) / 0.12))
                paste(img, look.caption(tuple(w["w"] for w in g), active), X0 - 20, CAP_Y - 75 + rise)
                break

    left = tl["len"] - t
    text = look.end_text.format(next=look.no + 1) if look.no < look.total else look.last_text
    if text and left < 2.2:
        pill = look.pill(text)
        q = ease((2.2 - left) / 0.3)
        paste(img, pill, (W - pill.shape[1]) / 2, BOX_Y + bh - 130 + 40 * (1 - q), q)
    return img


# ---------- output ----------

def sound(tl):
    """Join the segments with 15 ms fades so cuts do not click, then set phone loudness."""
    f = []
    for i, g in enumerate(tl["segs"]):
        d = g["n"] / FPS
        f.append(f"[1:a]atrim={g['s']:.3f}:{g['s'] + d:.3f},asetpts=PTS-STARTPTS,aresample=48000,apad=whole_dur={d:.4f},"
                 f"afade=t=in:d=0.015,afade=t=out:st={d - 0.015:.3f}:d=0.015[a{i}]")
    joined = "".join(f"[a{i}]" for i in range(len(f)))
    return ";".join(f) + f";{joined}concat=n={len(f)}:v=0:a=1,loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000[a]"


def render(plan, number, out, preview=False):
    part = plan["parts"][number - 1]
    tl = build(plan, part)
    look = Look(plan, number, part, len(plan["parts"]))
    groups = group_words(tl["words"])
    vw, vh = probe(plan["video"])
    k = min(1, 1080 / min(vw, vh))
    sw, sh = round(vw * k / 2) * 2, round(vh * k / 2) * 2
    tracks = []
    for g in tl["segs"]:
        path, found = track(plan["video"], g, sw, sh)
        tracks.append(path)
        if not found:
            print(f"  note: no face found around {g['s']:.0f}-{g['e']:.0f} s, using the middle of the picture")
    if preview:
        times = {0.0, tl["len"] * 0.5, tl["len"] - 0.5} | {c["t0"] + (c["t1"] - c["t0"]) * 0.75 for c in tl["cards"]}
        shots = []
        for t in sorted(times)[:8]:
            i = max(j for j, g in enumerate(tl["segs"]) if g["t"] <= t)
            g = tl["segs"][i]
            n = min(g["n"] - 1, int((t - g["t"]) * FPS))
            frame = next(frames(plan["video"], g["s"] + n / FPS, 1, sw, sh))
            shots.append(cv2.resize(paint(look, tl, groups, t, g, frame, tracks[i][n]), (432, 768), interpolation=cv2.INTER_AREA))
        file = out / f"preview_{number:02}.jpg"
        Image.fromarray(np.hstack(shots)).save(file, quality=88)
        print(f"  {file}")
        return
    file = out / f"part_{number:02}.mp4"
    enc = subprocess.Popen(
        ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
         "-i", plan["video"], "-filter_complex", sound(tl), "-map", "0:v", "-map", "[a]",
         "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-pix_fmt", "yuv420p", "-colorspace", "bt709",
         "-c:a", "aac", "-b:a", "192k", "-t", f"{tl['len']:.3f}", "-movflags", "+faststart", str(file)],
        stdin=subprocess.PIPE)
    try:
        for g, path in zip(tl["segs"], tracks):
            for n, frame in enumerate(frames(plan["video"], g["s"], g["n"], sw, sh)):
                enc.stdin.write(paint(look, tl, groups, g["t"] + n / FPS, g, frame, path[n]).tobytes())
        enc.stdin.close()
    except BrokenPipeError:
        pass
    if enc.wait():
        sys.exit("ffmpeg could not write the video; its message is above.")
    print(f"  {file}  {tl['len']:.1f} s")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("plan")
    ap.add_argument("--out", default="clips")
    ap.add_argument("--part", type=int)
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--preview", action="store_true")
    a = ap.parse_args()
    plan = load_plan(a.plan)
    if not check(plan):
        sys.exit(1)
    if a.check:
        return
    if a.part and not 1 <= a.part <= len(plan["parts"]):
        sys.exit(f"The plan has {len(plan['parts'])} parts.")
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    for n in [a.part] if a.part else range(1, len(plan["parts"]) + 1):
        print(f"Part {n}/{len(plan['parts'])}: {plan['parts'][n - 1].get('title', '')}")
        render(plan, n, out, a.preview)
    if not a.preview:
        posts = [f"part_{n:02}.mp4\n{p.get('caption', p['title'])}\n" for n, p in enumerate(plan["parts"], 1)]
        (out / "posts.txt").write_text("\n".join(posts), encoding="utf-8")


if __name__ == "__main__":
    main()
