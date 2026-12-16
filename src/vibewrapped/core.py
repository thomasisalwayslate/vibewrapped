"""The shared session model every source adapter fills in, plus text helpers.

An adapter turns one tool's logs into `Session` objects; `Session.finish()` returns plain data
that `index.py` writes to SQLite. Nothing here knows about a specific tool.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from collections import Counter
from datetime import UTC, datetime
from functools import lru_cache
from itertools import pairwise
from pathlib import Path

MAX_TEXT = 1_000_000  # a safety cap only: messages are kept whole (longer text is cut and marked)
MAX_LINE = 300  # characters kept for a tool call's command / target
IDLE_CAP = 600  # seconds: longer gaps between events don't count as active session time

LOCAL_PROVIDERS = {"ollama", "lmstudio", "llamacpp", "llama.cpp", "local", "mlx", "vllm", "jan", "localai"}

# ---------------------------------------------------------------- time


def parse_ts(ts) -> float | None:
    """Epoch seconds from ISO strings, epoch seconds or epoch milliseconds."""
    if ts is None or ts == "":
        return None
    if isinstance(ts, (int, float)):
        return ts / 1000 if ts > 1e11 else float(ts)
    try:
        dt = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.timestamp()


def iso(epoch: float | None) -> str | None:
    if epoch is None:
        return None
    return datetime.fromtimestamp(epoch, UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


# ---------------------------------------------------------------- text

SECRET_PATTERNS = [
    re.compile(r"(?<![A-Za-z0-9_-])sk-(?:ant-|proj-|live_|test_|or-)?[A-Za-z0-9_\-]{20,}"),
    re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{30,}"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{30,}"),
    re.compile(r"\bglpat-[A-Za-z0-9_\-]{20,}"),
    re.compile(r"\bxox[abprs]-[A-Za-z0-9\-]{10,}"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bAIza[0-9A-Za-z_\-]{35}\b"),
    re.compile(r"\bhf_[A-Za-z0-9]{30,}"),
    re.compile(r"\beyJ[A-Za-z0-9_\-]{10,}\.eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}"),
    re.compile(r"\b(?:re|rk|pk|sk)_(?:live|test)_[A-Za-z0-9]{16,}"),
    re.compile(r"\b(?:live|test)_[A-Za-z0-9]{30,}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"(?<=://)[A-Za-z0-9._%+-]+:[^/\s@'\"`\[\]()]{6,}(?=@)"),  # user:password@ in URLs
]


def scrub(text: str | None, counter: Counter | None = None) -> str | None:
    """Mask common API-key formats. Logs can contain keys people pasted; the index never should."""
    if not text:
        return text
    for pat in SECRET_PATTERNS:
        text, n = pat.subn("[REDACTED]", text)
        if n and counter is not None:
            counter["secrets_redacted"] += n
    return text


def clip(text: str | None, n: int) -> str | None:
    if text is None:
        return None
    return text if len(text) <= n else text[:n] + f" …[truncated {len(text) - n:,} chars]"


def one_line(text: str | None, n: int = MAX_LINE) -> str | None:
    if not text:
        return None
    return clip(re.sub(r"\s*\n\s*", " ⏎ ", str(text).strip()), n)


BASE64_RX = re.compile(r"data:[\w/+.-]+;base64,[A-Za-z0-9+/=]{100,}|[A-Za-z0-9+/]{300,}={0,2}")


def _strip_base64(m: re.Match) -> str:
    blob = m.group(0)
    if blob.startswith("data:") or (re.search(r"[a-z]", blob) and re.search(r"[A-Z]", blob) and re.search(r"\d", blob)):
        return "[base64 data removed]"
    return blob


# ---------------------------------------------------------------- commands

COMMAND_TOOLS = {
    "git", "gh", "npm", "npx", "bun", "bunx", "pnpm", "yarn", "uv", "uvx", "pip", "pip3", "poetry",
    "vercel", "supabase", "xcrun", "swift", "cargo", "docker", "kubectl", "brew", "go", "dotnet",
    "make", "node", "deno", "python", "python3", "codex", "claude", "opencode", "ollama", "terraform",
}
NO_MATCH_IS_EXIT_1 = {"rg", "grep", "egrep", "fgrep", "test", "[", "diff", "cmp"}
_ENV_ASSIGN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=\S*$")
_WRAPPERS = {"env", "time", "sudo", "command", "exec", "nohup", "timeout"}


def command_head(cmd: str | None) -> str | None:
    """'cd x && FOO=1 npm run build' -> 'npm run'. Groups commands for failure stats."""
    if not cmd:
        return None
    seg = ""
    for part in re.split(r"\n|&&|;|\|\|", cmd.strip()):
        p = part.strip()
        if p and not re.match(r"^(cd|export|source|set|pushd|\.)\b", p):
            seg = p
            break
    toks = seg.replace("(", " ").split()
    while toks and (_ENV_ASSIGN.match(toks[0]) or toks[0] in _WRAPPERS or re.fullmatch(r"\d+[smh]?", toks[0])):
        toks.pop(0)
    if "--" in toks[:4] and toks and toks[0] not in COMMAND_TOOLS:  # wrappers like `secret run -- npm test`
        toks = toks[toks.index("--") + 1:]
    if not toks:
        return None
    head = os.path.basename(toks[0].strip("'\""))
    if head in {"python", "python3", "node", "deno"}:
        return head  # the script name is too specific to group on
    if head in COMMAND_TOOLS and len(toks) > 1 and not toks[1].startswith("-"):
        return f"{head} {toks[1].strip(chr(39) + chr(34))}"[:60]
    return head[:60] or None


# ---------------------------------------------------------------- projects

DEFAULT_ROOTS = ["projects", "code", "src", "dev", "repos", "git", "work", "workspace", "Developer",
                 "Documents/GitHub", "Documents/projects", "Projects", "Code", "Sites"]
NOT_PROJECTS = {"Desktop", "Downloads", "Documents", "tmp", "private", "var", "Users", "home", "", ".", "..",
                "null", "undefined", "None", "NULL"}
_FILE_EXT = re.compile(r"\.(md|txt|json|ya?ml|toml|py|ts|tsx|js|sh|log|db|png|jpe?g|pdf|zip|csv|html)$", re.I)
WINDOWS = os.name == "nt"


def slashed(path: str) -> str:
    """A path with `/` between its folders. On Windows `\\` separates folders too, and a `file:///C:/...` path loses
    the slash before its drive; elsewhere a backslash can be part of a folder's name, so the path is left as it is."""
    path = path.removeprefix("file://")
    if WINDOWS:
        path = re.sub(r"^/(?=[A-Za-z]:)", "", path.replace("\\", "/"))
    return path


def _is_root(path: str) -> bool:
    return path == "/" or (WINDOWS and re.fullmatch(r"[A-Za-z]:/?", path) is not None)


class Projects:
    """Turns a working folder into a project name.

    1. the git repository containing the folder (its top folder's name), when it still exists;
    2. otherwise the first folder under a known root (~/projects/<name>/..., ~/code/<name>, ...);
    3. otherwise the folder's own name, unless it is the home folder or a generic one.
    Renamed projects can be mapped with aliases (config.toml).
    """

    def __init__(self, home: Path, roots: list[str] | None = None, aliases: dict | None = None):
        self.home = slashed(str(home)).rstrip("/")
        self.aliases = aliases or {}
        names = [slashed(r) for r in DEFAULT_ROOTS + list(roots or []) if r]
        self.root_names = {os.path.basename(r.rstrip("/")) for r in names}
        pats = []
        for r in names:
            r = r.replace("~/", "").removeprefix(self.home + "/").strip("/")
            pats.append(re.escape(r))
        self.roots = sorted(set(pats), key=len, reverse=True)
        # In the text of a command a folder name ends at a space or a quote, unless the path is quoted or the
        # space escaped (`"~/projects/My Project"`, `~/projects/My\ Project`). Only folders under the home
        # directory count, so /usr/src/x or app/src/lib don't become projects. On Windows a backslash also
        # separates folders, so it escapes only a space there.
        sep = r"[\\/]" if WINDOWS else "/"
        home_rx = sep.join(re.escape(part) for part in self.home.split("/"))
        alt = "|".join(sep.join(r.split("/")) for r in self.roots)
        start = rf"(?:{home_rx}|~){sep}(?:{alt}){sep}"
        if WINDOWS:
            self.quoted_rx = [re.compile(rf"\"{start}([^/\\\"]+)", re.I), re.compile(rf"'{start}([^/\\']+)", re.I)]
            self.root_rx = re.compile(rf"{start}((?:[^/\\\s\"'`]|\\ )+)", re.I)
        else:
            self.quoted_rx = [re.compile(rf"\"{start}([^/\"]+)"), re.compile(rf"'{start}([^/']+)")]
            self.root_rx = re.compile(rf"{start}((?:[^/\s\"'`\\]|\\.)+)")
        # Codex desktop clones: ~/Documents/Codex/<date>/<slug>/work/<repo>
        self.codex_rx = re.compile(r"/Codex/[^/]+/[^/]+/work/((?:[^/\s\"'`\\]|\\.)+)")

    def _clean(self, name: str | None, whole: bool = False) -> str | None:
        """A project name, or None for what is not one. `whole`: the name is a folder's whole name, read from a
        path known to be one (a working folder), not picked out of the text of a command."""
        if (not name or name in NOT_PROJECTS or name in self.root_names or _FILE_EXT.search(name)
                or (not whole and name[0] in "-$<{*(")):
            return None
        return self.aliases.get(name, name)

    def _from_folder(self, path: str) -> str | None:
        """Project of a path known to be a whole path: the folder under a known root, whatever its name holds."""
        rel = slashed(path)
        parts = rel.split("/")
        for i in range(len(parts) - 4):
            if parts[i] == "Codex" and parts[i + 3] == "work" and parts[i + 4]:
                return self._clean(parts[i + 4], whole=True)
        if rel.startswith("~/"):
            rel = rel[2:]
        elif self._is_home(rel[:len(self.home)]) and rel[len(self.home):len(self.home) + 1] == "/":
            rel = rel[len(self.home) + 1:]
        else:
            return None
        for root in self.roots:
            if rel.startswith(root + "/"):
                return self._clean(rel[len(root) + 1:].split("/")[0], whole=True)
        return None

    def from_path(self, path: str | None, whole: bool = False) -> str | None:
        """Project of a path (roots only; cheap, no disk access). `whole`: `path` is one path, such as a working
        folder or a file a tool touched, so spaces and quotes in its folder names are part of them. Otherwise it is
        the text of a command, where a folder name ends at a space unless the path is quoted or the space escaped."""
        if not path:
            return None
        if whole:
            return self._from_folder(path)
        path = path.removeprefix("file://")
        for rx in (*self.quoted_rx, self.codex_rx, self.root_rx):
            m = rx.search(path)
            if m and (name := self._clean(re.sub(r"\\(.)", r"\1", m.group(1)))):
                return name
        return None

    def _is_home(self, path: str) -> bool:
        """Whether a slashed path is the home folder; Windows paths ignore case (C:/Users/Me is c:/users/me)."""
        return path.casefold() == self.home.casefold() if WINDOWS else path == self.home

    def from_cwd(self, cwd: str | None) -> str | None:
        if not cwd:
            return None
        cwd = slashed(cwd).rstrip("/")
        if cwd == "" or self._is_home(cwd) or _is_root(cwd):
            return None
        top = _git_top(cwd)
        if top and not self._is_home(slashed(top).rstrip("/")):
            return self._clean(os.path.basename(slashed(top).rstrip("/")), whole=True)
        if name := self.from_path(cwd + "/", whole=True):
            return name
        parent = os.path.dirname(cwd)
        if self._is_home(parent) or _is_root(parent) or os.path.basename(parent) in NOT_PROJECTS:
            return self._clean(os.path.basename(cwd), whole=True)
        return None


@lru_cache(maxsize=4096)
def _git_top(path: str) -> str | None:
    p = Path(path)
    for d in (p, *p.parents):
        try:
            if (d / ".git").exists():
                return str(d)
        except OSError:
            return None
    return None


# ---------------------------------------------------------------- pushback

# English keyword heuristics. They miss things and sometimes fire wrongly; they are a signal, not a verdict.
# Each pattern looks for words aimed at the reply ("you forgot", "that's not what", "undo that", an opening
# "no,"), not for a word that also turns up in ordinary instructions ("add a stop button", "never log
# passwords", "implement undo"). tests/pushback.tsv holds labelled examples and the scores to keep.
_OPEN = r"^\s*(?:(?:hm+|ok|okay|uh|um|oh|please|and|but|so)\b[\s,.!]*)?"  # what may come before the first real word
PUSHBACK = [
    ("no", re.compile(_OPEN + r"(?:(?:no|nope|nah)\b(?![.]\s*\d)(?! (?:problem|worries|need|rush|idea|issue|more|longer)\b)[\s,.!:]"
                              r"|(?:wait|hold on|come on|seriously|ugh|what\?)(?:[,.!?:]|\s*$))")),
    ("that's wrong", re.compile(r"\b(?:that|this|it)(?:'?s| is| was| looks) (?:wrong|incorrect|worse|broken)\b"
                                r"|\bthat'?s not (?:right|it|true|correct|what)\b"
                                r"|^\s*(?:wrong|incorrect)\b|\byou\b[^.?!\n]{0,40}\bthe wrong\b")),
    ("i said", re.compile(r"\bi (?:already |just |specifically |explicitly |clearly |literally )?(?:said|told you)\b"
                          r"(?! (?:yes|ok|okay|sure|about|that i|i|we|they)\b)"
                          r"|\bi (?:already |just |specifically |only )?asked (?:for|to|you to|you not to|that)\b"
                          r"|\bi (?:never|didn'?t|did not) (?:ask|asked|say|said|tell|told|want|wanted|mean|meant)\b")),
    ("why did you", re.compile(r"\bwhy (?:did|would|are) you\b")),
    ("undo", re.compile(_OPEN + r"(?:undo|revert|roll ?back|put (?:it|that|them|everything) back)\b"
                                r"|\b(?:undo|revert) (?:that|this|it|your|the last|the change|those)\b"
                                r"|\bput (?:it|that|them|everything) back\b(?! (?:on|in|into|onto) )")),
    ("stop", re.compile(_OPEN + r"stop\b(?! (?:the|a|an|words?|button|icon|if|before|when|after|at|once|there|here|"
                                r"and (?:wait|report|ask))\b)"
                                r"|\bstop (?!\w+ing (?:the|a) \w+ (?:when|if|after|once)\b)\w+ing\b")),
    ("don't", re.compile(r"^[^.!?\n]{0,20}?\b(?:don'?t|do not)\b"
                         r"(?! (?:know|understand|think|get|mind|care|really|forget|worry|need|have|want|see|like|support)\b)")),
    # "this is not a once in a lifetime event" is an explanation: only "not" about the reply itself counts
    ("not what i", re.compile(r"\b(?:not|opposite of) what i\b"
                              r"|\b(?:that|this|it)(?:'?s not| is not| isn'?t| was not| wasn'?t) "
                              r"(?:what|how|right|correct|true|it|working|good|ok|okay|the (?:same|point|issue|problem))\b"
                              r"|" + _OPEN + r"not (?:like )?(?:that|this|quite|really)\b"
                              r"|\bmakes? no sense\b")),
    ("still", re.compile(r"\bstill (?:not (?:working|fixed|right|showing|done|there)|doesn'?t|isn'?t|broken|wrong|the same|"
                         r"failing|missing)\b"
                         r"|\b(?:is|are|it'?s|that'?s) still\b(?! (?:there|true|valid|needed|possible|ok|okay|fine|good|"
                         r"running|up|open|pending|in|the|a|an|on)\b)"
                         r"|^\s*again\?|\b(?:the )?same (?:error|bug|problem|issue|result|mistake)\b"
                         r"|\b(?:it|that|this) (?:doesn'?t|does not|didn'?t|did not) work\b")),
    ("you forgot", re.compile(r"\byou (?:forgot|missed|ignored|skipped|broke|misunderstood|misread|overcomplicated|"
                              r"were supposed to|keep \w+ing)\b"
                              r"|\byou (?:didn'?t|did not)\b(?! (?:need|have to|break)\b)"
                              r"|\b(?:that|this|it) broke\b")),
    ("too much", re.compile(r"^[^.!?\n]{0,25}\btoo (?:much|many|long|big|complex|complicated|verbose|wordy)\b")),
]

THEMES = [
    ("git & releases", r"\b(commit|push|branch|merge|pr|pull request|rebase|release)\b"),
    ("deploys & infra", r"\b(deploy|prod|production|database|migration|domain|dns|server|docker)\b"),
    ("secrets", r"\b(key|secret|token|\.env|password|credential)\b"),
    # before scope: "too many exclamation marks" is about how something reads, not how much was built
    ("wording & tone", r"\b(tone|wording|word|copy|language|sentence|text|formal|jargon|corporate|emoji|"
                       r"exclamation marks?|em dash(es)?|bullet points?)\b"),
    ("scope & overbuilding", r"\b(simple|simpler|simplify|too (much|many|big|long)|overkill|unnecessary|scope|extra|"
                             r"minimal|not ask(ed|ing)|didn'?t ask|i never asked|remove (this|that|it))\b"),
    ("asking vs doing", r"\b(ask(ing)?|go ahead|just do|permission|confirm)\b"),
    ("files & cleanup", r"\b(delete|remove|folder|file|move|rename|trash)\b"),
    ("design & ui", r"\b(colou?r|font|layout|design|ui|spacing|logo|icon|style|animation|screen)\b"),
    ("facts & research", r"\b(research|source|evidence|true|actually|data|hallucinat\w*)\b"),
    ("testing & verifying", r"\b(test|verify|check|build|simulator|browser|screenshot)\b"),
]
_THEMES_RX = [(name, re.compile(rx)) for name, rx in THEMES]

# Context that apps inject into a human turn. Ambient blocks are dropped; pasted material is kept for
# search but ignored when looking for pushback.
AMBIENT_RX = re.compile(
    r"<(in-app-browser-context|artifact-view-context|system-reminder|ide_opened_file|ide_selection|environment_context)"
    r"\b[^>]*>.*?</\1>\s*", re.S)
PASTED_RX = re.compile(r"<(pasted_content|pasted-content)\b[^>]*>.*?(?:</\1>|\Z)", re.S)
NOT_TYPED_PREFIXES = ("<send_user_message_question_reply>", "<bash-input>", "<heartbeat>")


def request_part(text: str) -> str:
    """The words the person typed, without pasted files or blocks."""
    if "## My request:" in text:  # Codex: "# Files pasted by the user: ... ## My request: ..."
        text = text.split("## My request:", 1)[1]
    return PASTED_RX.sub(" ", text).strip()


def pasted_chars(text: str) -> int:
    """How much of a message is pasted material (a pasted block, or files pasted into Codex) rather than typed."""
    if "## My request:" not in text and not PASTED_RX.search(text):
        return 0
    return max(len(text.strip()) - len(request_part(text)), 0)


QUOTED_RX = re.compile(r'"[^"\n]{0,200}"|“[^”\n]{0,200}”|`[^`\n]{0,200}`')


def pushback_trigger(text: str) -> str | None:
    if text.lstrip().startswith(NOT_TYPED_PREFIXES):
        return None
    t = request_part(text).lower().replace("’", "'")
    t = QUOTED_RX.sub(" ", t)  # words in quotes are material (copy, a label, an error), not the person's stance
    if len(t) > 600:  # in long briefs, pushback shows up in the opening lines
        t = t[:200]
    for name, rx in PUSHBACK:
        if rx.search(t):
            return name
    return None


def theme_of(text: str | None) -> str | None:
    if not text:
        return None
    t = text.lower()[:1500]
    for name, rx in _THEMES_RX:
        if rx.search(t):
            return name
    return "other"


# ---------------------------------------------------------------- limits

def limit_window(text: str) -> str:
    """Which limit a "you've hit your limit" message is about."""
    t = text.lower()
    if "weekly" in t or "week" in t:
        return "weekly"
    if "session limit" in t or "hour" in t or "5h" in t:
        return "5h"
    if "credit" in t or "quota" in t or "billing" in t or "spend" in t or "funds" in t:
        return "credits"
    if "opus" in t or "model" in t:
        return "model"
    return "usage"


def error_kind(text: str, status: int | str | None = None) -> str:
    """Rough bucket for an API error: network | overloaded | server | auth | billing | request | other."""
    t = f"{status or ''} {text}".lower()
    if any(w in t for w in ("connection", "enotfound", "econnreset", "timed out", "timeout", "asleep", "sleep",
                            "network", "unable to connect", "cannot connect", "dns", "offline")):
        return "network"
    if "overloaded" in t or "529" in t or "capacity" in t:
        return "overloaded"
    if any(w in t for w in ("401", "403", "authenticat", "api key", "expired", "unauthorized", "oauth")):
        return "auth"
    if any(w in t for w in ("402", "funds", "billing", "payment")):
        return "billing"
    if any(w in t for w in ("500", "502", "503", "504", "server error", "internal", "server_error")):
        return "server"
    if any(w in t for w in ("400", "invalid", "410", "deprecated", "not found", "no models loaded")):
        return "request"
    return "other"


LIMIT_TEXT_RX = re.compile(
    r"usage limit|rate limit|hit your (?:\w+[ -])?limit|limit reached|out of (?:usage )?credits|quota|too many requests|\b429\b",
    re.I)


# ---------------------------------------------------------------- session


class Session:
    """Accumulates one conversation. Adapters call add_*; finish() returns plain, picklable data."""

    def __init__(self, sid: str, source: str, path: str, projects: Projects):
        self.projects = projects
        self.row: dict = {
            "id": sid, "source": source, "kind": "main", "parent_id": None, "project": None,
            "project_source": None, "cwd": None, "title": None, "model": None, "provider": None, "client": None,
            "compacted": 0, "n_compactions": 0, "source_path": path,
        }
        self.messages: list[dict] = []
        self.tool_calls: list[dict] = []
        self.corrections: list[dict] = []
        self.usage: list[dict] = []
        self.limits: list[dict] = []
        self.times: list[float] = []
        self.models: Counter = Counter()
        self.providers: Counter = Counter()
        self.paths: Counter = Counter()
        self.last_assistant_seq: int | None = None
        self.pending_interrupt: dict | None = None
        self.stats: Counter = Counter()
        self._usage_keys: set = set()

    def tick(self, ts) -> float | None:
        e = parse_ts(ts)
        if e:
            self.times.append(e)
        return e

    def add_model(self, model: str | None, provider: str | None = None, weight: int = 1):
        if model and model != "<synthetic>":
            self.models[model] += weight
        if provider:
            self.providers[provider.lower()] += weight

    def add_message(self, role: str, author: str, ts, text: str | None, model: str | None = None,
                    kind: str | None = None, source_id: str | None = None, author_from: str = "source") -> int | None:
        """`kind` says how a message of yours got there when it wasn't typed as a normal turn: "queued" (typed
        while the AI was still working), "answer" (your choice on a question card, not typed words) or
        "command" (a slash command you ran, such as /model: it talks to the tool, not to the AI).
        `source_id` is the tool's own id for the message, when its log has one. `author_from` says how the
        author is known: "source" (the log says who wrote it) or "inferred" (decided by a rule on the text)."""
        if text and role == "user":
            text = AMBIENT_RX.sub("", text)
            if text.lstrip().startswith("<heartbeat>"):
                author, author_from = "agent", "inferred"
        if text:
            text = BASE64_RX.sub(_strip_base64, text)
        text = scrub(clip(text, MAX_TEXT), self.stats)
        if not text or not text.strip():
            return None
        seq = len(self.messages)
        mine = role == "user" and author == "human"
        self.messages.append({"seq": seq, "role": role, "author": author, "timestamp": iso(parse_ts(ts)),
                              "model": model, "text": text, "kind": kind if mine else None,
                              "source_id": str(source_id) if source_id else None, "author_from": author_from})
        if role == "assistant":
            self.last_assistant_seq = seq
        if mine and kind not in NOT_PROMPTS and self.pending_interrupt is not None:
            self.pending_interrupt["message_seq"] = seq  # what you typed after stopping the AI usually says why
            self.pending_interrupt = None
        return seq

    def add_interrupt(self, ts, kind: str = "interrupt", trigger: str = "interrupted", text: str | None = None):
        c = {"message_seq": None, "prev_seq": self.last_assistant_seq, "timestamp": iso(parse_ts(ts)),
             "kind": kind, "trigger": trigger, "theme": theme_of(text) if text else None,
             "text": text[:2000] if text else None}
        self.corrections.append(c)
        if not text:
            self.pending_interrupt = c  # the next human message usually says why

    def add_tool_call(self, **kw):
        kw.setdefault("command_head", command_head(kw.get("command")))
        # the message it follows: what the AI said when it made the call, or what was said just before
        kw.setdefault("after_seq", len(self.messages) - 1 if self.messages else None)
        if kw["status"] == "failed" and kw.get("exit_code") == 1 and kw["command_head"] in NO_MATCH_IS_EXIT_1:
            kw["status"] = "ok"  # grep/rg exit 1 means "no match", not an error
        # A working folder is one path, so a space in it is part of a name. A target can hold more than a path (a
        # pattern, a range, code), so it is read like the text of a command.
        for p, whole in ((kw.get("cwd"), True), (kw.get("target"), False), (kw.get("command"), False)):
            proj = self.projects.from_path(p, whole) if isinstance(p, str) else None
            if proj:
                self.paths[proj] += 1
        kw.pop("cwd", None)
        for k in ("command", "target"):
            kw[k] = scrub(one_line(kw.get(k)), self.stats)
        self.tool_calls.append(kw)

    def add_usage(self, ts, *, model: str | None = None, provider: str | None = None, input: int = 0,
                  output: int = 0, cache_read: int = 0, cache_write: int = 0, reasoning: int = 0,
                  cost: float | None = None, key: str | None = None):
        """Tokens for one model call. `input` excludes cached tokens. `key` dedupes repeated records."""
        if key is not None:
            if key in self._usage_keys:
                return
            self._usage_keys.add(key)
        if not any((input, output, cache_read, cache_write, reasoning, cost)):
            return
        self.usage.append({"timestamp": iso(parse_ts(ts)), "model": model, "provider": provider,
                           "input": int(input or 0), "output": int(output or 0), "cache_read": int(cache_read or 0),
                           "cache_write": int(cache_write or 0), "reasoning": int(reasoning or 0),
                           "cost": float(cost) if cost else None})

    def add_limit(self, ts, kind: str, window: str | None = None, used_percent: float | None = None,
                  resets_at=None, message: str | None = None):
        """kind: hit (blocked by a usage limit) | sample (a usage reading) | api_error."""
        if kind == "api_error":
            window = error_kind(message or "", window)
        self.limits.append({"timestamp": iso(parse_ts(ts)), "kind": kind, "window": window,
                            "used_percent": used_percent, "resets_at": iso(parse_ts(resets_at)),
                            "message": scrub(one_line(message, 200))})

    def finish(self) -> dict:
        r = self.row
        if not r["project"] and r["cwd"]:
            r["project"] = self.projects.from_cwd(r["cwd"])
            r["project_source"] = "cwd" if r["project"] else None
        if not r["project"] and self.paths:
            proj, n = self.paths.most_common(1)[0]
            if n >= 2 and n >= 0.5 * sum(self.paths.values()):
                r["project"], r["project_source"] = proj, "inferred"
        if self.models and not r["model"]:
            r["model"] = self.models.most_common(1)[0][0]
        if self.providers and not r["provider"]:
            r["provider"] = self.providers.most_common(1)[0][0]
        times = sorted(self.times)
        r["started_at"] = iso(times[0]) if times else None
        r["ended_at"] = iso(times[-1]) if times else None
        r["active_minutes"] = round(sum(min(b - a, IDLE_CAP) for a, b in pairwise(times)) / 60, 1)
        if not r["title"]:
            first = next((m["text"] for m in self.messages if m["author"] == "human" and m.get("kind") != "answer"), None)
            if first:
                r["title"] = re.sub(r"\s+", " ", request_part(first))[:80] or None
        set_refs(self.messages)
        return derive({"session": r, "messages": self.messages, "tool_calls": self.tool_calls,
                       "corrections": self.corrections, "usage": self.usage, "limits": self.limits, "stats": self.stats})


# Messages of yours that are not prompts: a choice on a question card, a slash command run for the tool.
NOT_PROMPTS = ("answer", "command")
DERIVED_MESSAGE = ("pasted", "copied")  # concluded by `derive`, so a kept copy never stores them
# A run of your messages this close together was written out by a tool in one go (a migration, an import):
# nobody types three prompts in a second, so their times say when they were copied, not when you typed them.
REPLAY_GAP_S, REPLAY_RUN = 1.0, 3

DERIVED_ROW = ("n_human", "n_assistant", "n_messages", "n_tool_calls", "tokens_input", "tokens_output",
               "tokens_cache_read", "tokens_cache_write", "tokens_reasoning", "cost_usd")


def _replayed(msgs: list[dict]) -> set[int]:
    """Your messages in a run of REPLAY_RUN or more, each under REPLAY_GAP_S after the one before: copies a tool
    wrote out in one go, not prompts typed then. Pairs are left alone (a message and its quick follow-up)."""
    mine = [(m["seq"], t) for m in msgs if m["role"] == "user" and m["author"] == "human"
            and m.get("kind") != "answer" and (t := parse_ts(m["timestamp"])) is not None]
    out: set[int] = set()
    run: list[tuple[int, float]] = []
    for seq, t in mine + [(-1, float("inf"))]:  # the last item only closes the last run
        if run and abs(t - run[-1][1]) >= REPLAY_GAP_S:
            if len(run) >= REPLAY_RUN:
                out.update(s for s, _ in run)
            run = []
        run.append((seq, t))
    return out


def derive(res: dict) -> dict:
    """Fill in everything about a conversation that is concluded rather than recorded: how much of a message
    is pasted, where you pushed back and about what, and the counts. It is worked out from the record with
    today's rules, the same way for a conversation read from a tool's log and for one read from a kept file,
    so a measurement never depends on when a conversation was first read."""
    r, msgs = res["session"], res["messages"]
    recorded = [c for c in res["corrections"] if c["kind"] != "pushback"]  # interrupts and rejected tool calls
    for c in recorded:
        c["theme"] = theme_of(c["text"]) if c.get("text") and c.get("message_seq") is None else None
    explained = {c["message_seq"]: c for c in recorded if c.get("message_seq") is not None}
    replayed = _replayed(msgs)
    pushed, last_ai = [], None
    for m in msgs:
        mine = m["role"] == "user" and m["author"] == "human"
        m["pasted"] = pasted_chars(m["text"]) if mine else 0
        m["copied"] = "replay" if m["seq"] in replayed else None
        if m["role"] == "assistant":
            last_ai = m["seq"]
        if not mine or m.get("kind") in NOT_PROMPTS or m["copied"]:
            continue
        why = explained.get(m["seq"])
        if why is not None:  # typed right after an interrupt: it explains the interrupt, and is not counted twice
            why.update(text=m["text"][:2000], theme=theme_of(request_part(m["text"])))
        elif last_ai is not None:  # the first message of a session is a brief, not pushback
            trig = pushback_trigger(m["text"])
            if trig:
                pushed.append({"message_seq": m["seq"], "prev_seq": last_ai, "timestamp": m["timestamp"],
                               "kind": "pushback", "trigger": trig, "theme": theme_of(request_part(m["text"])),
                               "text": m["text"][:2000]})
    res["corrections"] = sorted(recorded + pushed, key=lambda c: c["timestamp"] or "")  # in the order they happened
    r["n_human"] = sum(1 for m in msgs if m["author"] == "human" and m.get("kind") not in NOT_PROMPTS
                       and not m["copied"])
    r["n_assistant"] = sum(1 for m in msgs if m["role"] == "assistant")
    r["n_messages"] = len(msgs)
    r["n_tool_calls"] = len(res["tool_calls"])
    for f in ("input", "output", "cache_read", "cache_write", "reasoning"):
        r[f"tokens_{f}"] = sum(u[f] for u in res["usage"])
    costs = [u["cost"] for u in res["usage"] if u["cost"]]
    r["cost_usd"] = round(sum(costs), 4) if costs else None
    return res


def unread(path, problem) -> dict:
    """What a parser returns in place of a conversation for a log that is there but could not be read: the
    build goes on, and the index says which file it was instead of leaving it out in silence."""
    why = str(problem).replace(f"'{path}'", "").replace(str(path), "")  # the path is said once, beside it
    return {"unread": str(path), "problem": " ".join(why.split()).rstrip(" :")[:200]}


REF_RX = re.compile(r"^m[0-9a-f]{10}$")


def set_refs(messages: list[dict]) -> None:
    """Give each message a `ref` that says which message it is, not where it sits. Positions shift when a
    parser learns to read more; a ref does not. It is made from the tool's own id for the message when the log
    has one (`ref_from` "source"), else from its time and role ("time"), else from its words ("text"). Two
    messages that share that identity are told apart by which comes first."""
    seen: Counter = Counter()
    for m in messages:
        if m.get("source_id"):
            key, how = ("id", m["source_id"]), "source"
        elif m.get("timestamp"):
            key, how = ("at", m["timestamp"], m["role"]), "time"
        else:
            key, how = ("text", m["role"], hashlib.sha1(m["text"].encode()).hexdigest()), "text"
        n = seen[key]
        seen[key] += 1
        m["ref"] = "m" + hashlib.sha1(repr((*key, n)).encode()).hexdigest()[:10]
        m["ref_from"] = how


def as_dict(value) -> dict:
    """`value` if it is a dict, else an empty one: logs are not always shaped as expected."""
    return value if isinstance(value, dict) else {}


def text_of(content) -> str:
    """Text from the common content shapes: a string, or a list of {type: text, text} blocks."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        out = []
        for b in content:
            if isinstance(b, dict) and b.get("type") in ("text", "Text", "input_text", "output_text"):
                out.append(b.get("text") or "")
            elif isinstance(b, str):
                out.append(b)
        return "\n".join(out)
    return ""


def json_target(value) -> str | None:
    if value is None:
        return None
    return clip(value if isinstance(value, str) else json.dumps(value, ensure_ascii=False), MAX_LINE)
