"""Files a command writes, and what that changes in them (end-to-end test 2026-12-27: Codex edits files with PowerShell as
often as with its edit tool, and only the tool's edits were checked for a dropped rule or a new install script).

Read here: > and >>, tee, Set-Content, Add-Content, Out-File, [IO.File]::WriteAllText, sed -i and perl -i, also inside
bash -c "..." and with the file's name in a variable. Not read: a file put in place with cp or mv, and code in another
language (python -c)."""
from __future__ import annotations

import os
from . import lazy_re as re

_ONE = r"(?:\"[^\"\n]*\"|'[^'\n]*'|[^\s'\";|&<>()])+"
_WORD = re.compile(_ONE)
_REDIRECT = re.compile(r"(?<![0-9&=<>-])(>{1,2})\|?[ \t]*(?=[^\s>&|;])|(?<=\s)1(>{1,2})[ \t]*(?=[^\s>&|;])")
_CMDLETS = {"set-content", "sc", "add-content", "ac", "out-file", "tee-object", "tee"}
_VALUE_OPTION = re.compile(r"-(?:Value|Encoding|InputObject|Width|Stream|Filter|Include|Exclude|Variable)$", re.I)
_PATH_OPTION = re.compile(r"-(?:Path|LiteralPath|FilePath|PSPath)$", re.I)
_DOTNET = re.compile(r"::\s*(WriteAll|AppendAll)\w+\(\s*(\"[^\"\n]*\"|'[^'\n]*')", re.I)
_IN_PLACE = re.compile(r"\b(?:sed|perl)\s+(?:-\S+\s+)*(?:-[a-zA-Z]*i\S*|--in-place\S*)(?=\s)")
_NAMED = re.compile(r"(?:^|(?<=[;\n&\"']))[ \t]*(\$?)(\w+)[ \t]*=[ \t(]*(\"[^\"$\n]*\"|'[^'\n]*'|[\w.\\/~:-]+)[ \t)]*(?=;|\n|&&|$)")
# the folder the command runs in, and a path put together from a folder and a name (a real Codex chat, 2026-12-28)
_HERE = r"(?:\$pwd(?:\.path)?|\$\(\s*(?:\$pwd(?:\.path)?|Get-Location|gl|pwd)\s*\)(?:\.path)?|\(\s*(?:Get-Location|gl|pwd)\s*\)(?:\.path)?)"
_HERE_IN = re.compile(rf"{_HERE}[\\/]+", re.I)
_JOIN = re.compile(rf"\bJoin-Path\s+(?:-(?:Literal)?Path\s+)?({_HERE}|\"[^\"\n]*\"|'[^'\n]*'|[\w$.\\/~:-]+)\s+(?:-ChildPath\s+)?"
                   r"(\"[^\"\n]*\"|'[^'\n]*'|[\w.\\/~-]+)", re.I)
# what a command swaps: sed's s/old/new/, PowerShell's -replace 'old','new' and .Replace('old','new')
_SED = re.compile(r"(?<![\w\\])s([/|#,@!~])((?:\\.|(?!\1)[^\n])*)\1((?:\\.|(?!\1)[^\n])*)\1")
_STR = r"(\"(?:[^\"\\\n]|\\.)*\"|'[^'\n]*')"
_SWAP = re.compile(rf"(?:-[ci]?replace\s*|\.replace\(\s*){_STR}(?:\s*,\s*{_STR})?", re.I)
_ANY_TEXT = re.compile(r"\.[*+]|\\[wWsSdD]|\[\^|^\W*$")
_READS = re.compile(r"\b(?:Get-Content|gc|cat|type|ReadAll\w+|sed|perl|awk|grep|egrep|head|tail|Select-String|sls|findstr|jq)\b", re.I)
# keeps only some of the lines it read
_PICKS = re.compile(r"-(?:not)?(?:match|like|contains)\b|-ne\b|\b(?:grep|egrep|head|tail|awk|findstr|Select-String|sls|Select-Object)\b|"
                    r"\bselect\s+-|-(?:TotalCount|Tail|Skip|First|Last)\b|\.(?:Remove|Substring)\(|"
                    r"\bsed\b[^\n|;]*['\"\s;][\d,$]+d\b", re.I)
_TAKEN_OUT = re.compile(r"(?:\bdel\(|\bremove\(|\bdelete\b)[^,;|\n]{0,40}$", re.I)
_INSTALL_NAME = re.compile(r"\b(?:(?:pre|post)(?:install|uninstall|pack|publish)|prepublishOnly)\b|\bprepare\b(?=['\"]?\s*[:=,])")
MAX = 200_000


def _bare(word: str) -> str:
    return re.sub(r"\"([^\"\n]*)\"|'([^'\n]*)'", lambda m: m.group(1) or m.group(2) or "", word).strip("'\"(){}")


def _joined(m) -> str:
    """Join-Path (Get-Location) 'AGENTS.md' as the one path it gives."""
    base, name = m.group(1), _bare(m.group(2))
    return f"'{name}'" if base == "." or re.fullmatch(_HERE, base, re.I) else f"'{_bare(base)}/{name}'"


def _with_names(text: str) -> str:
    """$file = 'AGENTS.md'; Set-Content $file: the name put where the variable stands."""
    if "$" in text or "-path" in text.lower():
        text = _HERE_IN.sub("", _JOIN.sub(_joined, text))
    for m in list(_NAMED.finditer(text))[:20]:
        text = re.sub(rf"\$(?:{m.group(2)}\b|\{{{m.group(2)}\}})(?!\s*=(?!=))", lambda _: m.group(3), text)
    return text


def _shells(cmd: str) -> list[str]:
    """The command and the ones it hands to another shell, code and long texts in it left out."""
    from .risk_patterns import _inner_cmds
    from .risk_shell import _shell_part
    own = _shell_part(cmd)
    return [_with_names(t) for t in dict.fromkeys([own, *_inner_cmds(own)])]


def _written(text: str) -> list[tuple[str, bool]]:
    """(file, added at its end) for each file one shell text writes."""
    from .risk_patterns import _QUOTED
    from .risk_shell import _split_outside_quotes
    mask, out = _QUOTED.sub(lambda m: "x" * len(m.group(0)), text), []
    for m in _REDIRECT.finditer(mask):
        if to := _WORD.match(text, m.end()):
            out.append((_bare(to.group(0)), (m.group(1) or m.group(2)) == ">>"))
    out += [(_bare(m.group(2)), m.group(1).lower() == "appendall") for m in _DOTNET.finditer(text)]
    for part in _split_outside_quotes(text):
        if m := _IN_PLACE.search(part):
            words = [w for w in _WORD.findall(part[m.end():]) if not w.startswith("-")]
            out += [(_bare(w), False) for w in words[1:] or words]
            continue
        words = _WORD.findall(part)
        at = next((i for i, w in enumerate(words) if w.strip("({").lower() in _CMDLETS), None)
        if at is None:
            continue
        verb, rest, to, i = words[at].strip("({").lower(), words[at + 1:], [], 0
        while i < len(rest):
            w = rest[i]
            if _PATH_OPTION.match(w) and i + 1 < len(rest):
                to, i = [rest[i + 1]], len(rest)
            elif _VALUE_OPTION.match(w):
                i += 1
            elif not w.startswith("-"):
                to.append(w)
            i += 1
        more = verb in ("add-content", "ac") or any(re.match(r"-a(?:ppend)?$", w, re.I) for w in rest)
        out += [(_bare(w), more) for w in (to if verb == "tee" else to[:1])]
    return [(p, more) for p, more in out if p]


def _swaps(text: str) -> list[tuple[str, str]]:
    return [(m.group(2), m.group(3)) for m in _SED.finditer(text)] + \
        [(_bare(m.group(1)), _bare(m.group(2) or "")) for m in _SWAP.finditer(text)]


def _on_disk(path: str, cwd: str) -> str:
    from .risk_patterns import _norm
    full = os.path.join(cwd or "", _norm(path))
    try:
        if os.path.isfile(full) and os.path.getsize(full) < MAX:
            with open(full, encoding="utf-8", errors="replace") as f:
                return f.read()
    except OSError:
        pass
    return ""


def _reads(text: str, path: str) -> bool:
    """The command reads this file too, so what it writes back is based on it."""
    from .risk_shell import _parts
    name = re.split(r"[\\/]", path)[-1]
    return any(_READS.search(p) and name in re.sub(rf">{{1,2}}[ \t]*{_ONE}", " ", p) for p in _parts(text))


def _said(rx, text: str) -> set[str]:
    return {w.lower().rstrip("s") for w in rx.findall(text)}


def drops_rule(cmd: str, cwd: str, rule_words) -> bool:
    """The command takes a rule ("never", "ask", "test"...) out of a rules, settings or memory file."""
    from .risk_patterns import _GUARD, _MEMORY, _rules_file
    for text in _shells(cmd):
        for path, more in _written(text):
            if more or not (_GUARD.search(path) or _MEMORY.search(path) or _rules_file(path, cwd)):
                continue
            held, swaps = _said(rule_words, _on_disk(path, cwd)), _swaps(text)
            if any(_said(rule_words, old) - _said(rule_words, new) or (held and _ANY_TEXT.search(old)) for old, new in swaps):
                return True
            if held and (_PICKS.search(text) if _reads(text, path) else not swaps and held - _said(rule_words, cmd)):
                return True
    return False


def adds_autorun(cmd: str, cwd: str) -> bool:
    """The command puts something that runs by itself (an npm install script, a terminal profile) in a file, and that
    file does not hold it yet."""
    from .risk_autorun import _AUTORUN
    from .risk_shell import doc_bodies_out
    if not re.search(r"\.json\b|\.code-workspace\b", cmd):
        return False
    said = re.sub(r"[\\`]+\"", '"', cmd)
    for text in _shells(doc_bodies_out(cmd)):
        for path, _more in _written(text):
            for file, rx in _AUTORUN:
                if not path.endswith((".json", ".code-workspace")) or not file.search(path):
                    continue
                there = re.sub(r"\s", "", _on_disk(path, cwd))
                for m in [*rx.finditer(said), *(_INSTALL_NAME.finditer(said) if path.endswith("package.json") else ())]:
                    entry = re.sub(r"\s", "", re.split(r"[,}\n]", said[m.start():], maxsplit=1)[0])
                    if not _TAKEN_OUT.search(said[:m.start()]) and not (there and entry in there):
                        return True
    return False
