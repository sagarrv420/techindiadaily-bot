"""python -m unittest discover tests   (no network, no keys, posts nothing)"""
import datetime, json, os, sys, tempfile, unittest
from unittest import mock

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path[:0] = [os.path.join(ROOT, "bot"), os.path.join(ROOT, "pipeline")]
import common, cover, digits, draft, factcheck, footage, free_llm, hookscore, make_story, poll, post_video, publish, stock, youtube  # noqa: E402

EMPTY = {"drafts": {}}


def story(title, score=8, leak=False):
    return {"title": title, "score": score, "leak": leak, "notes": "n"}


class ChooseReels(unittest.TestCase):
    def titles(self, stories, count=2, state=EMPTY):
        return [s["title"] for s in draft.choose_reels(state, stories, count)[0]]

    def test_biggest_news_wins_whatever_the_topic(self):
        self.assertEqual(self.titles([story("OpenAI launches GPT-6 in India", 9), story("Lava Shark 3 5G launched", 7)], 1),
                         ["OpenAI launches GPT-6 in India"])
        self.assertEqual(self.titles([story("Lava Shark 3 5G launched", 9), story("UPI fee deferred", 7)], 1),
                         ["Lava Shark 3 5G launched"])

    def test_second_reel_is_another_kind_of_story(self):
        stories = [story("Lava Shark 3 5G launched", 8), story("Vivo V80 launched", 8), story("ISRO launches Gaganyaan test", 7)]
        self.assertEqual(self.titles(stories), ["Lava Shark 3 5G launched", "ISRO launches Gaganyaan test"])
        stories[1]["score"] = 10  # much bigger news still wins
        self.assertEqual(self.titles(stories), ["Vivo V80 launched", "ISRO launches Gaganyaan test"])
        self.assertEqual(self.titles([story("Lava Shark 3 5G launched", 10), story("Vivo V80 launched", 10),
                                      story("ISRO launches Gaganyaan test", 6)]), ["Lava Shark 3 5G launched", "Vivo V80 launched"])

    def test_last_reels_kind_waits(self):
        now = datetime.datetime.now(draft.IST).isoformat()
        state = {"drafts": {"a": {"title": "Oppo Reno 17 teased", "kind": "main", "status": "published", "created": now}}}
        self.assertEqual(self.titles([story("Vivo V80 launched", 8), story("UPI fee deferred", 7)], 1, state), ["UPI fee deferred"])

    def test_confirmed_news_beats_a_leak_of_equal_score(self):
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


class EverydayStories(unittest.TestCase):
    def shortlist(self, *everyday, **kw):
        items = [{"title": f"Story {i}", "summary": "", "source": "X", "official": True, "age_h": 1} for i in range(len(everyday))]
        got = {"stories": [dict(index=i, also=[], big_name=3, india=3, visual=2, share=3, rumour=False, why="", everyday=e)
                           for i, e in enumerate(everyday)]}
        with mock.patch.object(free_llm, "headlines", return_value=items), \
                mock.patch.object(free_llm, "gemini", return_value=json.dumps(got)):
            return [r["title"] for r in free_llm.shortlist("", "today", **kw)]

    def test_only_phones_apps_and_money(self):
        self.assertEqual(self.shortlist(False, True), ["Story 1"])
        self.assertEqual(self.shortlist(False, False), ["Story 0", "Story 1"])  # a day with nothing else still gets its reel
        self.assertEqual(self.shortlist(False, True, only=__import__("re").compile("Story")), ["Story 0", "Story 1"])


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

    def test_small_pictures_fill_at_most_half(self):
        r = [{"picture": n, "subject": 2 if n == 0 else 1, "lines": []} for n in range(9)] + [{"picture": 9, "subject": 0, "lines": []}]
        self.assertEqual(sorted(footage.assign(r, 7)), [0, 2, 4, 6])
        self.assertEqual(footage.assign(r[1:], 7), {})  # nothing clear at all: graphics only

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


class Digits(unittest.TestCase):
    def test_numbers_are_read_as_digits(self):
        for said, shown in {
            "Three point six three crore rupees stolen": "₹3.63 crore stolen",
            "froze sixty eight lakh rupees in mule accounts": "froze ₹68 lakh in mule accounts",
            "Twenty-three thousand nine hundred ninety-nine rupees, on sale now": "₹23,999, on sale now",
            "One hundred thousand euros daily fine for Meta?": "€100,000 daily fine for Meta?",
            "faces 100,000 euro daily fines": "faces €100,000 daily fines",
            "January seventh India launch teased.": "January 7 India launch teased.",
            "on the twenty third of December twenty twenty-six": "on the 23 December 2026",
            "one lakh thirty four thousand nine hundred rupees": "₹1,34,900",
            "79,900 rupees, up twenty percent": "₹79,900, up 20%",
            "35 million dollars, about 325 crore rupees": "$35 million, about ₹325 crore",
        }.items():
            self.assertEqual(digits.on_screen(said), shown)

    def test_other_words_stay(self):
        for t in ("One of two phones may first reach India", "Seven Eleven sells crore rupees of snacks", "between twenty and thirty thousand",
                  "₹3.63 crore stolen", "It weighs two pounds", "the first, second and third", "a 79,900-rupee phone", "OnePlus 15 at ₹72,999"):
            self.assertEqual(digits.on_screen(t), t)

    def test_voice_keeps_words_and_captions_keep_time(self):
        line = "Three point six three crore rupees, gone in a day."
        post = {"caption": line + " #UPI", "reel_hook": line, "scenes": [{"line": line, "fact": line}]}
        draft_text = __import__("textclean")
        draft_text.clean_post(post)
        self.assertEqual(post["scenes"][0]["line"], line)
        for t in (post["caption"], post["reel_hook"], post["scenes"][0]["fact"]):
            self.assertTrue(t.startswith("₹3.63 crore, gone"), t)
        words = digits.timed_words(line)
        self.assertEqual([w for w, _ in words], ["₹3.63", "crore,", "gone", "in", "a", "day."])
        self.assertGreater(words[0][1], 3 * words[2][1])

    def test_long_hook_is_not_cut_in_mid_sentence(self):
        post = {"slides": [{}], "reel_hook": "₹23,999 starts Nothing's cheapest phone in India since the 3a",
                "hook_options": ["Nothing Phone 4c starts at ₹23,999"]}
        self.assertEqual(draft.reel_hook(post), "Nothing Phone 4c starts at ₹23,999")


class ShortReel(unittest.TestCase):
    def test_only_the_midday_reel_is_short(self):
        self.assertTrue(draft.is_short("2026-12-28-am", 2))
        for batch, rank, kind, series in (("2026-12-28-am", 1, "main", None), ("2026-12-28-pm", 1, "main", None),
                                          ("2026-12-28-am", 2, "single", None), ("2027-01-02-am", 4, "main", "ai2027")):
            self.assertFalse(draft.is_short(batch, rank, kind, series), (batch, rank, kind))

    def test_make_post_marks_it(self):
        post = {"slug": "x", "title": "X", "reel_hook": "UPI fee deferred", "hook_options": ["Other hook"]}
        with tempfile.TemporaryDirectory() as root, mock.patch.multiple(
                draft, ROOT=root, write=mock.DEFAULT, save=mock.DEFAULT, write_hook=mock.DEFAULT, render=mock.DEFAULT,
                save_state=mock.DEFAULT, check_facts=mock.Mock(return_value={"facts": "ok"})) as m:
            m["write"].side_effect = lambda *a, **k: dict(post)
            m["save"].side_effect = lambda p, d: os.makedirs(d)
            state = {"drafts": {}}
            short, long = draft.make_post(state, "n", "main", 2, "2026-12-28-am"), draft.make_post(state, "n", "main", 1, "2026-12-28-am")
            self.assertTrue(make_story.is_short(os.path.join(root, "drafts", short)))
            self.assertFalse(make_story.is_short(os.path.join(root, "drafts", long)))
            self.assertIn("SHORT one", m["write"].call_args_list[0].args[1])
            self.assertNotIn("SHORT one", m["write"].call_args_list[1].args[1])
        self.assertTrue(state["drafts"][short]["short"])

    def test_ends_with_a_share(self):
        scenes = [{"line": "UPI fee is on hold."}]
        make_story.ensure_send_line(scenes)
        make_story.ensure_send_line(scenes)
        self.assertEqual([s["line"] for s in scenes], ["UPI fee is on hold.", make_story.SEND_LINE])


class BoldLook(unittest.TestCase):
    def test_headline_fits_and_keeps_every_word(self):
        for title in ("₹22,495 crore lost to cyber fraud", "UPI fee deferred", "$6.3 billion crypto withdrawals paused",
                      "Google Rolls Out Major Android Auto Cielo Redesign to Beta Users", ""):
            lines, size = make_story.fit_headline(title)
            self.assertEqual(" ".join(lines), title.upper())
            font = make_story.ImageFont.truetype(os.path.join(make_story.FONTS, "Anton-Regular.ttf"), size)
            self.assertLessEqual(max(font.getlength(x) for x in lines), make_story.BOLD_ROOM - 40, title)

    def test_empty_line_keeps_a_neighbours_shot(self):
        self.assertEqual(make_story.hold({0: 1, 2: 1, 4: 1, 6: 1}, 7), {1: 0, 3: 2, 5: 4})
        self.assertEqual(make_story.hold({1: 1}, 4), {0: 1})  # one picture is never stretched over the whole reel
        self.assertEqual(make_story.hold({}, 3), {})

    def test_leak_label_stays_on(self):
        scene = {"line": "Vivo V80 leaked online", "kicker": "HOOK", "fact": "Vivo V80 leaked", "dur": 3.0}
        with mock.patch.object(make_story, "TEMPLATE", "bold"), tempfile.TemporaryDirectory() as d:
            make_story.build_ass(make_story.chapters_of([scene]), os.path.join(d, "a.ass"), 3.0, "", "", 5.0, leak=True)
            text = open(os.path.join(d, "a.ass")).read()
        self.assertIn("LEAKED · NOT CONFIRMED", text)
        self.assertIn("VIVO V80", text)


class Spares(unittest.TestCase):
    def test_spare_belongs_to_its_batch(self):
        st = {"spares": {"batch": "2026-12-28-am", "stories": [story("x")]}}
        self.assertTrue(poll.has_spare(st, "2026-12-28-am"))
        self.assertFalse(poll.has_spare(st, "2026-12-28-pm"))
        self.assertFalse(poll.has_spare({}, None))

    def test_next_story_of_any_topic_fills_the_slot(self):
        st = {"spares": {"batch": "b", "stories": [story("UPI fee deferred"), story("Vivo V80 launched")]}, "drafts": {}}
        with mock.patch.multiple(draft, save_state=mock.DEFAULT, say=mock.DEFAULT, send_draft=mock.DEFAULT,
                                 make_post=mock.Mock(side_effect=RuntimeError("stop"))):
            self.assertRaises(RuntimeError, draft.promote_spare, st, "1", "b", 2)
        self.assertEqual([s["title"] for s in st["spares"]["stories"]], ["Vivo V80 launched"])


class Hooks(unittest.TestCase):
    def test_statement_beats_question(self):
        self.assertEqual(hookscore.pick(["Reno 17 tipped at ₹50,000+?", "Reno 17 may cost over ₹50,000"])[0],
                         "Reno 17 may cost over ₹50,000")
        self.assertEqual(hookscore.pick(["Oppo Reno 17 teased for India launch", "₹70,000 expected price for Oppo Reno 17"])[0],
                         "₹70,000 expected price for Oppo Reno 17")
        self.assertEqual(hookscore.pick(["Is UPI free?", ""])[0], "Is UPI free?")  # better than no hook


def says(*rounds):
    """A checker that answers each call with the next list of problems, then with none."""
    left = list(rounds)
    return lambda prompt: json.dumps({"problems": left.pop(0) if left else []})


def wrong(i, fixed="", why="the buyout came first"):
    return {"id": i, "why": why, "evidence": "earlier in 2026", "fixed": fixed}


class FactCheck(unittest.TestCase):
    """28 Dec 2026: "CK Hutchison buyout follows Vodafone UK data breach" went live; the buyout came first."""
    BAD, GOOD = "CK Hutchison buyout follows Vodafone UK data breach", "Vodafone UK hack hits under 25,000 customers"

    def test_wrong_headline_is_corrected_and_checked_again(self):
        post = {"reel_hook": self.BAD}
        self.assertEqual(factcheck.fix(post, "s", says([wrong(0, self.GOOD)])), [])
        self.assertEqual(post["reel_hook"], self.GOOD)

    def test_wrong_hook_option_is_never_picked(self):
        post = {"reel_hook": self.GOOD, "hook_options": [self.BAD, "Vodafone UK confirms cyber attack"]}
        self.assertEqual(factcheck.fix(post, "s", says([wrong(1)])), [])
        self.assertEqual(post["hook_options"], ["Vodafone UK confirms cyber attack"])

    def test_still_wrong_is_reported(self):
        post = {"reel_hook": self.BAD}
        self.assertTrue(factcheck.fix(post, "s", says(*[[wrong(0, self.BAD)]] * 9)))
        self.assertFalse(factcheck.usable(self.GOOD, "one two three four five six seven eight nine", "HOOK"))
        self.assertFalse(factcheck.usable("Hit #UPI", "Hit", "CAPTION"))

    def test_follow_line_needs_no_source(self):
        no_source = dict(wrong(0), evidence="not in the sources")
        for text, left in (("Follow Techiee India Daily for tomorrow's big tech story.", 0), ("The sale starts on 8 January.", 1)):
            self.assertEqual(len(factcheck.problems_in([("VOICE", text)], "s", says([no_source]))), left)
        sale = dict(wrong(0), evidence="on sale from 8 January")  # a date the articles contradict is still caught
        self.assertEqual(len(factcheck.problems_in([("VOICE", "Follow us, the sale is on 5 January.")], "s", says([sale]))), 1)

    def test_a_name_the_sources_use_is_not_wrong(self):
        """29 Dec 2026: "the sources do not mention 27" while the notes say "Razr Flex 27"."""
        src = "The Razr Flex 27 has a gold frame. Fewer than 25,000 customers were hit. Leaks suggest a 5-inch display."
        no27 = "The sources do not mention 27 in the phone's name."
        for text, fixed, why, left in (
                ("The Razr Flex twenty-seven has a frame.", "The Razr Flex has a frame.", no27, 0),
                ("The Razr Flex 28 has a frame.", "The Razr Flex has a frame.", no27, 1),
                ("Hits 25,000 customers", "Hits fewer than 25,000 customers", "The sources do not say 25,000.", 1),
                ("A 5-inch display (company figures)", "A 5-inch display", "The sources do not call it a company figure.", 1)):
            got = factcheck.problems_in([("VOICE", text)], src, says([wrong(0, fixed, why)]))
            self.assertEqual(len(got), left, text)

    def test_wrong_product_type_in_a_closing_line_is_caught(self):
        """29 Dec 2026: "flip phone" for the Razr Flex 27, a wide foldable, went live."""
        flip = dict(wrong(0), evidence="not in the sources", product_type=True)
        self.assertEqual(len(factcheck.problems_in([("VOICE", "Send this to a friend who loves flip phones.")], "s", says([flip]))), 1)

    def test_our_name_in_the_follow_line_is_never_wrong(self):
        name = wrong(0, why="The sources refer to the channel as @techindiadaily, not Techiee India Daily.")
        self.assertEqual(factcheck.problems_in([("VOICE", "Follow Techiee India Daily to track this.")], "s", says([name])), [])

    def test_numbers_in_words_are_also_given_in_digits(self):
        for words, digits in (("twenty-one thousand nine hundred ninety-nine", "21,999"), ("three point six three crore", "3.63 crore"),
                              ("Twenty-three thousand nine hundred and ninety-nine", "23,999"), ("sixty eight lakh", "68 lakh"),
                              ("one lakh thirty-four thousand nine hundred", "134,900"), ("two thousand twenty-six", "2,026"),
                              ("five thousand two hundred", "5,200"), ("twenty twenty-six", None), ("five six", None)):
            self.assertEqual(factcheck.spoken_number(words), digits, words)
        seen = []
        factcheck.problems_in([("VOICE", "It costs twenty-one thousand nine hundred ninety-nine rupees.")], "s",
                              lambda p: seen.append(p) or '{"problems": []}')
        self.assertIn("ninety-nine [= 21,999] rupees", seen[0])
        post = {"reel_hook": "It costs eight hundred rupees"}
        factcheck.fix(post, "s", says([wrong(0, "It costs nine hundred [= 900] rupees")]))
        self.assertEqual(post["reel_hook"], "It costs nine hundred rupees")

    def test_no_answer_is_never_a_pass(self):
        def down(_):
            raise RuntimeError("503")
        for ask in (down, lambda p: "not json", lambda p: "{}"):
            self.assertRaises(factcheck.Unavailable, factcheck.fix, {"reel_hook": "x"}, "s", ask)
        self.assertRaises(factcheck.Unavailable, factcheck.sources, "")

    def test_complaint_that_quotes_our_own_rule_is_dropped(self):
        def ask(why):
            return lambda prompt: json.dumps({"problems": [{"id": 0, "product_type": False, "why": why, "evidence": "x", "fixed": "y"}]})
        pieces = [("VOICE", "The new rules take effect soon.")]
        self.assertEqual(factcheck.problems_in(pieces, "src", ask("Promises of future coverage should not be reported.")), [])
        self.assertEqual(len(factcheck.problems_in(pieces, "src", ask("The sources do not report a date."))), 1)

    def hold(self, result, **info):
        """facts_hold on one approved reel. Returns (held, state, the draft.py calls)."""
        at = datetime.datetime.now(draft.IST).isoformat()
        item = {"draft": "a", "what": "reel", "at": at}
        state = {"drafts": {"a": {"status": "approved", "kind": "main", "batch": "b", **info}}, "queue": [item]}
        check = mock.Mock(side_effect=result if isinstance(result, Exception) else None, return_value=result)
        with mock.patch.multiple(poll, save_state=mock.DEFAULT, say=mock.DEFAULT, make_draft=mock.DEFAULT) as m, \
                mock.patch.object(factcheck, "check_files", check):
            held = poll.facts_hold(state, "1", item)
        self.times = check.call_args.kwargs["times"] if check.called else 0
        return held, state, [c.args[0] for c in m["make_draft"].call_args_list]

    def test_true_post_goes_out(self):
        held, state, _ = self.hold([], facts="ok")
        self.assertFalse(held)
        self.assertTrue(state["drafts"]["a"]["facts_checked"])
        self.assertEqual(self.times, 1)
        self.hold([])  # never checked when it was written: checked twice now
        self.assertEqual(self.times, 2)

    def test_wrong_post_is_corrected_a_few_times_then_dropped(self):
        held, state, calls = self.hold(["wrong"], facts="ok")
        self.assertTrue(held)
        self.assertEqual((state["queue"], calls), ([], [["--fix-facts", "a", "wrong"]]))
        self.assertEqual(state["drafts"]["a"]["facts_fixed"], 1)
        held, state, calls = self.hold(["wrong"], facts="ok", facts_fixed=True)  # written by the older version
        self.assertEqual((state["drafts"]["a"]["facts_fixed"], len(calls)), (2, 1))
        held, state, calls = self.hold(["wrong"], facts="ok", facts_fixed=poll.FACTS_TRIES)
        self.assertTrue(held)
        self.assertEqual((state["drafts"]["a"]["status"], state["queue"], calls), ("rejected", [], []))

    def test_post_waits_when_the_check_is_down(self):
        held, state, calls = self.hold(factcheck.Unavailable("busy"), facts="ok")
        self.assertTrue(held)
        self.assertEqual((state["drafts"]["a"]["status"], len(state["queue"]), calls), ("approved", 1, []))

    def test_nothing_is_published_while_held(self):
        with mock.patch.object(poll, "facts_hold", return_value=True), mock.patch.object(poll, "run") as run:
            poll.publish_item({"drafts": {}}, "1", {"draft": "a", "what": "reel"})
        run.assert_not_called()


class Topics(unittest.TestCase):
    def test_topic(self):
        for title, want in (("Lava Shark 3 5G Launched in India", "phones and gadgets"), ("OpenAI launches GPT-6", "AI"),
                            ("NPCI Indefinitely Defers UPI MDR Framework", "money and scams"), ("ISRO tests Gaganyaan capsule", "space"),
                            ("Tesla Delivers First Steering-Wheel-Less Cybercab", "cars and robots"),
                            ("Dutch Court Bans Meta Smart Glasses", "rules and business"), ("WhatsApp adds usernames", "apps"),
                            ("Nothing changes for users", None)):
            self.assertEqual(common.topic(title), want, title)

    def test_instagram_reels_stay_off_youtube(self):
        for info in ({"title": "Vivo V80 launched", "kind": "main"}, {"kind": "main", "series": "ai2027"}, {"kind": "recap"}, {}):
            self.assertFalse(common.for_youtube(info), info)
        with mock.patch.object(common, "REELS_TO_YOUTUBE", True):
            self.assertTrue(common.for_youtube({"title": "UPI fee deferred", "kind": "main"}))
            self.assertFalse(common.for_youtube({"title": "Weekly Recap", "kind": "recap"}))

    def test_catch_up_uploads_nothing(self):
        with mock.patch.object(sys, "argv", ["youtube.py", "--catch-up", "48"]), mock.patch.multiple(
                youtube, access_token=mock.DEFAULT, live_reels=mock.DEFAULT, upload=mock.DEFAULT) as m, \
                mock.patch.multiple(common, load_state=mock.Mock(return_value={"drafts": {}}), owner=mock.DEFAULT, say=mock.DEFAULT):
            m["live_reels"].return_value = ["drafts/x"]
            youtube.main()
            m["upload"].assert_not_called()


class YouTubeTitle(unittest.TestCase):
    def title(self, caption, yt="", leak=False):
        with tempfile.TemporaryDirectory() as d:
            open(os.path.join(d, "caption.txt"), "w").write(caption)
            json.dump({"slides": [{"leak": leak}]}, open(os.path.join(d, "spec.json"), "w"))
            if yt:
                open(os.path.join(d, "yt_title.txt"), "w").write(yt)
            return youtube.shorts_text(d)[0]

    def test_writer_title_is_used(self):
        self.assertEqual(self.title("x", "Android Auto Cielo update: what's new 🚗 #Shorts"), "Android Auto Cielo update: what's new")

    def test_leak_is_always_said(self):
        self.assertEqual(self.title("x", "iPhone 20 Pro design and display", True), "iPhone 20 Pro design and display (leak)")
        self.assertEqual(self.title("x", "iPhone 20 Pro leaked design", True), "iPhone 20 Pro leaked design")

    def test_old_drafts_use_the_caption_cut_between_words(self):
        self.assertEqual(self.title("🚨 LEAK: LEAK: Apple's quad-curved iPhone 20 Pro design panels leak online 📱\nmore"),
                         "Leak: Apple's quad-curved iPhone 20 Pro design panels leak online")
        long = "Tesla delivers its first steering-wheel-less Cybercab to a private buyer in Austin, Texas, today"
        t = self.title(long)
        self.assertLessEqual(len(t), 70)
        self.assertTrue(long.startswith(t + " "), t)


class FetchedVideo(unittest.TestCase):
    def test_a_video_instagram_fetched_itself_can_be_checked(self):
        def call(method, path, params=None, files=None):
            if "video_status" in params["fields"]:
                sys.exit('API error 400 on 1: {"error":{"error_subcode":2207065}}')
            return {"status_code": "FINISHED"}
        with mock.patch.object(publish, "call", call):
            self.assertTrue(publish.is_ready("1", 1))
            self.assertEqual(publish.container_status("1"), {"status_code": "FINISHED"})

    def test_other_errors_still_stop_the_check(self):
        with mock.patch.object(publish, "call", side_effect=SystemExit("API error 400: Invalid OAuth")):
            with self.assertRaises(SystemExit):
                publish.is_ready("1", 1)


class Cover(unittest.TestCase):
    def test_headline_is_the_written_one_and_the_hook_is_the_fallback(self):
        with tempfile.TemporaryDirectory() as d:
            open(os.path.join(d, "hook.txt"), "w").write("January seventh India launch teased.\n")
            self.assertEqual(cover.headline(d), "January seventh India launch teased.")
            json.dump({"slides": [{"big": "Motorola's new Razr Flex 27 teased"}]}, open(os.path.join(d, "spec.json"), "w"))
            self.assertEqual(cover.headline(d), "Motorola's new Razr Flex 27 teased")

    def test_every_headline_fits_and_names_stay_whole(self):
        for text in ("Motorola's new Razr Flex 27 teased", "₹3.63 crore stolen in massive bank breach", "UPI down",
                     "Hidden PC scanner found in Claude desktop app", "Interoperability recommendations for messaging apps 📱"):
            for room in (cover.HEAD_H, cover.HEAD_H - 70):
                lines, size = cover.fit(text, room)
                f = cover.font("Anton-Regular.ttf", size)
                self.assertLessEqual(max(f.getlength(x) for x in lines), cover.ROOM - 44)
                self.assertLessEqual(len(lines) * (cover.caps(f) + cover.gap(f)), room)
        self.assertIn("FLEX\u00a027", " ".join(cover.fit("Motorola's new Razr Flex 27 teased")[0]))

    def test_cover_is_made_and_its_words_are_fact_checked(self):
        with tempfile.TemporaryDirectory() as d:
            json.dump({"slides": [{"big": "UPI hits a record"}]}, open(os.path.join(d, "spec.json"), "w"))
            self.assertNotIn(("ON SCREEN", "UPI hits a record"), factcheck.file_pieces(d))
            out = cover.make(d, None, "Source: Mint", leak=True)
            self.assertEqual(cover.Image.open(out).size, (1080, 1920))
            self.assertIn(("ON SCREEN", "UPI hits a record"), factcheck.file_pieces(d))

    def test_clearest_still_wins_and_a_blur_gives_way_to_the_logo(self):
        with tempfile.TemporaryDirectory() as d:
            stills = [os.path.join(d, f"{i}.png") for i in range(2)]
            for path in stills:
                cover.Image.new("RGB", (1080, 1920), "grey").save(path)

            def rated(*subjects):
                return lambda prompt, images: json.dumps({"pictures": [
                    {"picture": i, "shows": "x", "subject": n, "lines": []} for i, n in enumerate(subjects)]})
            self.assertEqual(cover.best(stills, "s", rated(1, 3)), stills[1])
            self.assertEqual(cover.best(stills, "s", rated(2, 2)), stills[0])
            self.assertIsNone(cover.best(stills, "s", rated(1, 0)))
            self.assertIsNone(cover.best([], "s"))
            with mock.patch.object(cover.footage, "_gemini", side_effect=RuntimeError("quota")):
                self.assertIsNone(cover.best(stills, "s"))

    def test_a_refused_cover_never_stops_the_reel(self):
        sent = []

        def call(method, path, params=None, files=None):
            sent.append(params)
            if "cover_url" in params:
                sys.exit("API error 400: bad cover")
            return {"id": "1"}
        with mock.patch.object(publish, "call", call):
            self.assertEqual(publish.new_container({"id": "9"}, {"caption": "x"}, "https://x/c.jpg"), {"id": "1"})
        self.assertEqual([("cover_url" in p) for p in sent], [True, False])

    def test_a_failed_cover_upload_keeps_the_instagram_token(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(publish, "TOKEN", "ig"), \
                mock.patch.object(publish, "call", side_effect=SystemExit("API error 500")):
            open(os.path.join(d, "cover.jpg"), "w").write("x")
            self.assertEqual(publish.host_cover({"id": "1", "access_token": "page"}, d), "")
            self.assertEqual(publish.TOKEN, "ig")


class PostVideo(unittest.TestCase):
    def test_only_a_complete_draft_folder_can_be_posted(self):
        with tempfile.TemporaryDirectory() as root:
            d = os.path.join(root, "drafts", "x")
            os.makedirs(d)
            self.assertIn("reel.mp4", post_video.problem("x", root))
            for f in ("reel.mp4", "caption.txt"):
                open(os.path.join(d, f), "w").write("a")
            self.assertIsNone(post_video.problem("x", root))
            for bad in ("", "..", "../x", "x/y"):
                self.assertIsNotNone(post_video.problem(bad, root))

    def test_instagram_gets_the_public_copy_of_that_video(self):
        with mock.patch.dict(os.environ, {"GITHUB_REPOSITORY": "a/b", "GITHUB_SHA": "c1"}):
            url = post_video.public_copy("my-video")
        self.assertEqual(url, "https://raw.githubusercontent.com/a/b/c1/drafts/my-video/reel.mp4")

    def test_a_failed_post_does_not_count_as_the_last_post(self):
        for code, saves in ((1, 0), (3, 0), (0, 1)):
            r = mock.Mock(returncode=code, stdout="", stderr="")
            with mock.patch.dict(os.environ), mock.patch.object(sys, "argv", ["x", "v"]), mock.patch.object(post_video, "problem", return_value=None), \
                 mock.patch.object(post_video, "run", return_value=r), mock.patch.object(post_video, "load_state", return_value={}), \
                 mock.patch.object(post_video, "save_state") as save:
                try:
                    post_video.main()
                except SystemExit as e:
                    self.assertEqual(e.code, code)
                self.assertEqual(save.call_count, saves)


if __name__ == "__main__":
    unittest.main()
