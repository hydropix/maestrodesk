#!/usr/bin/env python3
"""Claude Code PreToolUse hook: refuse to read a protected device without masking its secrets.

    python command_guard.py [config.json]      (the tool call arrives as JSON on stdin)

INACTIVE by default: nothing is refused without a config file (default: config.json next to this script)
whose "guard" section says "enabled": true and names at least one device. An active or unreadable config that
cannot be applied refuses the call and says why: a typing mistake must not switch the guard off in silence.

The command line is parsed (Bash or PowerShell), not searched: only a network client that is
really executed against a protected device counts. A device merely quoted in a commit message,
a search pattern, a heredoc written to a file or a comment is ignored.

A read is accepted when its output goes through the masking script, to /dev/null or to an allowed
raw folder, or stays in a variable that is not displayed. This is a guard against mistakes, not
a sandbox: it cannot see what a compiled program, an unknown script language, an alias, a device
name computed at run time or a value coming from another command contacts.

Section "guard" of the config (JSON):
  enabled          true: active; anything else: inactive
  devices          regex list: addresses, host names and variable names of the protected devices
  names            regex list: same, as plain identifiers inside Python code (optional)
  reader_scripts   file names of scripts that read a device and print the raw output
  masker           file name of the masking script (default mask.py): "<masker> <run_mode> -- command", or stdin filter
  run_mode         default "cmd"
  trusted_scripts  file names never analysed
  raw_dirs         folder names where a raw dump is allowed
  messages         {"shown", "draft", "stderr"}: reasons; {"help"}: the command to use instead
"""
import ast
import json
import os
import re
import sys

MESSAGES = {
    "shown": "this command would display the raw output of a protected device",
    "draft": "this command would write the raw output of a protected device to a file",
    "stderr": "error output of a protected device is not masked (add 2>&1 before the pipe)",
    "help": "Do instead: python <folder of secret-guard>/mask.py cmd -- <the same command>",
}
NETWORK = set("""curl wget ssh scp sftp rsync plink pscp psftp nc ncat netcat telnet ftp lftp tftp http https xh
    smbclient smbget snmpwalk snmpget invoke-restmethod irm invoke-webrequest iwr start-bitstransfer
    invoke-command icm enter-pssession new-pssession""".split())
SHELLS = {"sh", "bash", "dash", "zsh", "ksh", "ash"}
POWERSHELLS = {"powershell", "pwsh"}
PYTHONS = re.compile(r"python[\d.]*|py")
INTERPRETERS = {"node", "perl", "ruby", "php", "deno", "bun"}
WRAPPERS = set("""sudo env timeout nohup time command exec nice stdbuf winpty xargs builtin wsl cmd sshpass
    doas setsid ionice""".split())
DECLARE = {"export", "local", "declare", "readonly", "typeset"}
KEYWORDS = {"then", "do", "else", "elif", "!", "in"}
OPENERS = {"{": "}", "if": "fi", "while": "done", "until": "done", "for": "done", "select": "done", "case": "esac"}
FILE_READERS = set("""cat head tail less more sed awk grep egrep fgrep rg strings xxd od base64 jq type
    get-content gc select-string sls sqlite3""".split())
SINKS = {"test", "[", "[[", ":", "true", "unset", "return", "exit", "shift", "sleep"}   # display nothing
DIGESTS = {"wc", "cksum", "md5sum", "sha1sum", "sha256sum", "sha512sum", "out-null", "measure-object"}
CURL_VALUES = "AbcCdDeEFhHKmoPQrtTuUwxXyYz"
CURL_DATA = set("""-d -H -F -w -A -e -b -c -m --json --header --form --form-string --write-out --user-agent --referer
    --cookie --cookie-jar --max-time --connect-timeout --cacert --retry""".split())
SSH_VALUES = "BbcDEeFIiJLlmOopPQRSWw"


def authorities(text):
    """Cut the path and query of URLs: a device named there is only data."""
    return re.sub(r"(\w+://[^/?#\s]+)[/?#]\S*", r"\1", text)


class Denied(Exception):
    pass


class Unparsable(Exception):
    pass


# Where an output goes. Capture: into a variable or a word, judged later by what is done with it.
SAFE, SHOWN, DRAFT, STDERR = "safe", "shown", "draft", "stderr"


class Capture:
    tainted = False


def leak(target):
    if isinstance(target, Capture):
        target.tainted = True
    elif target != SAFE:
        raise Denied(target)


# --- Parsing -------------------------------------------------------------------------
class Word:
    def __init__(self):
        self.text, self.subs, self.quoted = "", [], False


class Simple:
    def __init__(self):
        self.words, self.redirs, self.bodies = [], [], []


class Group:
    def __init__(self, items):
        self.items, self.redirs, self.bodies, self.words = items, [], [], []


class Function:
    def __init__(self, name, body):
        self.name, self.body = name, body


class Parser:
    """Text -> list of pipelines; a pipeline is a list of Simple, Group or Function."""

    def __init__(self, text, powershell=False):
        self.s, self.i, self.ps = text.replace("\r\n", "\n"), 0, powershell
        self.pending, self.tokens = [], []
        self.escape = "`" if powershell else "\\"
        self.tokenize()
        self.p = 0

    # -- characters
    def closing(self, i, opener, closer):
        """Index just after the closer matching an already consumed opener; quotes are respected."""
        depth, s = 1, self.s
        while i < len(s):
            c = s[i]
            if c == self.escape:
                i += 1
            elif c == "'":
                i = s.find(c, i + 1)
                if i < 0:
                    break
            elif c == '"':
                i += 1
                while i < len(s) and s[i] != '"':
                    if s[i] == self.escape:
                        i += 1
                    elif s.startswith("$(", i):
                        i = self.closing(i + 2, "(", ")") - 1
                    i += 1
            elif c == "#" and s[i - 1] in " \t\n;(":
                end = s.find("\n", i)
                i = len(s) if end < 0 else end
            elif not self.ps and (m := re.match(r"<<-?[ \t]*(['\"]?)([\w.\-]+)\1", s[i:])) and s[i - 1] != "<":
                end = re.compile(r"^\t*" + re.escape(m.group(2)) + r"[ \t]*$", re.M).search(s, i + m.end())
                i = end.end() - 1 if end else i + 1
            elif c == opener:
                depth += 1
            elif c == closer:
                depth -= 1
                if not depth:
                    return i + 1
            i += 1
        raise Unparsable("unbalanced " + opener)

    def substitution(self, word, start, opener, closer, keep=False):
        end = self.closing(start, opener, closer)
        inner = self.s[start:end - 1]
        word.subs.append(inner)
        word.text += opener + inner + closer if keep else "\x02"
        self.i = end

    def dollar(self, word):
        """At a $: substitution, ${...} or plain variable."""
        s, i = self.s, self.i
        if s.startswith("$(", i):
            self.substitution(word, i + 2, "(", ")")
        elif s.startswith("${", i):
            end = self.closing(i + 2, "{", "}")
            word.text += s[i:end]
            self.i = end
        else:
            word.text += "$"
            self.i += 1

    def double_quoted(self, word):
        s = self.s
        self.i += 1
        while self.i < len(s):
            c = s[self.i]
            if c == '"':
                if self.ps and s.startswith('""', self.i):
                    word.text += '"'
                    self.i += 2
                    continue
                self.i += 1
                return
            if c == self.escape and self.i + 1 < len(s):
                following = s[self.i + 1]
                if self.ps or following in '"\\$`\n':
                    word.text += "" if following == "\n" else following
                else:
                    word.text += c + following
                self.i += 2
            elif c == "$":
                self.dollar(word)
            elif c == "`" and not self.ps:
                self.substitution(word, self.i + 1, "\0", "`")
            else:
                word.text += c
                self.i += 1
        raise Unparsable("open quote")

    def heredocs(self):
        """At a newline: read the bodies announced on the previous line."""
        for command, mark, quoted in self.pending:
            body = []
            while self.i < len(self.s):
                end = self.s.find("\n", self.i)
                end = len(self.s) if end < 0 else end
                line = self.s[self.i:end]
                self.i = end + 1
                if line.strip() == mark:
                    break
                body.append(line)
            word = Word()
            word.text, word.quoted = "\n".join(body), quoted
            if not quoted:
                inner = Parser.__new__(Parser)
                inner.s, inner.ps, inner.escape = word.text, False, "\\"
                for m in re.finditer(r"(?<!\\)\$\((?!\()", word.text):
                    try:
                        word.subs.append(word.text[m.end():inner.closing(m.end(), "(", ")") - 1])
                    except Unparsable:
                        pass
            command.append(word)
        self.pending = []

    def tokenize(self):
        s, word = self.s, None
        while self.i < len(s):
            c = s[self.i]
            if word is None and c == "#" or (self.ps and s.startswith("<#", self.i)):
                block = s.startswith("<#", self.i)
                end = s.find("#>" if block else "\n", self.i)
                self.i = len(s) if end < 0 else end + (2 if block else 0)
                continue
            if c in " \t\n;&|<>" or (c in "()" and not (self.ps and c == "(")):
                if c in "<>" and word and re.fullmatch(r"\d|\*", word.text) and not word.quoted:
                    descriptor, word = word.text, None
                else:
                    descriptor = ""
                    if word:
                        self.tokens.append(("word", word))
                        word = None
                if c in " \t":
                    self.i += 1
                elif c == "\n":
                    self.i += 1
                    self.tokens.append(("sep", "\n"))
                    if self.pending:
                        self.heredocs()
                elif c in "<>" and not self.ps and s.startswith(("<(", ">("), self.i):
                    word = Word()
                    self.substitution(word, self.i + 2, "(", ")")
                else:
                    op = re.match(r"&>>?|&&|\|\||\|&|;;&?|;&|<<<|<<-?|>>|>&|<&|<>|>\||[;&|<>()]", s[self.i:]).group(0)
                    if self.ps and op in ("&>", "&>>"):
                        op = "&"
                    self.i += len(op)
                    if op in ("|", "|&", "(", ")"):
                        self.tokens.append((op, op))
                    elif op[0] in "<>" or op.startswith("&>"):
                        body = []
                        if op in ("<<", "<<-"):
                            m = re.compile(r"[ \t]*(\\?)(['\"]?)([^\s'\";|&<>()]+)\2").match(s, self.i)
                            if not m:
                                raise Unparsable("heredoc")
                            self.i = m.end()
                            self.pending.append((body, m.group(3), bool(m.group(1) or m.group(2))))
                        self.tokens.append(("redir", (descriptor, op, body)))
                    else:
                        self.tokens.append(("sep", op))
                continue
            word = word or Word()
            if self.ps and (m := re.compile(r"@(['\"])[ \t]*\n(.*?)\n\1@", re.S).match(s, self.i)):
                word.text, word.quoted, self.i = word.text + m.group(2), True, m.end()
            elif c == "'":
                end = s.find("'", self.i + 1)
                if end < 0:
                    raise Unparsable("open quote")
                word.text, word.quoted, self.i = word.text + s[self.i + 1:end], True, end + 1
            elif c == '"':
                word.quoted = True
                self.double_quoted(word)
            elif c == self.escape:
                following = s[self.i + 1:self.i + 2]
                word.text += "" if following == "\n" else following
                self.i += 2
                if following == "\n" and not word.text and not word.quoted:
                    word = None
            elif c == "`":
                end = s.find("`", self.i + 1)
                if end < 0:
                    raise Unparsable("open backquote")
                word.subs.append(s[self.i + 1:end])
                word.text, self.i = word.text + "\x02", end + 1
            elif c == "$":
                self.dollar(word)
            elif self.ps and c in "({":
                self.substitution(word, self.i + 1, c, ")" if c == "(" else "}", keep=True)
            else:
                word.text += c
                self.i += 1
                if not self.ps and c == "=" and s.startswith("(", self.i) and re.fullmatch(r"\w+\+?=", word.text):
                    self.substitution(word, self.i + 1, "(", ")", keep=True)     # array
                    word.subs.pop()
        if word:
            self.tokens.append(("word", word))

    # -- grammar
    def peek(self):
        return self.tokens[self.p] if self.p < len(self.tokens) else (None, None)

    def program(self, closer=None):
        pipelines, stages, current = [], [], None

        def end_pipeline():
            nonlocal stages, current
            if current:
                stages.append(current)
            if stages:
                pipelines.append(stages)
            stages, current = [], None

        while True:
            kind, value = self.peek()
            if kind is None:
                if closer and closer != "esac":
                    raise Unparsable("missing " + closer)
                break
            self.p += 1
            if kind == "sep":
                end_pipeline()
            elif kind in ("|", "|&"):
                current = current or Simple()
                if kind == "|&":
                    current.redirs.append(("2", ">&", "1"))
                stages.append(current)
                current = None
            elif kind == ")":
                if closer == ")":
                    break
                if closer != "esac":
                    raise Unparsable("unexpected )")
                current = None                                          # case pattern
            elif kind == "(":
                if isinstance(current, Simple) and len(current.words) == 1 and self.peek()[0] == ")":
                    self.p += 1                                         # name() body
                    name = current.words[0].text
                    current = Function(name, self.function_body())
                elif current is None:
                    current = Group(self.program(")"))
                elif closer != "esac":
                    raise Unparsable("unexpected (")
            elif kind == "redir":
                current = current or Simple()
                self.redirection(current, value)
            else:
                text = value.text if not value.quoted and not value.subs else None
                if current is None and not self.ps:
                    if text == closer and closer:
                        break
                    if text in KEYWORDS:
                        continue
                    if text == "function":
                        name = self.peek()[1]
                        self.p += 1
                        if self.peek()[0] == "(":
                            self.p += 2
                        current = Function(getattr(name, "text", ""), self.function_body())
                        continue
                    if text in OPENERS:
                        current = Group(self.group(text))
                        continue
                current = current or Simple()
                if isinstance(current, Simple):
                    current.words.append(value)
        end_pipeline()
        return pipelines

    def group(self, opener):
        head = []
        if opener in ("for", "select", "case"):                         # "for x in a b c"
            loop = Simple()
            loop.words.append(Word())
            loop.words[0].text = "for" if opener != "case" else ":"
            while self.peek()[0] == "word" and not (opener == "case" and self.peek()[1].text == "in"):
                loop.words.append(self.peek()[1])
                self.p += 1
            if opener == "case":
                self.p += 1
            head = [[loop]]
        return head + self.program(OPENERS[opener])

    def function_body(self):
        while self.peek() == ("sep", "\n"):
            self.p += 1
        kind, value = self.peek()
        self.p += 1
        if kind == "(":
            return Group(self.program(")"))
        if kind == "word" and value.text in OPENERS:
            return Group(self.group(value.text))
        raise Unparsable("function body")

    def redirection(self, command, value):
        descriptor, op, body = value
        if op in ("<<", "<<-"):
            command.bodies.append(body)
            return
        kind, word = self.peek()
        if kind != "word":
            raise Unparsable("redirection")
        self.p += 1
        if op == "<<<":
            word.quoted = False                                         # "$X" is expanded there
            command.bodies.append([word])
        elif op.startswith("<"):
            if word.subs:                                               # read x < <(command)
                command.bodies.append([word])
        else:
            command.redirs.append((descriptor, op, word.text))


# --- Evaluation ----------------------------------------------------------------------
def base_name(text):
    name = re.split(r"[\\/]", text.strip())[-1].lower()
    return name[:-4] if name.endswith(".exe") else name


class BadConfig(Exception):
    pass


def patterns(config, field):
    """One regex of a list; None if the list is empty. An empty string would match every command: left out."""
    value = config.get(field) or []
    if not isinstance(value, list) or not all(isinstance(p, str) for p in value):
        raise BadConfig(f"{field}: list of regular expressions expected")
    value = [p for p in value if p.strip()]
    for p in value:
        try:
            if re.compile(p).search(""):
                raise BadConfig(f"{field}: {p!r} matches everything")
        except re.error as e:
            raise BadConfig(f"{field}: {p!r} is not a regular expression ({e})") from None
    return re.compile("|".join(f"(?:{p})" for p in value), re.I) if value else None


class Guard:
    def __init__(self, config, cwd="."):
        self.config = config
        self.device = patterns(config, "devices")
        if not self.device:
            raise BadConfig("devices: empty")
        self.names = patterns(config, "names") or self.device
        self.masker = config.get("masker", "mask.py").lower()
        self.readers = {n.lower() for n in config.get("reader_scripts", ())}
        self.trusted = {n.lower() for n in config.get("trusted_scripts", ())}
        self.raw_dirs = {d.lower() for d in config.get("raw_dirs", ())}
        self.cwd, self.env, self.tainted, self.functions = cwd, {}, set(), {}
        self.depth, self.files = 0, set()

    # -- values
    def expand(self, text):
        def value(m):
            name = (m.group(1) or m.group(2)).lower()
            return self.env.get(name, m.group(0))
        for _ in range(3):
            new = re.sub(r"\$(?:\{(\w+)[^{}]*\}|((?:\w+:)?\w+|[@*]))", value, text)[:20000]
            if new == text:
                break
            text = new
        return text

    def carries(self, word):
        """Does this word hold raw device output? (tainted variable or substitution)"""
        names = re.findall(r"\$\{?[#!]?((?:script:|global:)?\w+)", word.text)
        found = any(n.lower() in self.tainted for n in names)
        for sub in word.subs:
            found = self.captured(sub) or found
        return found

    def captured(self, text):
        capture = Capture()
        self.run(text, self.ps, capture, self.err)
        return capture.tainted

    def assign(self, name, value, tainted):
        name = name.lower()
        self.env[name] = value.replace("$" + name, "").replace("${" + name + "}", "")
        (self.tainted.add if tainted else self.tainted.discard)(name)

    def file_target(self, path):
        path = self.expand(path).replace("\\", "/").lower()
        if path in ("/dev/null", "$null", "nul") or self.raw_dirs & set(path.split("/")[:-1]):
            return SAFE if ".." not in path else DRAFT
        return DRAFT

    def redirect(self, redirs, out, err):
        for descriptor, op, target in redirs:
            if op == ">&" and target in ("1", "2"):
                source = out if target == "1" else err
                if (descriptor or "1") == "2":
                    err = source
                else:
                    out = source
                continue
            where = self.file_target(target)
            if op.startswith("&>") or op == ">&" or descriptor == "*":
                out = err = where
            elif descriptor == "2":
                err = where
            elif descriptor in ("", "1"):
                out = where
        return out, err

    # -- structure
    def run(self, text, powershell, out, err):
        if self.depth > 12:
            return
        previous = getattr(self, "ps", False), getattr(self, "err", err)
        self.depth += 1
        self.ps, self.err = powershell, err
        try:
            self.program(Parser(text, powershell).program(), out, err)
        finally:
            self.depth -= 1
            self.ps, self.err = previous

    def program(self, pipelines, out, err):
        for stages in pipelines:
            self.pipeline(stages, out, err)

    def pipeline(self, stages, out, err):
        target = None
        if self.ps and isinstance(stages[0], Simple) and stages[0].words:
            words = stages[0].words                                     # $x = <whole pipeline>
            m = re.match(r"(?:\[[\w.\[\]]+\]\s*)?\$((?:\w+:)?\w+)(\+?=)?$", words[0].text)
            if m and (m.group(2) or (len(words) > 1 and words[1].text in ("=", "+="))):
                target, first = m.group(1), Simple()
                first.words = words[1 if m.group(2) else 2:]
                first.redirs, first.bodies = stages[0].redirs, stages[0].bodies
                stages, out = [first] + stages[1:], Capture()
        # The output of a stage goes where the next stage sends it: resolve from the right.
        flows, following = [], None
        for stage in reversed(stages):
            stage_out, stage_err = self.redirect(getattr(stage, "redirs", ()), out if following is None else following, err)
            flows.append((stage, stage_out, stage_err))
            following = self.through(stage, stage_out)
        previous = None
        for stage, stage_out, stage_err in reversed(flows):
            self.typed_script(previous, stage, stage_out, stage_err)
            self.stage(stage, stage_out, stage_err)
            previous = stage
        if target:
            value = " ".join(self.expand(w.text) for w in stages[0].words) if len(stages) == 1 else ""
            self.assign(target, value, out.tainted)

    def typed_script(self, previous, stage, out, err):
        """echo "command" | bash"""
        if isinstance(previous, Simple) and isinstance(stage, Simple) and previous.words and stage.words:
            words = [self.expand(w.text) for w in stage.words]
            if base_name(words[0]) in SHELLS and all(w.startswith("-") for w in words[1:]) \
                    and base_name(previous.words[0].text) in ("echo", "printf", "cat"):
                text = [" ".join(self.expand(w.text) for w in previous.words[1:])]
                for part in text + [w.text for body in previous.bodies for w in body]:
                    self.run(part, False, out, err)

    def through(self, stage, out):
        """What becomes of the text piped into this stage."""
        if not isinstance(stage, Simple) or not stage.words:
            return out
        words = self.unwrap([self.expand(w.text) for w in stage.words])
        name, args = base_name(words[0]) if words else "", words[1:]
        if self.masker_args(words) == [] or name in DIGESTS:
            return SAFE
        if name in ("grep", "egrep", "rg") and any(re.fullmatch(r"-[a-zA-Z]*[qc][a-zA-Z]*", a) for a in args):
            return SAFE
        if name in ("tee", "tee-object", "out-file", "set-content", "add-content", "sc"):
            files = [a for a in args if not a.startswith("-")]
            if any(self.file_target(f) != SAFE for f in files):
                return DRAFT
            return out if name.startswith("tee") else SAFE
        return out

    def stage(self, stage, out, err):
        if isinstance(stage, Function):
            self.functions[stage.name.lower()] = stage.body
        elif isinstance(stage, Group):
            self.program(stage.items, out, err)
        else:
            self.simple(stage, out, err)

    # -- commands
    def masker_args(self, words):
        """Arguments of the masking script when this command runs it, else None."""
        if words and base_name(words[0]) == self.masker:
            return words[1:]
        if words and PYTHONS.fullmatch(base_name(words[0])):
            for i, w in enumerate(words[1:], 1):
                if not w.startswith("-"):
                    return words[i + 1:] if base_name(w) == self.masker else None
        return None

    def unwrap(self, words):
        """Drop "sudo -u x", "timeout 5", "env A=b", "wsl -d x --"... in front of the real command."""
        while words:
            name = base_name(words[0])
            if name not in WRAPPERS:
                break
            i = 1
            while i < len(words):
                w = words[i]
                if name == "cmd" and re.fullmatch(r"//?[a-z]", w, re.I):
                    i += 1
                elif re.fullmatch(r"-[unkpdPIsgoe]|--(?:user|distribution|signal|cd)", w) and not (name == "wsl" and w == "-e") \
                        and not (name in ("command", "exec", "time", "setsid") and w == "-p"):
                    i += 2
                elif w.startswith("-") or re.fullmatch(r"\d+(?:\.\d+)?[smhd]?", w) or re.match(r"[A-Za-z_]\w*=", w):
                    i += 1
                else:
                    break
            words = words[i:]
        return words

    def simple(self, command, out, err):
        words = list(command.words)
        if not self.ps:
            while words:                                                # VAR=value prefix
                m = re.match(r"(\w+)(\[[^\]]*\])?\+?=", words[0].text)
                if not m:
                    break
                w = words.pop(0)
                self.assign(m.group(1), self.expand(w.text[m.end():]), self.carries(w))
            if words and words[0].text in DECLARE:
                for w in words[1:]:
                    m = re.match(r"(\w+)=", w.text)
                    if m:
                        self.assign(m.group(1), self.expand(w.text[m.end():]), self.carries(w))
                return
        if words and words[0].text == "for" and not self.ps:
            loop = words[1:2]
            values = words[3:] if len(words) > 2 and words[2].text == "in" else []
            if loop:
                tainted = any([self.carries(w) for w in values])
                self.assign(loop[0].text, " ".join(self.expand(w.text) for w in values), tainted)
            return
        texts = [self.expand(w.text) for w in words]
        if texts and not self.ps and words[0].text.startswith("$") and not words[0].quoted:
            texts[:1] = texts[0].split() or [""]                        # C="curl -s ..."; $C
        texts = self.unwrap(texts)
        name = base_name(texts[0]) if texts else ""
        bodies = [w for body in command.bodies for w in body]
        carried = [self.carries(w) for w in words + [b for b in bodies if not b.quoted]]
        if any(carried) and name not in SINKS and name not in NETWORK:
            leak(self.through(command, out))
        if texts:
            self.execute(name, texts[1:], texts, [b.text for b in bodies], out, err)

    def execute(self, name, args, texts, bodies, out, err):
        masked = self.masker_args(texts)
        if masked is not None:
            if masked[:1] == [self.config.get("run_mode", "cmd")]:
                inner = masked[1:]
                if inner[:1] == ["-o"]:
                    inner = inner[2:]
                inner = self.unwrap(inner[1:] if inner[:1] == ["--"] else inner)
                if inner:
                    self.execute(base_name(inner[0]), inner[1:], inner, bodies, SAFE, SAFE)
            return
        if name in self.functions and self.depth < 12:
            self.depth += 1
            saved = {k: self.env.get(k) for k in "123456789@*"}
            self.env.update({str(i): a for i, a in enumerate(args[:9], 1)})
            self.env["@"] = self.env["*"] = " ".join(args)
            self.stage(self.functions[name], out, err)
            self.env.update({k: v or "" for k, v in saved.items()})
            self.depth -= 1
        elif name in self.readers:
            leak(err if err == SAFE or out != SAFE else STDERR)
            leak(out)
        elif name in ("cd", "pushd", "set-location") and args:
            self.cwd = os.path.join(self.cwd, windows_path(args[-1]))
        elif name == "eval":
            self.run(" ".join(args), self.ps, out, err)
        elif name in ("source", "."):
            self.script(args[0] if args else "", args[1:], out, err)
        elif name in SHELLS or name in POWERSHELLS:
            self.shell(name in POWERSHELLS, args, bodies, out, err)
        elif PYTHONS.fullmatch(name) or name in INTERPRETERS:
            self.interpreter(bool(PYTHONS.fullmatch(name)), args, bodies, out)
        elif name in NETWORK:
            self.network(name, args, bodies, out, err)
        elif name in FILE_READERS or name in ("cp", "copy", "copy-item", "robocopy", "mv", "move-item"):
            sources = args if name in FILE_READERS else args[:-1]
            if any(self.share(a) for a in sources):
                leak(out if name in FILE_READERS else self.file_target(args[-1]))
        elif re.search(r"\.(?:sh|bash|ps1|py)$", name):
            self.script(texts[0], args, out, err)
        elif self.ps and re.search(r"WebClient|HttpClient|WebRequest|TcpClient", texts[0] + " ".join(args), re.I) \
                and self.device.search(" ".join(texts)):
            leak(out)

    def share(self, path):
        """UNC path on a device: //host/... or \\\\host\\..."""
        m = re.match(r"(?:file:)?[\\/]{2,}([^\\/]+)(?:[\\/]|$)", path)
        return bool(m and self.device.search(m.group(1)))

    def shell(self, powershell, args, bodies, out, err):
        for i, a in enumerate(args):
            low = a.lower()
            if powershell and re.fullmatch(r"-(?:c|command)", low):
                return self.run(" ".join(args[i + 1:]), True, out, err)
            if powershell and re.fullmatch(r"-(?:f|file)", low):
                return self.script("".join(args[i + 1:i + 2]), args[i + 2:], out, err)
            if not powershell and re.fullmatch(r"-[a-z]*c[a-z]*", a):
                return self.run("".join(args[i + 1:i + 2]), False, out, err)
            if a == "-s" or (powershell and a == "-"):
                break
            if powershell and re.fullmatch(r"-(?:executionpolicy|ep|ex|version|windowstyle|w|outputformat)", low):
                args[i + 1:i + 2] = ["--"]                              # its value is not a script
                continue
            if not a.startswith(("-", "+")):
                return self.script(a, args[i + 1:], out, err)
        for body in bodies:
            self.run(body, powershell, out, err)

    def script(self, path, args, out, err):
        """Analyse a local script file as if its content had been typed."""
        name = base_name(path)
        if name in self.readers:
            return self.execute(name, args, [name] + args, [], out, err)
        if name in self.trusted or name == self.masker:
            return
        kind = os.path.splitext(name)[1]
        full = os.path.normpath(os.path.join(self.cwd, windows_path(path)))
        if kind not in (".sh", ".bash", ".ps1", ".py") or full in self.files or not os.path.isfile(full):
            return
        if os.path.getsize(full) > 300000:
            return
        self.files.add(full)
        with open(full, encoding="utf-8-sig", errors="replace") as f:
            text = f.read()
        if kind == ".py":
            return self.python(text, out)
        if self.device.search(text) or any(r in text.lower() for r in self.readers) or args:
            cwd = self.cwd
            try:
                self.run(text, kind == ".ps1", out, err)
            except Unparsable:
                self.fallback(text)
            self.cwd = cwd

    def interpreter(self, python, args, bodies, out):
        code = list(bodies)
        for i, a in enumerate(args):
            if re.fullmatch(r"-[a-zA-Z]*[ce]|--eval|-r|-p", a):
                code = args[i + 1:i + 2]
                break
            if a == "-":
                break
            if python and a == "-m":
                return
            if not a.startswith("-"):
                return self.script(a, args[i + 1:], out, SHOWN) if python else None
        for text in code:
            if python:
                self.python(text, out)
            elif self.device.search(text) and re.search(r"http|fetch|\bnet\b|socket|exec|spawn|curl|ssh", text):
                leak(out)

    def python(self, text, out):
        """Code that names a device in a string (not a docstring) and can reach the network."""
        try:
            tree = ast.parse(text)
        except (SyntaxError, ValueError):
            if self.device.search(text) and re.search(r"urllib|requests|http|socket|paramiko|subprocess|os\.system", text):
                leak(out)
            return
        modules, strings, docs = set(), [], set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                modules |= {a.name.split(".")[0] for a in node.names}
            elif isinstance(node, ast.ImportFrom):
                modules.add((node.module or "").split(".")[0])
            elif isinstance(node, ast.Attribute) and node.attr in ("system", "popen"):
                modules.add("subprocess")
            elif isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
                docs.add(id(node.value))
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs:
                strings.append(node.value)
        network = {"urllib", "requests", "http", "httpx", "aiohttp", "socket", "ssl", "paramiko", "subprocess",
                   "asyncssh", "fabric", "smbclient", "smbprotocol", "websocket", "websockets"}
        if modules & network and self.masker.rsplit(".", 1)[0] not in modules and any(
                self.names.search(s) or self.device.search(s) for s in strings):
            leak(out)

    # -- network clients
    def network(self, name, args, bodies, out, err):
        if name == "ssh" or name == "plink":
            return self.ssh(args, bodies, out, err)
        if name in ("scp", "pscp", "rsync"):
            plain = [a for a in args if not a.startswith("-")]
            sources = plain[:-1] if len(plain) > 1 else plain
            if any(self.device.search(a) and (":" in a or self.share(a)) for a in sources):
                leak(self.file_target(plain[-1]) if len(plain) > 1 else out)
            return
        if name == "curl":
            return self.curl(args, out, err)
        if name in ("nc", "ncat", "netcat") and any(re.fullmatch(r"-\w*z\w*", a) for a in args):
            return
        if not self.device.search(self.targets(args)):
            return
        if name == "wget":
            files = [args[i + 1] if a in ("-O", "--output-document") or re.fullmatch(r"-[a-zA-Z]*O", a) else a.split("O", 1)[-1]
                     for i, a in enumerate(args) if re.match(r"-[a-zA-Z]*O", a) and (i + 1 < len(args) or len(a) > 2)]
            if files[:1] != ["-"]:
                out = self.file_target(files[0]) if files else DRAFT
        elif self.ps or name in ("irm", "iwr", "invoke-restmethod", "invoke-webrequest", "start-bitstransfer"):
            for i, a in enumerate(args[:-1]):
                if re.fullmatch(r"-(?:outfile|destination)", a, re.I):
                    out = self.file_target(args[i + 1])
        leak(out)

    @staticmethod
    def targets(args):
        """Arguments of a web client without the data it sends (PowerShell and wget options)."""
        kept, skip = [], False
        for a in args:
            if skip:
                skip = False
            elif re.fullmatch(r"-(?:body|headers|useragent|contenttype)|--(?:header|post-data|body-data)", a, re.I):
                skip = True
            elif not re.match(r"--(?:header|post-data|body-data)=", a):
                kept.append(a)
        return authorities(" ".join(kept))

    def curl(self, args, out, err):
        targets, verbose, i = [], False, 0
        files, body_file = [], None
        while i < len(args):
            a = args[i]
            option, value = a, None
            if a.startswith("--"):
                if "=" in a:
                    option, value = a.split("=", 1)
                takes = option in CURL_DATA or re.match(r"--(?:data|url|output|resolve|connect-to|proxy|user|request|config|"
                                                        r"dump-header|trace|cert|key|interface|upload-file|form)", option)
                if takes and value is None and option not in ("--proxy-insecure",):
                    i += 1
                    value = args[i] if i < len(args) else ""
            elif re.match(r"-[A-Za-z#0-9]", a):
                for j, letter in enumerate(a[1:], 1):
                    if letter == "v":
                        verbose = True
                    if letter == "O":
                        body_file = "raw-download"
                    if letter in CURL_VALUES:
                        option, value = "-" + letter, a[j + 1:]
                        if not value:
                            i += 1
                            value = args[i] if i < len(args) else ""
                        break
            else:
                targets.append(a)
            if value is not None:
                if option in ("-o", "--output"):
                    body_file = value
                elif option in ("-D", "--dump-header") or option.startswith("--trace"):
                    files.append(value)
                elif option not in CURL_DATA and not option.startswith("--data"):
                    targets.append(value)
            verbose = verbose or option == "--verbose"
            if option == "--remote-name":
                body_file = "raw-download"
            i += 1
        if not self.device.search(authorities(" ".join(targets))):
            return
        if verbose:
            leak(err if err == SAFE or out != SAFE else STDERR)
        for f in files:
            leak(out if f in ("-", "/dev/stdout") else err if f in ("%", "/dev/stderr") else self.file_target(f))
        leak(out if body_file in (None, "-", "/dev/stdout") else self.file_target(body_file))

    def ssh(self, args, bodies, out, err):
        i, options = 0, []
        while i < len(args) and args[i].startswith("-"):
            a = args[i]
            options.append(a)
            if a[-1] in SSH_VALUES and len(a) <= 4 and not a.startswith("--"):
                i += 1
                options.append(args[i] if i < len(args) else "")
            i += 1
        host, remote = "".join(args[i:i + 1]), args[i + 1:]
        # A local tunnel names devices without reading them; a jump host is only a way through.
        described, skip = [], False
        for o in options:
            if not skip and not re.match(r"-[LRDJWi]", o):
                described.append(o)
            skip = bool(re.fullmatch(r"-[LRDJWi]", o))
        if self.device.search(" ".join(described + [host])):
            if any(re.fullmatch(r"-[A-Za-z]*N[A-Za-z]*", o) for o in options):
                return
            leak(err if err == SAFE or out != SAFE else STDERR)
            leak(out)
        text = " ".join(remote)
        if text:
            self.run(text, False, out, err)
        first = base_name((self.unwrap(remote) or [""])[0].split(" ")[0]) if remote else "sh"
        if first in SHELLS or re.search(r"\b(?:ba)?sh(?: -s)?\b", text):
            for body in bodies:
                self.run(body, False, out, err)

    def fallback(self, text):
        """Command that cannot be parsed: refuse only if a client and a device are both named."""
        clients = "|".join(sorted(map(re.escape, (NETWORK | self.readers) - {"http", "https"})))
        if re.search(r"(?:^|[\s;&|(/])(?:" + clients + r")(?:\.exe)?\s", text, re.I) and self.device.search(text):
            raise Denied(SHOWN)

    def check(self, tool, params):
        """Reason of the refusal (key of messages), or None."""
        try:
            command = params.get("command")
            if isinstance(command, str):
                try:
                    self.run(command, tool == "PowerShell", SHOWN, SHOWN)
                except Denied:
                    raise
                except Exception:                                       # never let a parsing bug open the door
                    self.fallback(command)
            else:
                for field in ("file_path", "path", "notebook_path", "url"):
                    value = params.get(field)
                    if isinstance(value, str):
                        host = re.match(r"\w+://([^/?#]+)", value)
                        if self.share(value) or (host and self.device.search(host.group(1))):
                            return SHOWN
        except Denied as e:
            return str(e)
        return None


def windows_path(path):
    """Git Bash /c/dir -> C:/dir, on Windows only."""
    m = re.match(r"/([a-zA-Z])/", path) if os.name == "nt" else None
    return f"{m.group(1)}:/{path[3:]}" if m else os.path.expanduser(path)


def load(path):
    """Section "guard" of the config when it is active, else None. BadConfig: it exists and cannot be read."""
    try:
        with open(path, encoding="utf-8-sig") as f:
            config = json.load(f)
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as e:
        raise BadConfig(f"unreadable ({e})") from None
    section = config.get("guard") if isinstance(config, dict) else None
    if not isinstance(section, dict) or section.get("enabled") is not True:
        return None
    return section if patterns(section, "devices") else None


def same_file(a, b):
    return isinstance(a, str) and os.path.normcase(os.path.realpath(windows_path(a))) == os.path.normcase(os.path.realpath(b))


def decide(path, call):
    """Text of the refusal, or None."""
    try:
        config = load(path)
        if not config:
            return None
        messages = {**MESSAGES, **(config.get("messages") or {})}
        reason = Guard(config, call.get("cwd") or ".").check(call.get("tool_name", ""), call.get("tool_input") or {})
    except (BadConfig, AttributeError, TypeError, ValueError) as e:
        if call.get("tool_name") == "Read" and same_file((call.get("tool_input") or {}).get("file_path"), path):
            return None                                                 # Claude Code reads a file before it edits it
        return f"secret-guard: its configuration cannot be applied, every call is refused until it is fixed: {path}: {e}"
    return f"{messages[reason]}\n{messages['help']}" if reason else None


def main():
    for stream in (sys.stdin, sys.stdout):
        stream.reconfigure(encoding="utf-8", errors="replace")
    path = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json")
    refusal = decide(path, json.load(sys.stdin))
    if refusal:
        json.dump({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                          "permissionDecisionReason": refusal}}, sys.stdout, ensure_ascii=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
