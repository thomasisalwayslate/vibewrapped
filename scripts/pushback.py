"""How well does the pushback detector do? Run it on labelled prompts.

    uv run scripts/pushback.py                 score the made-up examples in tests/pushback.tsv
    uv run scripts/pushback.py sample [N]      put N flagged and N unflagged prompts from your own history in a
                                               file on your computer, to label by hand (about 20 minutes for 100)
    uv run scripts/pushback.py score FILE      score a file you labelled

A labelled file has one prompt a line: 1 or 0, a tab, the text. 1 means the person objects to or corrects the
reply before it. The sample is written to vibewrapped's data folder, never to this repository: it holds your
own words.
"""

import random
import sqlite3
import sys
from pathlib import Path

from vibewrapped.config import data_dir, default_db, write_private
from vibewrapped.core import pushback_trigger

HERE = Path(__file__).resolve().parent.parent


def read(path: Path) -> dict[str, list[tuple[bool, str]]]:
    """Section name -> (label, text). A line starting with "# ---" opens a new section."""
    out: dict[str, list[tuple[bool, str]]] = {"tuned": []}
    name = "tuned"
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("# ---"):
            name = line[5:].split(":")[0].strip() or "next"
            out[name] = []
        elif line[:2] in ("1\t", "0\t"):
            out[name].append((line[0] == "1", line[2:]))
    return {k: v for k, v in out.items() if v}


def score(rows: list[tuple[bool, str]]) -> dict:
    hit = [(label, text, pushback_trigger(text)) for label, text in rows]
    tp = sum(1 for label, _, got in hit if label and got)
    fp = [(text, got) for label, text, got in hit if not label and got]
    fn = [text for label, text, got in hit if label and not got]
    return {"n": len(rows), "precision": tp / (tp + len(fp)) if tp + len(fp) else 0.0,
            "recall": tp / (tp + len(fn)) if tp + len(fn) else 0.0, "false": fp, "missed": fn}


def report(path: Path) -> None:
    for name, rows in read(path).items():
        s = score(rows)
        print(f"\n{name}: {s['n']} prompts · precision {s['precision']:.0%} · recall {s['recall']:.0%}")
        for text, got in s["false"]:
            print(f"  flagged, but is not pushback [{got}]: {text[:110]}")
        for text in s["missed"]:
            print(f"  missed: {text[:110]}")
    print("\nPrecision: of the prompts it flags, how many are pushback. Recall: of the pushback, how much it finds.")


def sample(n: int) -> Path:
    con = sqlite3.connect(f"file:{default_db()}?mode=ro", uri=True)  # your history is only ever read
    rows = con.execute("""SELECT m.text FROM messages m WHERE m.role = 'user' AND m.author = 'human'
        AND length(m.text) BETWEEN 2 AND 400
        AND EXISTS (SELECT 1 FROM messages a WHERE a.session_id = m.session_id AND a.seq < m.seq AND a.role = 'assistant')
        """).fetchall()
    con.close()
    texts = sorted({" ".join(t.split()) for (t,) in rows})
    rng = random.Random(0)
    rng.shuffle(texts)
    yes = [t for t in texts if pushback_trigger(t)][:n]
    no = [t for t in texts if not pushback_trigger(t)][:n]
    both = yes + no
    rng.shuffle(both)  # so you label without knowing what the detector said
    out = data_dir() / "pushback-labels.tsv"
    write_private(out, "# Replace each ? with 1 (I was objecting to or correcting the reply) or 0 (I was not).\n"
                  + "".join(f"?\t{t}\n" for t in both))
    return out


if __name__ == "__main__":
    args = sys.argv[1:]
    if args[:1] == ["sample"]:
        path = sample(int(args[1]) if len(args) > 1 else 50)
        print(f"Wrote {path}\nLabel it, then: uv run scripts/pushback.py score {path}")
    elif args[:1] == ["score"] and len(args) > 1:
        report(Path(args[1]).expanduser())
    else:
        report(HERE / "tests" / "pushback.tsv")
