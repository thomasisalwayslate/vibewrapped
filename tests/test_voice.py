"""The voice profile's measurements, on small synthetic texts."""

import os
import tempfile
import unittest
from pathlib import Path

from vibewrapped import voice


def chat(*texts: str) -> list[voice.Doc]:
    out = []
    for i, t in enumerate(texts):
        d = voice._doc(voice.prose(t), f"s{i % 4}", f"p{i % 2}", chat=True)
        d.feedback = bool(voice.feedback_keys(t))
        out.append(d)
    return out


EMAIL = """Hi {name},

Just a quick one about the {what}. I've organised the notes, so it should be pretty easy to pick up
from here (no rush on it).

Cheers,
Robin
"""


class Voice(unittest.TestCase):
    def test_prose_drops_code_links_and_paths(self):
        t = voice.prose("why does auth.ts crash?\n```\nconst x = 1;\n```\nsee https://example.com and "
                        "`npm test` in ~/code/app/src please")
        for gone in ("auth.ts", "const", "example.com", "npm test", "~/code"):
            self.assertNotIn(gone, t)
        self.assertIn("please", t)
        md = voice.prose("---\ntitle: x\n---\n# Hello\n\nA [link](https://x.y) and **bold**.\n| a | b |", markdown=True)
        self.assertEqual(md, "Hello\n\nA link and bold.")

    def test_words_around_removed_code_never_join_into_a_phrase(self):
        docs = chat(*[f"why does {f} crash on start, i wonder" for f in ("a.py", "b.ts", "c.go", "d.rs")] * 2)
        self.assertNotIn("does crash", " | ".join(voice._phrases(docs)))

    def test_chat_habits(self):
        docs = chat("i think it's fine — ship it", "dont change the header, i'm happy with it",
                    "hey can you check this again? thanks", "ok so i'd keep it as is!", "that's not it, i said NO",
                    "i'm not sure it's right, we're close though", "didn't work, can't see why :)",
                    "you're right, let's do that", "it's ok i guess", "it is fine, do not touch it",
                    "i know, i know, i'll look later", "i've seen it")
        t = voice._traits(docs, chat=True)
        self.assertEqual(t["em_dashes"], 1)
        self.assertEqual(t["lowercase_i_share"], 1.0)
        self.assertGreater(t["contractions_share"], 0.7)
        self.assertGreater(t["skipped_apostrophe_share"], 0)
        self.assertEqual(t["greetings"], {"hey": 1})
        self.assertEqual(t["signoffs"], {"thanks": 1})
        self.assertEqual(t["smileys"], 1)
        self.assertGreater(t["caps_emphasis_per_1k"], 0)
        self.assertEqual(t["full_stop_share"], 0)

    def test_writing_samples(self):
        samples = [(f"{i}.txt", EMAIL.format(name=n, what=w))
                   for i, (n, w) in enumerate([("Sam", "boiler"), ("Priya Shah", "invoice"), ("Jo", "draft")])]
        docs = voice._sample_docs(samples)
        t = {**voice._traits(docs, chat=False), **voice._basics(docs)}
        self.assertEqual(t["greetings"], {"Hi [name],": 3})  # the name itself is never kept
        self.assertEqual(t["signoffs"], {"Cheers,": 3})
        self.assertEqual(t["spelling"], {"british": 3, "american": 0})
        self.assertEqual(t["languages"][0]["language"], "English")
        self.assertEqual(t["mixed_language_share"], 0)
        self.assertEqual(t["lowercase_share"], 0)
        self.assertEqual(t["em_dashes"], 0)
        examples = voice._examples(docs)
        self.assertTrue(examples)
        for e in examples:  # whole sentences from the samples, with no names
            self.assertTrue(any(e in " ".join(text.split()) for _, text in samples), e)
            self.assertNotRegex(e, r"Sam|Priya|Jo\b|Robin")

    def test_feedback_keys(self):
        cases = {"too formal, write it like i talk": ["casual"], "no em dashes please": ["em-dash"],
                 "shorter, nobody reads that": ["shorter"], "it sounds like an AI wrote it": ["not-ai"],
                 "drop the emoji": ["no-emoji"], "no bullet points, it's an email": ["formatting"],
                 "use bullet points here": [], "add an emoji": [], "fix the failing build": [],
                 '<pasted_content id="1">too formal</pasted_content> fix the build': []}
        for text, keys in cases.items():
            self.assertEqual(voice.feedback_keys(text), keys, text)

    def test_ai_words_mentioned_in_feedback_do_not_count_as_used(self):
        docs = chat("stop saying delve, too formal", "never write 'leverage'", "we should leverage the cache")
        used = voice._traits(docs, chat=True)["ai_tells_used"]
        self.assertNotIn("delve", used)  # only asked an AI to drop it
        self.assertEqual(used, {"leverage": 1})  # the quoted mention doesn't count, the real use does

    def test_rules_need_evidence(self):
        docs = chat(*["ok fix it please"] * 300)
        t = {**voice._traits(docs, chat=True), "median_words": 4, "lowercase_share": 1.0,
             "languages": [{"language": "English", "share": 1.0}]}
        rules = {r["key"]: r for r in voice._rules(t, None, [{"key": "casual", "short": "s", "rule": "r", "count": 1}],
                                                   [], t["words"])}
        self.assertNotIn("casual", rules)  # one correction is not a pattern
        self.assertIn("em-dash", rules)  # 1,200 words without one is
        self.assertIn("capitals", rules)  # lowercase prompts are a chat register, not how to write to people
        few = {r["key"] for r in voice._rules({**t, "words": 100}, None, [], [], 100)}
        self.assertNotIn("em-dash", few)

    def test_read_samples_only_reads_text_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for rel in ("a.md", "notes/b.txt", "c.py", ".hidden/d.md", "node_modules/e.md"):
                (root / rel).parent.mkdir(parents=True, exist_ok=True)
                (root / rel).write_text(f"text of {rel}")
            before = {p: (p.stat().st_mtime_ns, p.read_text()) for p in root.rglob("*") if p.is_file()}
            got = voice.read_samples(root)
            self.assertEqual([name for name, _ in got], ["a.md", os.path.join("notes", "b.txt")])
            self.assertEqual(voice.read_samples(root / "c.py"), [("c.py", "text of c.py")])
            self.assertEqual(before, {p: (p.stat().st_mtime_ns, p.read_text()) for p in root.rglob("*") if p.is_file()})
            with self.assertRaises(FileNotFoundError):
                voice.read_samples(root / "missing")


if __name__ == "__main__":
    unittest.main()
