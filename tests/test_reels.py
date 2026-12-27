"""python -m unittest discover tests   (no network, no keys, posts nothing)"""
import datetime, json, os, sys, tempfile, unittest
from unittest import mock

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path[:0] = [os.path.join(ROOT, "bot"), os.path.join(ROOT, "pipeline")]
import draft, footage, free_llm, make_story, poll, stock  # noqa: E402

EMPTY = {"drafts": {}}


def story(title, score=8, leak=False):
    return {"title": title, "score": score, "leak": leak, "notes": "n"}


class ChooseReels(unittest.TestCase):
    def titles(self, stories, count=2, state=EMPTY):
        return [s["title"] for s in draft.choose_reels(state, stories, count)[0]]

    def test_phone_leak_beats_app_news(self):
        self.assertEqual(self.titles([story("BharatPe gets RBI approval"), story("Redmi Note 18 leaked", leak=True)], 1),
                         ["Redmi Note 18 leaked"])

    def test_confirmed_phone_beats_leaked_phone(self):
        self.assertEqual(self.titles([story("Pixel 11a leaked", leak=True), story("Lava Shark 3 5G launched in India")], 1),
                         ["Lava Shark 3 5G launched in India"])

    def test_other_leaks_never_become_reels(self):
        self.assertEqual(self.titles([story("Flipkart may shut Shopsy", leak=True), story("UPI fee deferred")]), ["UPI fee deferred"])

    def test_policy_and_software_stories_are_not_gadgets(self):
        for t in ("Dutch Court Bans Meta Smart Glasses", "US FCC Retroactively Bans 9 DJI Drone Companies",
                  "Oppo Rolls Out ColorOS 17 December Update"):
            self.assertFalse(draft.is_gadget({"title": t}), t)
        self.assertTrue(draft.is_gadget({"title": "Oppo Reno 17 Series Teased for India"}))

    def test_weak_stories_leave_second_slot_empty_but_main_reel_is_made(self):
        self.assertEqual(self.titles([story("UPI fee deferred", 4), story("CRED buys Newtap", 3)]), ["UPI fee deferred"])

    def test_recent_company_waits(self):
        now = datetime.datetime.now(draft.IST).isoformat()
        state = {"drafts": {"a": {"title": "Oppo Reno 17 teased", "kind": "main", "status": "published", "created": now}}}
        self.assertEqual(self.titles([story("Oppo A7 Ultra launched"), story("Vivo V80 phone launched")], 1, state),
                         ["Vivo V80 phone launched"])


class Repeats(unittest.TestCase):
    def test_reworded_title(self):
        self.assertTrue(poll._similar("Dutch Court Bans Meta Smart Glasses Over Privacy Concerns",
                                      "Meta Smart Glasses Banned in Netherlands Over Privacy Concerns"))

    def test_different_news_is_kept(self):
        for a, b in (("Apple Releases iOS 27.3 with New Features", "Apple Releases iOS 27.3.1 to Fix Active Exploits"),
                     ("Google Pixel 11a Specs Leaked", "Google Pixel 11 Series Leaked Price Hike in India"),
                     ("Samsung Galaxy S28 Battery Leak", "Samsung Galaxy S27 Series Leaked Pricing and Launch Timeline")):
            self.assertFalse(poll._similar(a, b), (a, b))

    def test_gemini_check(self):
        with mock.patch.object(free_llm, "gemini", return_value='{"repeats": [{"new": 1, "posted": 0}, {"new": 9, "posted": 0}]}'):
            self.assertEqual(free_llm.repeats(["a", "b"], ["c"]), {1})
        with mock.patch.object(free_llm, "gemini", side_effect=RuntimeError("busy")):
            self.assertEqual(free_llm.repeats(["a"], ["c"]), set())


class Footage(unittest.TestCase):
    scenes = [{"line": "Meta glasses banned.", "search": "smart glasses"}, {"line": "The fine is huge.", "search": "court building"}]
    cands = [{"id": "1", "thumb": "u", "tags": "glass, wood, milk", "kind": "photo"},
             {"id": "2", "thumb": "u", "tags": "smart, glasses, man", "kind": "photo"}]

    def choose(self, ask):
        with mock.patch.object(footage, "pool", return_value=self.cands):
            return {i: c["id"] for i, c in footage.choose(self.scenes, "s", ask=ask, thumb=lambda u: "x").items()}

    def test_ratings_decide(self):
        rate = lambda *r: lambda p, i: json.dumps({"pictures": [
            {"picture": n, "shows": "", "subject": s, "lines": l} for n, s, l in r]})
        self.assertEqual(self.choose(rate((0, 0, []), (1, 3, []))), {0: "2"})          # milk is never used
        self.assertEqual(self.choose(rate((0, 2, []), (1, 3, []))), {0: "2", 1: "1"})  # clearest first, the other fills in
        self.assertEqual(self.choose(rate((0, 1, [1]), (1, 1, []))), {1: "1"})         # fits one line's own words only

    def test_without_gemini_only_exact_tags(self):
        def busy(p, i):
            raise RuntimeError("busy")
        self.assertEqual(self.choose(busy), {0: "2"})
        self.assertFalse(stock.exact("smart glasses on wooden table", "glass, wood, table, milk"))

    def test_figure(self):
        self.assertEqual(footage.figure({"detail": "From ₹13,999 in India"}), "₹13,999")
        self.assertEqual(footage.figure({"detail": "Android 16", "fact": "6,000mAh battery"}), "6,000mAh")
        self.assertEqual(footage.figure({"detail": "Court ban in Netherlands"}), "")


class Leaks(unittest.TestCase):
    def test_label_once_and_on_video(self):
        with tempfile.TemporaryDirectory() as d:
            json.dump({"slides": [{"tag": "APPLE"}]}, open(os.path.join(d, "spec.json"), "w"))
            open(os.path.join(d, "caption.txt"), "w").write("LEAK: iPhone 20 design\nSource: 9to5Mac\n")
            draft.label_leak(d)
            self.assertTrue(open(os.path.join(d, "caption.txt")).read().startswith("🚨 LEAK: iPhone 20 design\n⚠️ Not officially"))
            self.assertTrue(make_story.is_leak(d))
            ch = make_story.chapters_of([{"line": "Hi there.", "kicker": "HOOK", "fact": "F", "dur": 2.0}])
            make_story.build_ass(ch, os.path.join(d, "a.ass"), 2.0, "", total=4.0, leak=True)
            self.assertIn("LEAKED · NOT CONFIRMED", open(os.path.join(d, "a.ass")).read())


class Captions(unittest.TestCase):
    def test_long_caption_shrinks(self):
        self.assertEqual(make_story.cap_size("LEAKED GLASS"), 88)
        self.assertLess(make_story.cap_size("BEZEL-FREE QUAD-CURVED DISPLAY"), 88)


class Spares(unittest.TestCase):
    def test_spare_belongs_to_its_batch(self):
        st = {"spares": {"batch": "2026-12-28-am", "stories": [story("x")]}}
        self.assertTrue(poll.has_spare(st, "2026-12-28-am"))
        self.assertFalse(poll.has_spare(st, "2026-12-28-pm"))
        self.assertFalse(poll.has_spare({}, None))


if __name__ == "__main__":
    unittest.main()
