"""Run with: python -m unittest discover tests   (needs ffmpeg; downloads nothing)"""
import json, subprocess, sys, tempfile, unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "skills/clip-maker/scripts"
sys.path.insert(0, str(SCRIPTS))
import render
import transcribe


def video(path, size="640x360", seconds=24, sound=True):
    cmd = ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=s={size}:r=25:d={seconds}"]
    if sound:
        cmd += ["-f", "lavfi", "-i", f"sine=f=220:d={seconds}", "-c:a", "aac"]
    subprocess.run(cmd + ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(path)], check=True)


class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.words = [{"w": f"word{i}" + ("." if i % 5 == 4 else ""), "s": i * 0.5, "e": i * 0.5 + 0.4} for i in range(40)]
        (self.dir / "words.json").write_text(json.dumps(self.words))

    def tearDown(self):
        self.tmp.cleanup()

    def plan(self, **part):
        data = {"video": "v.mp4", "words": "words.json", "parts": [
            {"title": "A title", "hook": "A hook", "segments": [[10, 12.4], [0, 4.9]], **part}]}
        path = self.dir / "plan.json"
        path.write_text(json.dumps(data))
        return path

    def test_srt(self):
        f = self.dir / "a.srt"
        f.write_text("1\n00:00:01,000 --> 00:00:03,000\n<i>Hello big</i> world\n\n2\n00:00:04,000 --> 00:00:05,000\nBye\n")
        w = transcribe.read_captions(f)
        self.assertEqual([x["w"] for x in w], ["Hello", "big", "world", "Bye"])
        self.assertEqual((w[0]["s"], w[3]["s"]), (1.0, 4.0))

    def test_youtube_vtt_has_no_repeats(self):
        f = self.dir / "a.vtt"
        f.write_text("WEBVTT\n\n00:00:00.000 --> 00:00:02.000\n \nso<00:00:00.500><c> today</c>\n\n"
                     "00:00:02.000 --> 00:00:02.010\nso today\n \n\n"
                     "00:00:02.010 --> 00:00:04.000\nso today\nwe<00:00:02.900><c> start</c>\n")
        w = transcribe.read_captions(f)
        self.assertEqual([x["w"] for x in w], ["so", "today", "we", "start"])
        self.assertEqual(w[3]["s"], 2.9)

    def test_cuts_never_reach_the_next_word(self):
        s, e, inside = render.snap(self.words, 1.0, 2.5)
        self.assertEqual([w["w"] for w in inside], ["word2", "word3", "word4."])
        self.assertLess(e, self.words[5]["s"])
        self.assertGreaterEqual(s, self.words[1]["e"])

    def test_check_finds_mistakes(self):
        video(self.dir / "v.mp4", seconds=1)
        good = render.load_plan(self.plan())
        self.assertTrue(render.check(good))
        for cards in ([{"at": 99, "type": "text", "title": "x"}], [{"at": 1, "type": "nope"}], [{"at": 1, "type": "stat"}],
                      [{"at": 0, "type": "text", "title": "x"}, {"at": 1, "type": "text", "title": "y"}]):
            self.assertFalse(render.check(render.load_plan(self.plan(cards=cards))), cards)

    def test_render_landscape_and_portrait(self):
        cards = [{"at": 0.5, "dur": 2, "type": "compare", "left": {"label": "a", "value": 1}, "right": {"label": "b", "value": 3}}]
        for size in ("640x360", "360x640"):
            video(self.dir / "v.mp4", size)
            render.render(render.load_plan(self.plan(cards=cards)), 1, self.dir)
            info = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(self.dir / "part_01.mp4")],
                                             capture_output=True, check=True).stdout)["streams"]
            v, a = info
            self.assertEqual((v["width"], v["height"]), (1080, 1920))
            self.assertLess(abs(float(v["duration"]) - float(a["duration"])), 0.08)

    def test_silent_video_is_refused(self):
        video(self.dir / "v.mp4", sound=False, seconds=2)
        with self.assertRaises(SystemExit):
            render.probe(str(self.dir / "v.mp4"))
        with self.assertRaises(SystemExit):
            transcribe.load_audio(self.dir / "v.mp4")


if __name__ == "__main__":
    unittest.main()
