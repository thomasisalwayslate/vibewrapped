"""How you write, measured, for anything an AI writes in your name.

It measures the words you typed to AI tools (your chat register), counts what you asked AIs to change
in their writing and says where you said it, and, if you point it at a folder, measures plain-text or
Markdown files you wrote yourself (how you write to people). It measures and counts; it writes no
rules. What the numbers mean for an email or a post is for you, or the agent you ask, to work out.
No model is called and nothing leaves your machine. voice.md never quotes your prompts; short example
sentences come only from your own samples, and only when you ask for them.
"""

from __future__ import annotations

import re
import statistics
from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from . import insights, profile
from .commits import MOODS
from .core import NOT_TYPED_PREFIXES, request_part

OWN_WORDS_TEMPLATE = """- Who I usually write to, and how formal I am with them:
- Words and phrases that sound like me:
- Never write:
- How I open and sign off an email:"""

MIN_SAMPLE_WORDS = 150  # below this, samples are too thin to describe how you write
MIN_WORDS_FOR_NEVER = 800  # "I never use X" needs at least this much text
SAMPLE_SUFFIXES = {".txt", ".md", ".markdown", ".text"}
SKIP_DIRS = {"node_modules", "venv", "__pycache__", "site-packages", "dist", "build"}
MAX_SAMPLE_FILES = 2000
MAX_SAMPLE_BYTES = 1_000_000

# ---------------------------------------------------------------- cleaning text down to prose

FENCE_RX = re.compile(r"```.*?(?:```|\Z)|~~~.*?(?:~~~|\Z)", re.S)
INLINE_CODE_RX = re.compile(r"`[^`\n]+`")
URL_RX = re.compile(r"\b(?:https?://|www\.)\S+|\b[\w.+-]+@[\w-]+\.[\w.]+")
PATH_RX = re.compile(r"(?<![\w/])(?:~|\.{1,2})?/[\w.@~-]+(?:/[\w.@~-]*)*|"
                     r"\b[\w-]+\.(?:py|ts|tsx|js|jsx|json|md|swift|go|rs|cs|css|html|ya?ml|toml|sh|txt|sql|db|env)\b")
FRONT_MATTER_RX = re.compile(r"\A---\n.*?\n---\n", re.S)
HTML_RX = re.compile(r"<!--.*?-->|</?[A-Za-z][^>\n]*>", re.S)
MD_LINK_RX = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
LIST_RX = re.compile(r"^\s*(?:[-*•]|\d+[.)])\s+(?=\S)")
WORD_RX = re.compile(r"[^\W\d_]+(?:['’][^\W\d_]+)*")
SENTENCE_END_RX = re.compile(r"(?<=[.!?…])\s+(?=\S)")
GAP = "\u2063"  # stands in for removed code or links, so words on either side never join into a phrase


def prose(text: str, markdown: bool = False) -> str:
    """Only the words someone wrote: no code, links, paths, log lines or Markdown markup."""
    t = FENCE_RX.sub("\n", text)
    if markdown:
        t = MD_LINK_RX.sub(r"\1", FRONT_MATTER_RX.sub("", t))
    gap = f" {GAP} "
    t = PATH_RX.sub(gap, URL_RX.sub(gap, INLINE_CODE_RX.sub(gap, HTML_RX.sub(gap, t))))
    lines = []
    for line in t.splitlines():
        if markdown:
            if line.lstrip().startswith("|"):
                continue  # a table
            line = re.sub(r"\*\*|__", "", re.sub(r"^\s{0,3}#{1,6}\s+", "", line))
        if line.startswith(("    ", "\t")) or _codeish(line):
            continue
        lines.append(" ".join(line.split()) if not LIST_RX.match(line) else line.strip())
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def _codeish(line: str) -> bool:
    s = line.strip()
    return len(s) >= 16 and sum(c.isalpha() or c.isspace() or c == GAP for c in s) / len(s) < 0.75


def _words(text: str) -> list[str]:
    """Words, leaving out identifiers like camelCase."""
    return [w for w in WORD_RX.findall(text) if w.isupper() or not re.search(r".[A-Z]", w)]


@dataclass
class Doc:
    text: str  # prose only
    group: str  # the session or file it came from
    project: str | None = None
    lines: list[str] = field(default_factory=list)
    units: list[str] = field(default_factory=list)  # lines (chat) or paragraphs (documents)
    sentences: list[str] = field(default_factory=list)
    words: list[str] = field(default_factory=list)
    feedback: bool = False  # asks an AI to change its writing


def _doc(text: str, group: str, project: str | None, chat: bool) -> Doc:
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if chat:
        units = lines
    else:  # documents are often hard-wrapped: join each paragraph, keep list items apart
        units = []
        for para in re.split(r"\n\s*\n", text):
            cur: list[str] = []
            for ln in para.splitlines():
                if LIST_RX.match(ln):
                    units += [" ".join(cur)] if cur else []
                    units.append(ln)
                    cur = []
                elif ln.strip():
                    cur.append(ln.strip())
            units += [" ".join(cur)] if cur else []
    sentences = [s.strip() for u in units for s in SENTENCE_END_RX.split(LIST_RX.sub("", u)) if WORD_RX.search(s)]
    return Doc(text, group, project, lines, units, sentences, _words(text))


# ---------------------------------------------------------------- what counts

GREETING_RX = re.compile(r"^(?:good (?:morning|afternoon|evening)|hi|hey|hello|hiya|yo|morning|dear|hoi|hallo|beste|"
                         r"bonjour|salut|coucou|hola|ciao|buongiorno|guten (?:morgen|tag)|moin|liebe|lieber|olá|oi)\b",
                         re.I)
THANKS_END_RX = re.compile(r"\b(thanks|thank you|thx|ty|cheers|merci|dank je|dankjewel|bedankt|danke|gracias|grazie|"
                           r"obrigad[oa]|much appreciated|appreciate it)\b[\s!.:)]*$", re.I)
SIGNOFF_RX = re.compile(r"^(?:many thanks|thanks|thank you|cheers|best wishes|best regards|kind regards|warm regards|"
                        r"regards|all the best|best|warmly|talk soon|speak soon|see you|take care|love|groetjes|"
                        r"met vriendelijke groet(?:en)?|hartelijke groet(?:en)?|groeten|liefs|bises|bisous|cordialement|"
                        r"amitiés|à bientôt|merci|liebe grüße|viele grüße|saludos|un abrazo|un saludo|abrazos|ciao|"
                        r"grazie|a presto|obrigad[oa]|abraços|xx?)\b", re.I)
PLEASE_RX = re.compile(r"\b(please|pls|plz|svp|s'il (?:te|vous) pla[iî]t|alsjeblieft|alstublieft|bitte|por favor|"
                       r"per favore)\b", re.I)
EMOJI_RX = re.compile("[\U0001F300-\U0001FAFF\U0001F000-\U0001F02F\U0001F0A0-\U0001F1FF☀-⛿✀-➿]")
SMILEY_RX = re.compile(r"(?<![\w:;])[:;]-?[)(DPp](?!\w)|(?<!\w)\^\^(?!\w)")
ELLIPSIS_RX = re.compile(r"\.{3,}|…")
EXCLAIM_RX = re.compile(r"!(?!=)")
OTHER_DASH_RX = re.compile(r" (?:–|--) ")
LOWER_I_RX = re.compile(r"(?<![\w'’])i(?=['’](?:m|ve|ll|d)\b|[^\w'’.]|$)")
UPPER_I_RX = re.compile(r"(?<![\w'’])I(?=['’](?:m|ve|ll|d)\b|[^\w'’.]|$)")
CONTRACTED_RX = re.compile(r"\b(?:(?:don|doesn|didn|isn|aren|wasn|weren|can|couldn|won|wouldn|shouldn|haven|hasn|"
                           r"hadn)['’]t|(?:i|you|we|they|he|she|it|that|there|what|who|here)['’](?:m|re|ve|ll|d|s)|"
                           r"let['’]s)\b", re.I)
NO_APOSTROPHE_RX = re.compile(r"\b(?:dont|doesnt|didnt|isnt|arent|wasnt|werent|cant|couldnt|wont|wouldnt|shouldnt|"
                              r"havent|hasnt|im|ive|youre|theyre|thats|whats)\b", re.I)
EXPANDED_RX = re.compile(r"\b(?:do not|does not|did not|is not|are not|was not|were not|cannot|can not|could not|"
                         r"will not|would not|should not|have not|has not|i am|you are|we are|they are|let us)\b", re.I)
CAPS_EMPHASIS = {"NOT", "DONT", "DON'T", "NEVER", "ALWAYS", "ONLY", "NO", "STOP", "PLEASE", "MUST", "ALL", "NOW",
                 "REALLY", "VERY", "EVERY", "NOTHING", "EVER", "WHY", "YES", "OMG", "WTF", "AGAIN", "STILL"}
BRITISH_RX = re.compile(r"\b(?:organis\w*|realis(?:e|ed|es|ing)|recognis\w*|prioritis\w*|summaris\w*|customis\w*|"
                        r"optimis(?:e|ed|es|ing|ation)|finalis\w*|minimis\w*|maximis\w*|apologis\w*|behaviour\w*|"
                        r"favourit\w*|honour\w*|neighbour\w*|flavour\w*|humour|labour|analys(?:e|ed|ing)|travell\w*|"
                        r"cancell(?:ed|ing)|labell(?:ed|ing))\b", re.I)
AMERICAN_RX = re.compile(r"\b(?:organiz\w*|realiz(?:e|ed|es|ing)|recogniz\w*|prioritiz\w*|summariz\w*|customiz\w*|"
                         r"optimiz(?:e|ed|es|ing|ation)|finaliz\w*|minimiz\w*|maximiz\w*|apologiz\w*|behavior\w*|"
                         r"favorit\w*|honor\w*|neighbor\w*|flavor\w*|humor|labor|analyz(?:e|ed|ing)|travel(?:ed|ing)|"
                         r"cancel(?:ed|ing)|label(?:ed|ing))\b", re.I)
QUOTED_RX = re.compile(r"[\"“][^\"“”\n]{1,80}[\"”]|(?<!\w)'[^'\n]{1,40}'(?!\w)")

# Habit words: fillers, hedges, intensifiers and chat shorthand that make writing sound like someone.
MARKERS = ["just", "actually", "basically", "really", "literally", "honestly", "pretty", "quite", "super", "totally",
           "maybe", "probably", "perhaps", "kinda", "sort of", "kind of", "i think", "i guess", "i mean", "anyway",
           "btw", "fyi", "imo", "tbh", "idk", "lol", "haha", "ok", "okay", "cool", "nice", "awesome", "perfect", "sorry",
           "definitely", "obviously", "simply", "a bit", "quick", "stuff", "yeah", "yep", "nope", "alright", "ngl",
           "asap", "gewoon", "eigenlijk", "misschien", "echt", "trouwens", "du coup", "en fait", "vraiment", "bref",
           "voilà", "eigentlich", "halt", "irgendwie", "übrigens", "o sea", "bueno", "pues", "vale"]
MARKER_RX = {m: re.compile(rf"\b{re.escape(m)}\b") for m in MARKERS}

# Words and phrases AI writing leans on. Listed in voice.md only when you never use them yourself.
AI_TELLS = {
    "delve": r"delv(?:e|es|ed|ing)", "leverage": r"leverag\w*", "utilize": r"utili[sz]\w*", "robust": r"robust\w*",
    "seamless": r"seamless\w*", "streamline": r"streamlin\w*", "elevate": r"elevat(?:e|es|ed|ing)",
    "empower": r"empower\w*", "foster": r"foster(?:s|ed|ing)?", "pivotal": r"pivotal", "crucial": r"crucial\w*",
    "comprehensive": r"comprehensive\w*", "furthermore": r"furthermore", "moreover": r"moreover",
    "additionally": r"additionally", "tapestry": r"tapestr\w*", "realm": r"realms?", "embark": r"embark\w*",
    "harness": r"harness\w*", "synergy": r"synerg\w*", "holistic": r"holistic\w*", "showcase": r"showcas\w*",
    "meticulous": r"meticulous\w*", "intricate": r"intricat\w*", "testament": r"testament", "vibrant": r"vibrant",
    "nuanced": r"nuanced", "paramount": r"paramount", "endeavour": r"endeavou?r\w*", "plethora": r"plethora",
    "myriad": r"myriad", "invaluable": r"invaluabl\w*", "transformative": r"transformative",
    "cutting-edge": r"cutting[- ]edge", "game-changer": r"game[- ]?chang\w*", "groundbreaking": r"ground[- ]?breaking",
    "unleash": r"unleash\w*", "bustling": r"bustling",
    "I hope this finds you well": r"hope this (?:email |message |note )?finds you well",
    "don't hesitate to": r"(?:don'?t|do not) hesitate to", "I'd be happy to": r"i'?d be (?:happy|glad) to",
    "great question": r"great question", "dive into": r"dive (?:in|into|deep)", "it's worth noting": r"worth noting",
    "in today's fast-paced world": r"in today'?s (?:fast[- ]paced|digital)", "in conclusion": r"in conclusion",
    "needless to say": r"needless to say", "rest assured": r"rest assured", "I wanted to reach out": r"wanted to reach out",
}
AI_TELL_RX = {k: re.compile(rf"\b{v}\b") for k, v in AI_TELLS.items()}

# Words that make a repeated phrase about a topic rather than a voice.
TECH = set("""api app apps bug bugs build builds branch cache cli code commit commits component components config css
database db deploy deployment dependency dependencies docker endpoint error errors file files folder function
functions git github html json key keys lint log logs merge model models page pages pr prod production push readme
repo repos route routes schema screen screens script scripts server session sessions sql test tests type types ui url
ux variable version view views button buttons header footer modal query migration package npm python swift ts
typescript react next vercel supabase claude codex agent agents prompt prompts token tokens issue issues feature
features line lines column table tables data field fields image images icon icons style styles layout font fonts
site website link links user users account login auth password loading state preview tab tabs menu mobile desktop
browser terminal command commands run diff skill skills plugin""".split())
FUNCTION_WORDS = set("""i me my mine you your yours we us our it its is are was were be been being am do does did
doing have has had can could will would should shall may might must the a an and or but if then so to of in on at for
with from by as that this these those there here what which who whom how why when where not no yes all any some each
every just also too very than into about up down out over again once he she they them his her their him one""".split())
DANGLING = set("""the a an to of in on at for with and or but my your our their his her its this these those is are
was be if so as from by into about than then between through over under after before without within via per like
de la le les het een van en et der die das und""".split())
for _s in profile.STOP_SETS.values():
    FUNCTION_WORDS |= _s

# What you ask an AI to change about its writing: a name for each kind, and the words that give it away.
FEEDBACK = [
    ("shorter", "Make it shorter",
     r"\b(too (long|wordy|verbose)|shorter|shorten|more concise|less wordy|tl;?dr|cut it down|wall of text)\b"),
    ("casual", "Less formal",
     r"\b(too formal|less formal|more casual|more relaxed|too stiff|too polite|like i talk|like a (human|person)|"
     r"more human|more natural|less corporate|too corporate)\b"),
    ("not-ai", "Sounds like AI",
     r"\b(sounds? (like )?(an? )?(ai|chatgpt|gpt|robot|bot|llm)|(like|as if) an? (ai|bot|robot) wrote|ai[- ]?(sounding|"
     r"slop|speak)|robotic|buzzwords?|marketing (speak|talk|fluff)|salesy|fluff|filler|cringe|cheesy)\b"),
    ("em-dash", "About dashes",
     r"\b(em[- ]?dash(es)?|en[- ]?dash(es)?|no dashes)\b"),
    ("no-emoji", "Fewer or no emoji",
     r"\b((no|without|drop|remove|fewer|less|too many|lose) (the )?(emojis?|emoticons?)|emojis? everywhere)\b"),
    ("exclamation", "Less enthusiasm",
     r"\b((no|without|drop|remove|fewer|less|too many) (the )?exclamation|too (enthusiastic|excited|eager|cheerful|"
     r"upbeat|peppy)|over the top)\b"),
    ("plain", "Plainer words",
     r"\b(jargon|plain (english|words|language)|simpler words|too technical|big words|fancy words)\b"),
    ("formatting", "Less formatting",
     r"\b((no|without|drop|fewer|too many) (bullet points?|bullets|headers?|headings?|bold|markdown|lists?|formatting)|"
     r"less formatting|not (a list|bullet points|bullets)|(as|in) (a )?(paragraphs?|prose))\b"),
    ("direct", "Get to the point",
     r"\b(get to the point|more direct|straight to the point|stop (hedging|apologi[sz]ing)|no (preamble|intro)|"
     r"too apologetic|too many caveats)\b"),
    ("longer", "More detail",
     r"\b(too short|more detail(ed)?|make it longer|a bit longer|expand on|flesh (it|this) out)\b"),
    ("tone", "Tone or wording",
     r"\b(tone|wording|phrasing|doesn'?t sound like me|not how i (talk|write|speak))\b"),
    ("language", "Another language",
     r"\b(in|into) (english|french|dutch|german|spanish|italian|portuguese)\b|\bwrong language\b"),
]
FEEDBACK_RX = [(k, re.compile(rx)) for k, _label, rx in FEEDBACK]
FEEDBACK_LABEL = {k: label for k, label, _rx in FEEDBACK}
MAX_QUOTES = 3  # per kind of correction: the most recent ones, each with where it was said


def feedback_keys(text: str) -> list[str]:
    """Which kinds of writing feedback a message gives (it may give none)."""
    if text.lstrip().startswith(NOT_TYPED_PREFIXES):
        return []
    t = request_part(text).lower().replace("’", "'")
    if len(t) > 600:  # in a long brief, feedback on the last draft comes first
        t = t[:300]
    return [k for k, rx in FEEDBACK_RX if rx.search(t)]


# ---------------------------------------------------------------- reading

def _prompt_docs(sc: insights.Scope) -> list[Doc]:
    out = []
    for r in insights._human_messages(sc):
        raw = r["text"] or ""
        t = request_part(raw)
        if not t or t.startswith("/") or raw.lstrip().startswith(NOT_TYPED_PREFIXES):
            continue
        p = prose(t)
        if WORD_RX.search(p):
            d = _doc(p, r["session_id"], r["project"], chat=True)
            d.feedback = bool(feedback_keys(t))
            out.append(d)
    return out


def read_samples(folder: Path) -> list[tuple[str, str]]:
    """Plain-text and Markdown files in a folder (or one file), as (name, text). Only ever read."""
    root = folder.expanduser()
    if root.is_file():
        paths = [root]
    elif root.is_dir():
        paths = sorted(p for p in root.rglob("*") if p.suffix.lower() in SAMPLE_SUFFIXES and p.is_file() and not any(
            part.startswith(".") or part in SKIP_DIRS for part in p.relative_to(root).parts))
    else:
        raise FileNotFoundError(f"No folder or file at {folder}")
    out = []
    for p in paths[:MAX_SAMPLE_FILES]:
        try:
            if p.stat().st_size > MAX_SAMPLE_BYTES:
                continue
            with open(p, encoding="utf-8", errors="replace") as fh:
                out.append((p.name if p == root else str(p.relative_to(root)), fh.read()))
        except OSError:
            continue
    return out


def _sample_docs(samples: list[tuple[str, str]]) -> list[Doc]:
    docs = [_doc(prose(text, markdown=True), name, None, chat=False) for name, text in samples]
    return [d for d in docs if d.words]


def corrections_and_replies(sc: insights.Scope) -> list[dict]:
    """Your corrections (pushback, interrupts, rejected tool calls) and replies to AI text, once each, oldest
    first, each with where it was said."""
    seen: set = set()
    out = []
    rows = [(r["message_id"] or r["text"], r) for r in insights.corrections(sc) if r["text"]] + \
           [(r["id"], r) for r in insights.replies_to_ai(sc)]
    for key, r in rows:
        if key not in seen and r["text"]:
            seen.add(key)
            out.append({k: r[k] for k in ("text", "session_id", "seq", "timestamp", "source", "project")})
    return sorted(out, key=lambda r: r["timestamp"] or "")


# ---------------------------------------------------------------- measuring

def _shape(line: str, rx: re.Pattern) -> str | None:
    """A greeting or sign-off as written, with any name after it replaced by [name]."""
    s = line.strip()
    m = rx.match(s)
    if not m or len(s.split()) > 6:
        return None
    rest = s[m.end():]
    if rx is SIGNOFF_RX:
        return m.group(0) + (rest[:1] if rest[:1] in ",!." else "")
    rest = re.sub(r"[^\W\d_][\w'’.-]*(?:\s+[^\W\d_][\w'’.-]*)*", "[name]", rest, count=1)
    return (m.group(0) + rest).strip()


def _lang_sure(text: str) -> str | None:
    """A language only when the text clearly reads as one: short bits share too many little words."""
    words = re.findall(r"[a-zà-ÿ']+", text.lower())
    if len(words) < 6:
        return None
    scores = sorted(((sum(w in st for w in words), k) for k, st in profile.STOP_SETS.items()), reverse=True)
    (best, lang), (second, _) = scores[0], scores[1]
    return lang if best >= 3 and best - second >= 2 else None


def _phrases(docs: list[Doc], limit: int = 8) -> list[str]:
    """2–3 word phrases you repeat across sessions or files (and projects), not about one topic."""
    cap, seen_w = Counter(), Counter()
    for d in docs:
        for s in d.sentences:
            ws = _words(s)
            seen_w.update(w.lower() for w in ws)
            cap.update(w.lower() for w in ws[1:] if w[:1].isupper() and w != "I" and not w.isupper())
    proper = {w for w, n in cap.items() if n >= seen_w[w] / 2}
    names = {p for d in docs if d.project for p in re.split(r"[-_. ]+", d.project.lower())}
    groups: dict[tuple, set] = {}
    projects: dict[tuple, set] = {}
    count: Counter = Counter()
    into_tech: Counter = Counter()  # "fix the failing" is always followed by "test": a topic, not a voice
    for d in docs:
        for chunk in (c for s in d.sentences for c in re.split(rf"[{GAP},;:()\"“”]", s)):
            ws = [w.lower().replace("’", "'") for w in _words(chunk)]
            for n in (2, 3):
                for i in range(len(ws) - n + 1):
                    g = tuple(ws[i:i + n])
                    if (all(w in FUNCTION_WORDS for w in g) or g[-1] in DANGLING or g[0] in DANGLING - {"the", "a", "my"}
                            or any(w in TECH or w in proper or w in names or (len(w) < 2 and w not in ("i", "a"))
                                   for w in g)):
                        continue
                    count[g] += 1
                    into_tech[g] += i + n < len(ws) and ws[i + n] in TECH
                    groups.setdefault(g, set()).add(d.group)
                    projects.setdefault(g, set()).add(d.project)
    has_projects = any(d.project for d in docs)
    need = max(3, len(docs) // 300)
    keep = [g for g, n in count.items() if n >= need and len(groups[g]) >= 3 and into_tech[g] < n / 2
            and (not has_projects or len(projects[g] - {None}) >= 2)]
    keep.sort(key=lambda g: (-len(groups[g]), -len(g), g))
    out: list[tuple] = []
    for g in keep:
        joined = " ".join(g)
        if any(joined in " ".join(o) or " ".join(o) in joined for o in out):
            continue
        out.append(g)
        if len(out) == limit:
            break
    return [" ".join(g) for g in out]


def _traits(docs: list[Doc], chat: bool) -> dict:
    """How this set of messages or documents is written. Rates are per 1,000 words."""
    words = [w for d in docs for w in d.words]
    nw = len(words) or 1
    k = 1000 / nw
    text = "\n".join(d.text for d in docs)
    low = text.lower().replace("’", "'")
    sents = [s for d in docs for s in d.sentences]
    n = len(docs) or 1

    def share(pred) -> float:
        return sum(1 for d in docs if pred(d)) / n

    first = [m.group() for s in sents if (m := re.search(r"[^\W\d_]", s))]
    li, ui = len(LOWER_I_RX.findall(text)), len(UPPER_I_RX.findall(text))
    contracted, skipped, expanded = (len(rx.findall(text)) for rx in (CONTRACTED_RX, NO_APOSTROPHE_RX, EXPANDED_RX))
    # Where a message or paragraph ends: chat messages, or document paragraphs that are real text
    ends = [d.text.rstrip(" " + GAP) for d in docs] if chat else [u for d in docs for u in d.units
                                                          if len(u.split()) >= 8 and not LIST_RX.match(u)]
    per_doc_langs = [{lg for u in d.units if (lg := _lang_sure(u))} for d in docs]
    two_parts = [ls for d, ls in zip(docs, per_doc_langs, strict=True) if len(d.units) >= 2 and ls]

    greet, sign = Counter(), Counter()
    for d in docs:
        if chat:
            if m := GREETING_RX.match(d.text):
                greet[m.group(0).lower()] += 1
            if m := THANKS_END_RX.search(d.text):
                sign[m.group(1).lower()] += 1
        elif d.lines:
            if g := _shape(d.lines[0], GREETING_RX):
                greet[g] += 1
            for ln in reversed(d.lines[-3:]):
                if s := _shape(ln, SIGNOFF_RX):
                    sign[s] += 1
                    break
    # A word on the AI list only counts as used when it isn't quoted or part of asking an AI to drop it
    usable_low = QUOTED_RX.sub(" ", "\n".join(d.text for d in docs if not d.feedback).lower().replace("’", "'"))
    lows = [d.text.lower() for d in docs]
    markers = []
    for m, rx in MARKER_RX.items():
        rate = len(rx.findall(low)) * k
        if rate >= 1.5 and len({d.group for d, lt in zip(docs, lows, strict=True) if rx.search(lt)}) >= 3:
            markers.append({"word": m, "per_1k": round(rate, 1)})
    markers.sort(key=lambda x: -x["per_1k"])

    return {
        "docs": len(docs),
        "words": len(words),
        "median_sentence_words": statistics.median(len(_words(s)) for s in sents) if sents else 0,
        "sentence_caps_share": sum(c.isupper() for c in first) / len(first) if first else 0,
        "lowercase_i_share": li / (li + ui) if li + ui >= 10 else None,
        "contractions_share": (contracted + skipped) / (contracted + skipped + expanded)
        if contracted + skipped + expanded >= 10 else None,
        "skipped_apostrophe_share": skipped / (contracted + skipped) if contracted + skipped >= 10 else None,
        "full_stop_share": sum(e.endswith(".") and not e.endswith("...") for e in ends) / len(ends) if ends else 0,
        "em_dashes": text.count("—"),
        "em_dash_per_1k": text.count("—") * k,
        "other_dash_per_1k": len(OTHER_DASH_RX.findall(text)) * k,
        "exclamation_per_1k": len(EXCLAIM_RX.findall(text)) * k,
        "exclamation_share": share(lambda d: EXCLAIM_RX.search(d.text)),
        "ellipsis_per_1k": len(ELLIPSIS_RX.findall(text)) * k,
        "emoji_per_1k": len(EMOJI_RX.findall(text)) * k,
        "emoji_share": share(lambda d: EMOJI_RX.search(d.text)),
        "smileys": len(SMILEY_RX.findall(text)),
        "semicolon_per_1k": text.count(";") * k,
        "parentheses_per_1k": text.count("(") * k,
        "caps_emphasis_per_1k": sum(w in CAPS_EMPHASIS for w in words) * k,
        "list_share": share(lambda d: any(LIST_RX.match(u) for u in d.units)),
        "please_share": share(lambda d: PLEASE_RX.search(d.text)),
        "greeting_share": sum(greet.values()) / n,
        "greetings": dict(greet.most_common(5)),
        "signoff_share": sum(sign.values()) / n,
        "signoffs": dict(sign.most_common(5)),
        "mixed_language_share": sum(len(ls) >= 2 for ls in two_parts) / len(two_parts) if two_parts else 0,
        "spelling": {"british": len(BRITISH_RX.findall(text)), "american": len(AMERICAN_RX.findall(text))},
        "markers": markers[:8],
        "phrases": _phrases(docs),
        "ai_tells_used": {t: c for t, rx in AI_TELL_RX.items() if (c := len(rx.findall(usable_low)))},
    }


def _basics(docs: list[Doc]) -> dict:
    """What the profile measures for prompts, measured the same way for writing samples."""
    letters = [d for d in docs if re.search(r"[A-Za-z]", d.text)]
    langs = Counter(filter(None, (profile._lang(d.text) for d in docs)))
    total = sum(langs.values())
    return {
        "median_words": statistics.median(len(d.words) for d in docs) if docs else 0,
        "lowercase_share": sum(d.text == d.text.lower() for d in letters) / len(letters) if letters else 0,
        "languages": [{"language": profile.LANG_NAMES[c], "share": v / total} for c, v in langs.most_common(3)],
    }


def _examples(docs: list[Doc], n: int = 3) -> list[str]:
    """A few typical sentences from your own samples: no numbers, names, links or quotes."""
    sents = [len(_words(s)) for d in docs for s in d.sentences]
    med = statistics.median(sents) if sents else 12
    cands = []
    for d in docs:
        for s in d.sentences:
            ws = s.split()
            if not 8 <= len(ws) <= 25 or len(s) > 180 or s[-1:] not in ".!?" or re.search(rf"[\d@\"“”{GAP}]", s):
                continue
            if any(w[:1].isupper() and not re.match(r"I(?:['’]|$)", w) for w in ws[1:]):
                continue  # probably a name
            cands.append((abs(len(_words(s)) - med), d.group, s))
    out, used = [], set()
    for _dist, group, s in sorted(cands):
        if group not in used:
            used.add(group)
            out.append(s)
        if len(out) == n:
            break
    return out


def collect(sc: insights.Scope, samples: list[tuple[str, str]] | None = None, samples_from: str | None = None,
            examples: bool = False, commits: dict | None = None) -> dict:
    """Everything voice.md says, as plain data. `samples` are (name, text) pairs of the user's own writing;
    `commits` is how your commit messages read (commits.summarize)."""
    sig = profile.signals(sc)
    chat_docs = _prompt_docs(sc)
    chat = None
    if sig.get("enough_data") and chat_docs:
        w = sig["writing"]  # the profile already measures these for prompts
        chat = {**_traits(chat_docs, chat=True), "median_words": w["median_words"],
                "lowercase_share": w["lowercase_share"], "languages": w["languages"]}
    sample_docs = _sample_docs(samples or [])
    written = None
    if sum(len(d.words) for d in sample_docs) >= MIN_SAMPLE_WORDS:
        written = {**_traits(sample_docs, chat=False), **_basics(sample_docs)}

    hits: Counter = Counter()
    said: dict[str, list[dict]] = {}
    asked = 0
    for r in corrections_and_replies(sc):
        keys = feedback_keys(r["text"])
        hits.update(keys)
        asked += bool(keys)
        for k in keys:
            said.setdefault(k, []).append({**r, "text": insights._quote(r["text"])})
    # What you asked for, how often, and the most recent times you said it: counts and places, no rules.
    feedback = [{"key": k, "label": FEEDBACK_LABEL[k], "count": c, "quotes": said[k][-MAX_QUOTES:][::-1]}
                for k, c in hits.most_common()]

    srcs = [s for s in (chat, written) if s]
    checked = sum(s["words"] for s in srcs)
    used = {t for s in srcs for t in s["ai_tells_used"]}
    never = [t for t in AI_TELLS if t not in used] if checked >= MIN_WORDS_FOR_NEVER else []
    return {
        "enough_data": bool(srcs),
        "period": {"start": sc.start.isoformat() if sc.start else None, "end": sc.end.isoformat(), "days": sc.days},
        "sources": {"prompts": chat["docs"] if chat else len(chat_docs), "prompt_words": chat["words"] if chat else 0,
                    "tools": sig["juggling"]["tools"] if sig.get("enough_data") else [],
                    "samples": len(sample_docs), "sample_words": sum(len(d.words) for d in sample_docs),
                    "samples_from": samples_from, "corrections": asked},
        "chat": chat,
        "written": written,
        "feedback": feedback,
        "never": never,
        "never_checked_words": checked,
        "examples": _examples(sample_docs) if examples and written else [],
        "commits": commits,
    }


# ---------------------------------------------------------------- voice.md

def _pct(x: float | None) -> str:
    return "–" if x is None else "under 1%" if 0 < x < 0.005 else f"{x:.0%}"


def _rate(x: float) -> str:
    return "never" if x == 0 else f"{x:.1f} per 1,000 words"


def _most(counts: dict[str, int]) -> str:
    return f" (mostly “{next(iter(counts))}”)" if counts else ""


ROWS: list[tuple[str, str]] = [
    ("Sentence length (median)", "median_sentence_words"),
    ("Message or document length (median)", "median_words"),
    ("All lowercase", "lowercase_share"),
    ("Sentences that start with a capital", "sentence_caps_share"),
    ("“i” written in lowercase", "lowercase_i_share"),
    ("Ends with a full stop", "full_stop_share"),
    ("Contractions (don't rather than do not)", "contractions_share"),
    ("…typed without the apostrophe (dont)", "skipped_apostrophe_share"),
    ("Em dashes (—)", "em_dash_per_1k"),
    ("Other dashes ( – or -- )", "other_dash_per_1k"),
    ("Exclamation marks", "exclamation_per_1k"),
    ("Ellipses (… or ...)", "ellipsis_per_1k"),
    ("Emoji", "emoji_per_1k"),
    ("Smileys like :)", "smileys"),
    ("Semicolons", "semicolon_per_1k"),
    ("Parentheses", "parentheses_per_1k"),
    ("CAPITALS for emphasis", "caps_emphasis_per_1k"),
    ("Uses a bullet or numbered list", "list_share"),
    ("Says please", "please_share"),
]


def cell(t: dict, key: str) -> str:
    v = t.get(key)
    if key.endswith("_words"):
        return f"{v:.0f} words"
    if key.endswith("_per_1k"):
        return _rate(v or 0)
    if key == "smileys":
        return f"{v:,}"
    return _pct(v)


def _sources_lines(v: dict) -> list[str]:
    s, p, out = v["sources"], v["period"], []
    if v["chat"]:
        tools = f" to {', '.join(s['tools'])}" if s["tools"] else ""
        register = ("Prompts are my chat register: quick, short and informal, typed to a tool. They don't show how I "
                    "write to people; my writing samples do." if v["written"] else
                    "Prompts are my chat register: quick, short and informal, typed to a tool. They don't show how I "
                    "write to people.")
        out.append(f"- **Prompts**: {s['prompts']:,} messages I typed{tools} ({p['start'] or 'all time'} → {p['end']}), "
                   f"{s['prompt_words']:,} words once code, links and pasted text are taken out. {register}")
    if v["written"]:
        where = f" from {s['samples_from']}" if s["samples_from"] else ""
        out.append(f"- **Writing samples**: {s['samples']:,} files{where} ({s['sample_words']:,} words), read on this "
                   "computer and not stored. They show how I write to people.")
    else:
        out.append("- **Writing samples**: none yet. For a fuller picture, run `vibewrapped voice --write --samples "
                   "<folder of emails, posts or notes I wrote myself>`.")
    out.append(f"- **Corrections**: I asked an AI to change its writing {s['corrections']:,} times (found in pushback, "
               "interrupts, rejected tool calls and follow-up edits)." if s["corrections"] else
               "- **Corrections**: none of my messages ask an AI to change its writing yet.")
    out.append("- Nothing here quotes my prompts. To read a correction where I made it, run `vibewrapped voice --json` "
               "and open one with `vibewrapped show`." + (" The examples come from my own writing samples."
                                                      if v["examples"] else ""))
    return out


def markdown(v: dict, own_words: str | None = None) -> str:
    if not v.get("enough_data"):
        return ("# How I write\n\nNot enough writing yet (needs ~20 prompts, or writing samples with "
                f"{MIN_SAMPLE_WORDS}+ words).\n")
    chat, written = v["chat"], v["written"]
    s = v["sources"]
    made_from = " and ".join(x for x in (f"{s['prompts']:,} of my prompts" if chat else "",
                                         f"{s['samples']:,} writing samples" if written else "") if x)
    lines = [
        "# How I write",
        "",
        f"_Generated by vibewrapped on {date.today().isoformat()} from {made_from}. {profile.REWRITTEN}_",
        "",
        "This is how I write, measured, for when you write something that goes out in my name (an email, a post, "
        "a README, a commit message, a reply). The numbers are measurements, not rules: weigh them against who "
        "the text is for. What I wrote under “In my own words” comes first.",
        "",
        "## What I asked AIs to change",
        "",
        *[f"- {f['label']}: {f['count']:,} time{'s' if f['count'] != 1 else ''}"
          + (f", most recently on {f['quotes'][0]['timestamp'][:10]}" if f["quotes"] and f["quotes"][0]["timestamp"]
             else "") + "." for f in v["feedback"]],
        *([] if v["feedback"] else ["- Nothing found yet in my corrections and follow-up messages."]),
        "",
        "## My habits, measured",
        "",
    ]
    cols = [(name, t) for name, t in (("With AI (prompts)", chat), ("To people (writing samples)", written)) if t]
    lines.append("| | " + " | ".join(n for n, _ in cols) + " |")
    lines.append("|---|" + "---|" * len(cols))
    for label, key in ROWS:
        if any(t.get(key) is not None for _, t in cols):
            lines.append(f"| {label} | " + " | ".join(cell(t, key) for _, t in cols) + " |")
    lines += ["", "## Languages, greetings and words", ""]
    for t in (t for _name, t in cols):
        who = "With AI" if t is chat else "In my writing"
        langs = ", ".join(f"{x['language']} {x['share']:.0%}" for x in t["languages"]) or "not detected"
        mixed = (f"; {t['mixed_language_share']:.0%} of {'messages' if t is chat else 'samples'} mix languages"
                 if t["mixed_language_share"] >= 0.02 else "")
        lines.append(f"- {who}, languages: {langs}{mixed}.")
        greet, sign = _most(t["greetings"]), _most(t["signoffs"])
        if t is chat:
            lines.append(f"- With AI, {_pct(t['greeting_share'])} of my messages open with a greeting{greet}, "
                         f"{_pct(t['signoff_share'])} end with thanks{sign}, {_pct(t['please_share'])} say please.")
        else:
            lines.append(f"- In my writing, {_pct(t['greeting_share'])} of samples open with a greeting{greet} and "
                         f"{_pct(t['signoff_share'])} have a sign-off{sign}.")
        if t["markers"]:
            lines.append(f"- {who}, words I reach for: "
                         + ", ".join(f"{m['word']} ({m['per_1k']:.0f} per 1,000 words)" for m in t["markers"]) + ".")
        if t["phrases"]:
            lines.append(f"- {who}, phrases I repeat: " + ", ".join(t["phrases"]) + ".")
    uk = sum(t["spelling"]["british"] for _, t in cols)
    us = sum(t["spelling"]["american"] for _, t in cols)
    if uk + us:
        lines.append(f"- Spelling: British {uk}, American {us} (organise or organize, behaviour or behavior…).")
    lines += ["", "## Words I never use", ""]
    if v["never"]:
        lines.append(f"Words common in AI writing that appear not once in {v['never_checked_words']:,} words I "
                     "wrote: " + ", ".join(v["never"]) + ".")
    elif v["never_checked_words"] < MIN_WORDS_FOR_NEVER:
        lines.append(f"Not enough text yet to tell (needs {MIN_WORDS_FOR_NEVER:,}+ words).")
    else:
        lines.append("I use every word on vibewrapped's list of AI favourites at least once.")
    c = v.get("commits")
    if c:
        lines += ["", "## Commit messages", "",
                  f"{c['count']:,} commits with my name on them, in {c['repos']} repositor{'ies' if c['repos'] != 1 else 'y'}. "
                  "This is how my repositories read, which is not proof of how I write.", "",
                  f"- First line: about {c['median_chars']} characters ({c['median_words']} words); "
                  f"{_pct(c['capital_share'])} start with a capital letter, {_pct(c['period_share'])} end with a full stop.",
                  "- Starts with: " + "; ".join(f"{MOODS[k]} {_pct(x)}" for k, x in c["moods"].items() if x >= 0.1) + ".",
                  f"- Type prefix: {c['prefix']}. A body under the first line: {_pct(c['body_share'])}.",
                  f"- AI lines (Co-authored-by, Generated with): {_pct(c['trailer_share'])} of commits."]
        if c["examples"]:
            lines += ["- Examples: " + "; ".join(f"`{e}`" for e in c["examples"]) + "."]
    if v["examples"]:
        lines += ["", "## Examples from my writing", ""]
        for e in v["examples"]:
            lines += [f"> {e}", ""]
        lines.pop()
    lines +=["", "## Sources", "", *_sources_lines(v), "", "## In my own words", "",
              profile.OWN_WORDS_START, (own_words or OWN_WORDS_TEMPLATE).strip(), profile.OWN_WORDS_END, ""]
    return "\n".join(lines)
