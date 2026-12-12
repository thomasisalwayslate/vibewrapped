"""How well does the pushback detector do? Run it on labelled prompts.

    uv run scripts/pushback.py                 score the made-up examples in tests/pushback.tsv
    uv run scripts/pushback.py sample [N]      put N flagged and N unflagged prompts from your own history in a
                                               new file on your computer, to label by hand (about 20 minutes for 100)
    uv run scripts/pushback.py score FILE      score a file you labelled

A labelled file has one prompt a line: 1 or 0, a tab, the text. 1 means the person objects to or corrects the
reply before it. A sample is written to vibewrapped's data folder, never to this repository: it holds your own
words. Each sample is a new file: one that exists, with the labels you gave, is never written over, and a later
sample leaves out the prompts of the earlier ones.

A sample takes as many flagged prompts as unflagged ones, while in a real history flagged prompts are rare. So
its first line records how many of each the history holds, and the score weighs each half back to that size:
precision comes from the flagged half, and recall is estimated from how much pushback the unflagged half hides.
"""

import math
import os
import random
import re
import sqlite3
import sys
from pathlib import Path

from vibewrapped.config import data_dir, default_db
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


COUNTS = re.compile(r"# sample: flagged (\d+) of (\d+), unflagged (\d+) of (\d+)")
LABELS = "pushback-labels"


def prompts(db: Path) -> list[str]:
    """Every prompt the person typed in reply to an AI, once each. The history is only ever read."""
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    rows = con.execute("""SELECT m.text FROM messages m WHERE m.role = 'user' AND m.author = 'human'
        AND length(m.text) BETWEEN 2 AND 400
        AND EXISTS (SELECT 1 FROM messages a WHERE a.session_id = m.session_id AND a.seq < m.seq AND a.role = 'assistant')
        """).fetchall()
    con.close()
    return sorted({" ".join(t.split()) for (t,) in rows})


def sample(n: int, db: Path | None = None, folder: Path | None = None) -> Path:
    """Write n flagged and n unflagged prompts to a new file, mixed, each with a ? to replace. Never writes over
    a file that is there, and never repeats a prompt an earlier sample in the folder already has."""
    folder = folder or data_dir()
    earlier = sorted(folder.glob(f"{LABELS}*.tsv"))
    seen = {line.split("\t", 1)[1] for f in earlier for line in f.read_text(encoding="utf-8").splitlines()
            if "\t" in line and not line.startswith("#")}
    texts = prompts(db or default_db())
    yes_all = [t for t in texts if pushback_trigger(t)]
    no_all = [t for t in texts if not pushback_trigger(t)]
    rng = random.Random(len(earlier))
    yes = rng.sample([t for t in yes_all if t not in seen], min(n, sum(t not in seen for t in yes_all)))
    no = rng.sample([t for t in no_all if t not in seen], min(n, sum(t not in seen for t in no_all)))
    both = yes + no
    rng.shuffle(both)  # so you label without knowing what the detector said
    text = ("# Replace each ? with 1 (I was objecting to or correcting the reply) or 0 (I was not).\n"
            f"# sample: flagged {len(yes)} of {len(yes_all)}, unflagged {len(no)} of {len(no_all)}\n"
            + "".join(f"?\t{t}\n" for t in both))
    folder.mkdir(parents=True, exist_ok=True)
    k = 1
    while True:
        out = folder / (f"{LABELS}.tsv" if k == 1 else f"{LABELS}-{k}.tsv")
        try:
            fd = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)  # fails if the file is there
        except FileExistsError:
            k += 1
            continue
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        return out


def _range(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """A 95% range for a share measured as k of n (Wilson): honest when k is 0 or n is small."""
    if not n:
        return 0.0, 1.0
    p, d = k / n, 1 + z * z / n
    mid, half = (p + z * z / (2 * n)) / d, z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return max(0.0, mid - half), min(1.0, mid + half)


def weighted(rows: list[tuple[bool, str]], flagged_total: int, unflagged_total: int) -> dict:
    """Precision and recall for a whole history, from a sample that took the same number of flagged and
    unflagged prompts. Each half stands for its own share of the history: with F flagged prompts of which a
    share p is pushback, and U unflagged ones of which a share q is, recall is F·p / (F·p + U·q). The range
    comes from the range of q, which a small sample pins down badly: that is the number to read."""
    got = [(label, bool(pushback_trigger(text))) for label, text in rows]
    f_n, u_n = sum(g for _, g in got), sum(not g for _, g in got)
    tp, missed = sum(a and g for a, g in got), sum(a and not g for a, g in got)
    p, q = (tp / f_n if f_n else 0.0), (missed / u_n if u_n else 0.0)
    found = flagged_total * p

    def recall(share: float) -> float:
        return found / (found + unflagged_total * share) if found + unflagged_total * share else 0.0

    q_low, q_high = _range(missed, u_n)
    return {"flagged": f_n, "unflagged": u_n, "precision": p, "precision_range": _range(tp, f_n), "missed": missed,
            "recall": recall(q), "recall_range": (recall(q_high), recall(q_low)),
            "pushback_share": (found + unflagged_total * q) / max(1, flagged_total + unflagged_total)}


def report_sample(path: Path) -> bool:
    """Score a labelled sample of your own history. False when the file is not one (no line of counts)."""
    text = path.read_text(encoding="utf-8")
    m = COUNTS.search(text)
    if not m:
        return False
    f_took, f_all, u_took, u_all = map(int, m.groups())
    rows = [(line[0] == "1", line[2:]) for line in text.splitlines() if line[:2] in ("1\t", "0\t")]
    left = sum(1 for line in text.splitlines() if line.startswith("?\t"))
    if not rows:
        print(f"Nothing labelled yet in {path}: replace each ? with 1 or 0.")
        return True
    w = weighted(rows, f_all, u_all)
    lo, hi = w["precision_range"]
    print(f"\n{len(rows)} labelled prompts" + (f" ({left} still ?)" if left else "")
          + f", standing for {f_all:,} flagged and {u_all:,} unflagged prompts in your history")
    print(f"  precision {w['precision']:.0%} (between {lo:.0%} and {hi:.0%}): of what it flags, how much is pushback")
    lo, hi = w["recall_range"]
    print(f"  recall    {w['recall']:.0%} (between {lo:.0%} and {hi:.0%}): of your pushback, how much it finds")
    print(f"  {w['missed']} of the {w['unflagged']} unflagged prompts you labelled were pushback. Unflagged prompts "
          f"are {u_all / max(1, f_all + u_all):.0%} of your history,\n  so each one found there moves recall a lot. "
          "A wide range means: label more.")
    if not left and (w["flagged"], w["unflagged"]) != (f_took, u_took):
        print(f"  The detector has changed since this sample was drawn (it flagged {f_took} of these prompts then, "
              f"{w['flagged']} now),\n  so the halves no longer match the counts above. Draw a new sample for a "
              "number to trust.")
    s = score(rows)
    for t, why in s["false"]:
        print(f"  flagged, but is not pushback [{why}]: {t[:110]}")
    for t in s["missed"]:
        print(f"  missed: {t[:110]}")
    return True


if __name__ == "__main__":
    args = sys.argv[1:]
    if args[:1] == ["sample"]:
        path = sample(int(args[1]) if len(args) > 1 else 50)
        print(f"Wrote {path}\nLabel it, then: uv run scripts/pushback.py score {path}")
    elif args[:1] == ["score"] and len(args) > 1:
        path = Path(args[1]).expanduser()
        if not report_sample(path):
            report(path)
    else:
        report(HERE / "tests" / "pushback.tsv")
