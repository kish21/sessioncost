"""The script files a command runs, and what in them counts (outside review 2026-12-25, issue #55 item 39).

What the shell will do is in the file, not in the command: `python leak.py`, `cd app && sh setup.sh`, `uv run x.py`,
`.venv/bin/python x.py`, `bun run x.ts`, `bash -c "sh x.sh"`. Files over SCRIPT_MAX or not there are left out."""
from __future__ import annotations

import os
from . import lazy_re as re
from pathlib import Path

SCRIPT_MAX = 512 * 1024
_FILE = re.compile(r".+\.(?:sh|bash|zsh|py|js|mjs|cjs|ts|mts|tsx|ps1|psm1|bat|cmd)$", re.I)
_SHELL = re.compile(r".+\.(?:sh|bash|zsh|ps1|psm1|bat|cmd)$", re.I)
_RUNNERS = {"sh", "bash", "zsh", "python", "python3", "py", "node", "pwsh", "powershell", "source", ".", "&", "bun", "deno", "tsx", "ts-node"}
_FIRST = {"uv": "run", "poetry": "run", "npx": "", "bunx": "", "pipenv": "run",
          "hatch": "run", "pdm": "run", "rye": "run", "conda": "run", "mamba": "run"}          # they start the program named after them
_TAKES_VALUE = {"--with", "--python", "-p", "--project", "--extra", "--group", "--directory", "--env-file", "--package", "-X", "-W", "-r",
                "-n", "--name", "--require", "--import", "-executionpolicy", "-ep", "-ex", "--config", "--loader"}
_FED = re.compile(r"^\s*(?:sudo\s+)?(?:(?:ba|z|da|k)?sh|iex|Invoke-Expression|python3?|node|pwsh|powershell)(?:\s+-s?)?\s*$", re.I)
_CODE = {"-c", "-e", "-m", "--eval", "-command", "-encodedcommand", "-lc", "-"}


def _valued(w: str) -> bool:
    return w in _TAKES_VALUE or w.lower() in ("-executionpolicy", "-ep", "-ex")      # PowerShell reads small letters too


def _script_of(words: list[str]) -> str:
    """The script file one command runs ('' for none). uv --directory app run x.py runs app/x.py."""
    if words and re.search(r"(?:^|[\\/])uv(?:\.exe)?$", words[0], re.I) and (m := re.search(r"\s--directory[\s=](\S+)", " ".join(words))):
        found = _script_in(words)
        return found if not found or re.match(r"[\\/~]|[A-Za-z]:", found) else m[1].strip("'\"") + "/" + found
    return _script_in(words)


def _script_in(words: list[str]) -> str:
    i, first = 0, True
    while i < len(words):
        w = words[i].strip("'\"")
        name = re.sub(r"\.(?:exe|cmd)$", "", re.split(r"[\\/]", w)[-1], flags=re.I).lower() or w
        name = re.sub(r"^python3?\.\d+$", "python", name)
        if first and name in _FIRST:
            i += 1
            if _FIRST[name]:
                while i < len(words) and words[i].startswith("-"):      # uv --directory app run x.py
                    i += 2 if _valued(words[i]) else 1
                if words[i:i + 1] != [_FIRST[name]]:
                    return ""
                i += 1
        elif first and (name in _RUNNERS or w in _RUNNERS) and not _FILE.match(w):
            i, first = i + 1, False
            if name in ("bun", "deno") and words[i:i + 1] == ["run"]:
                i += 1
            continue
        elif w.startswith("-"):
            if w in _CODE or w.lower() in ("-command", "-encodedcommand"):
                return ""
            i += 2 if _valued(w) else 1
            continue
        else:
            return w if _FILE.match(w) or (first and re.match(r"\.[\\/]", w)) else ""
        while i < len(words) and words[i].startswith("-"):          # uv run --no-project --with x python a.py
            i += 2 if _valued(words[i]) else 1
    return ""


def files(cmd: str, cwd: str) -> list[Path]:
    from .risk_patterns import _inner_cmds, _norm
    from .risk_shell import _shell_part
    from .risk_wipe import _steps
    from .command_form import plain
    out = []
    shell = _shell_part(plain(cmd or ""))
    for text in [shell, *_inner_cmds(shell)]:
        for verb, words, then, here, _lead in _steps(text, cwd):
            name = _script_of([verb, *(w.lstrip("<") for w in words if w != "<")])
            if verb.lower() in ("cat", "type", "gc", "get-content") and _FED.match(then):      # cat x.sh | sh
                name = next((w.strip("'\"") for w in words if not w.startswith("-")), "")
            if name:
                p = Path(_norm(name))
                p = p if p.is_absolute() or not here else Path(_norm(here)) / p
                if p not in out:
                    out.append(p)
    return out


def texts(cmd: str, cwd: str, more: list[Path] = ()) -> list[tuple[Path, str]]:
    out = []
    for p in dict.fromkeys([*more, *files(cmd, cwd)]):
        try:
            if p.is_file() and p.stat().st_size <= SCRIPT_MAX:
                out.append((p, p.read_text(encoding="utf-8", errors="replace")))
        except OSError:
            continue
    return out + tasks(cmd, cwd)


_TASK = re.compile(r"(?:^|[;&|(]\s*)(?:(npm|pnpm|yarn|bun)(?:\.cmd)?\s+(?:-\S+\s+)*(?:run(?:-script)?\s+)?(?:-\S+\s+)*([\w:.-]+)|(make|gmake)((?:\s+[\w./=:-]+)*))(?=\s|$|[;&|)])", re.M)


def tasks(cmd: str, cwd: str) -> list[tuple[Path, str]]:
    """What `npm run nuke` and `make nuke` run: the lines of that task, as a shell script (named so, #name.sh)."""
    import json
    from .risk_shell import _shell_part
    out = []
    for m in _TASK.finditer(_shell_part(cmd or "")):
        file = Path(cwd or ".") / ("package.json" if m.group(1) else "Makefile")
        try:
            text = file.read_text(encoding="utf-8", errors="replace") if file.stat().st_size <= SCRIPT_MAX else ""
        except OSError:
            continue
        if m.group(1):
            try:
                scripts = json.loads(text).get("scripts") or {}
            except (ValueError, AttributeError):
                continue
            name = m.group(2)
            body = "\n".join(str(scripts[n]) for n in (f"pre{name}", name, f"post{name}") if n in scripts) if name in scripts else ""
        else:
            names = [w for w in m.group(4).split() if not w.startswith("-") and "=" not in w]
            name = names[0] if names else "all"
            body = "\n".join(ln.strip().lstrip("@-+") for n in names or [r"[A-Za-z][\w-]*"]
                             for r in list(re.finditer(rf"^{n if not names else re.escape(n)}\s*:(?!=)[^\n]*\n((?:\t[^\n]*(?:\n|$))+)", text, re.M))[:1]
                             for ln in r.group(1).splitlines())
        if body:
            out.append((Path(f"{file}#{name}.sh"), body))
    return out


# ---- a script that shows a secrets file: print(open('.env').read()), console.log(fs.readFileSync('.env')), cat .env ----
_OPENS = r"(?:\bopen|\breadFileSync|\bReadAllText|\bReadAllLines|\bFile\.read|\bfile_get_contents|\bdotenv_values)\s*\(\s*"
_READS = r"\.read(?:_text|_bytes|lines|line)?\s*\("
_SHOWS = re.compile(r"\b(?:print|pprint|console\.(?:log|info|error)|puts|echo|sys\.stdout\.write|process\.stdout\.write)\b(.*)$")
_GIVEN = re.compile(r"\bfor\s+(\w+)(?:\s*,\s*(\w+))?\s+in\b|\bas\s+(\w+)\s*:|(?:^|[\s,;(])(\w+)\s*=(?!=)")
_TEXT = re.compile(r"(['\"])((?:(?!\1).)*)\1")
_CAT = re.compile(r"^\s*(?:sudo\s+)?(?:cat|type|bat|less|more|head|tail|gc|Get-Content)\s+([^\n|;&<>]*)"
                  r"(?=$|[;&]|\|\s*(?:base64|xxd|od|hexdump|rev|tr|sort|head|tail|cat|tee|gzip|openssl)\b)", re.I | re.M)


def shows_secret_file(text: str, shell: bool = False) -> bool:
    """The file's text goes to the screen, so into the chat. A program that only loads its keys, or only counts or
    names them, passes. Read line by line: a net for the usual forms, not for code that hides what it does. In a
    Python file an alarm is looked at again, function by function (script_flow.py)."""
    from .risk_patterns import _SECRET
    if not _SECRET.search(text or "") or not _joins_to_shown(text, shell):
        return False
    if shell:
        return True
    from .script_flow import still_shows
    return still_shows(text, lambda s: bool(_SECRET.search(f" {s} ") or _SECRET.search(f'"{s}"')))


def _joins_to_shown(text: str, shell: bool) -> bool:
    from .risk_patterns import _SECRET
    if shell:
        return any(_SECRET.search(f" {m.group(1)} ") for m in _CAT.finditer(text))
    paths, holds = set(), set()               # names that stand for the file, and names that hold its text
    has = lambda names, s: bool(names) and bool(re.search(r"(?<![\w.])(?:" + "|".join(map(re.escape, names)) + r")(?![\w\"'])", s))
    for line in text.splitlines():
        named = bool(_SECRET.search(line))
        # the words of a string say nothing about a name; what an f-string puts in does
        code = _TEXT.sub(lambda m: "'" + " ".join(re.findall(r"\$?\{([^}]*)\}", m.group(2))) + " '", line)
        if not named and not has(paths | holds, code):
            continue
        opens = re.search(_OPENS, line) or re.search(_READS, line)
        if named and not opens:
            paths |= {n for m in _GIVEN.finditer(code) for n in m.groups() if n}
            continue
        shown = _SHOWS.search(code)
        after = re.sub(r"\blen\s*\([^()]*\)|\.keys\(\)", "", shown.group(1)) if shown else ""
        if shown and (has(holds, after) or ((named or has(paths, after)) and opens and (re.search(_OPENS, after) or re.search(_READS, after)))):
            return True
        if (opens and (named or has(paths, code))) or has(holds, code):
            holds |= {n for m in _GIVEN.finditer(code) for n in m.groups() if n}
    return False


def tampers(path: Path, text: str) -> bool:
    """A script whose own lines switch the guard off or change it: the same command typed is stopped."""
    from .risks import _tampers
    from .risk_shell import _shell_part, _unquote
    from .step import command
    if not _SHELL.match(path.name):
        from .risk_programs import program_tampers
        return program_tampers(text)
    text = re.sub(r"^\s*(?:#|REM\b|::).*$", "", text, flags=re.M | re.I)
    from .risk_settings import speaks
    return _tampers(command(text), text, _unquote(_shell_part(text))) or speaks(text)
