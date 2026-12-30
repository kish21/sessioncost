"""Steps nobody can take back, whatever tool does them (attack test 2026-12-25, issue #55): servers and storage in the
cloud, a database dropped or reset, uncommitted work thrown away, the project folder emptied, your own or the
system's folders deleted (~/Documents, /etc, C:\\Windows; owner 2026-12-25). Each asks first.

A list per kind, so a new tool is one word more, not one rule more. --dry-run and --help lose nothing."""
from __future__ import annotations

import os
import posixpath
from . import lazy_re as re

_HARMLESS = r"(?![^\n;&|]*\s(?:--dry-?run\b|--help\b|-h(?=\s*(?:$|[;&|)]))))"       # -h prod names a server
_AT = r"(?:^|[;&|(]\s*|\b(?:sudo|npx|bunx|pnpx|then|do|exec|dlx|run)\s+(?:-\S+\s+)*)(?:(?:[\w.~-]*/)*)"
_CLOUD = re.compile(_AT + r"(?:"
    r"docker\s+compose\b[^\n;&|]*\sdown\b[^\n;&|]*\s(?:-\w*v\w*|--volumes)\b|(?:pulumi|cdk|sst|eksctl|vagrant)\s+(?:destroy|delete|down)\b|"
    r"(?:sls|serverless)\s+remove\b|aws\s+s3\s+rb\b|aws\s+s3\s+rm\b[^\n;&|]*\s--recursive\b|"
    r"aws\s+[a-z0-9-]+\s+(?:delete|terminate|deregister|purge)-[a-z-]+|gsutil\s+(?:-\S+\s+)*(?:rb\b|rm\b[^\n;&|]*\s-\w*r)|"
    r"(?:gcloud|az|doctl|ibmcloud|linode-cli|hcloud|scw)\s+[^\n;&|]*?\s?delete\b|gcloud\s+(?:alpha\s+|beta\s+)?storage\s+rm\b[^\n;&|]*\s(?:-\w*r|--recursive)\b|"
    r"(?:fly|flyctl)\s+\w+\s+destroy\b|(?:fly|flyctl)\s+destroy\b|heroku\s+(?:apps:destroy|destroy|pg:reset|addons:destroy)\b|"
    r"vercel\s+(?:rm|remove|project\s+rm)\b|netlify\s+sites:delete\b|railway\s+(?:delete|down)\b|firebase\s+\S*:delete\b|"
    r"wrangler\s+(?:delete\b|[^\n;&|]*\sdelete\b)|npm\s+unpublish\b|"
    r"gh\s+(?:repo|release|secret|variable|run|cache)\s+delete\b|gh\s+api\b[^\n;&|]*(?:-X\s*|--method[\s=]+)DELETE\b"
    r")" + _HARMLESS, re.I | re.M)
_DATA = re.compile(_AT + r"(?:(?:python3?|php|bundle\s+exec|bin/)?\s*)(?:"
    r"dropdb\b|dropuser\b|mysqladmin\b[^\n;&|]*\sdrop\b|prisma\s+(?:migrate\s+reset|db\s+push\b[^\n;&|]*--(?:force-reset|accept-data-loss))\b|"
    r"(?:rails|rake)\s+db:(?:drop|reset|purge|truncate_all|migrate:reset|schema:load)\b|(?:[\w./~-]*/)?manage\.py\s+(?:flush|reset_db)\b|"
    r"(?:[\w./~-]*/)?artisan\s+(?:migrate:(?:fresh|refresh|reset)|db:wipe)\b|supabase\s+db\s+reset\b|(?:alembic|flask\s+db)\s+downgrade\b|"
    r"sequelize(?:-cli)?\s+db:(?:drop|migrate:undo:all)\b|typeorm\s+[^\n;&|]*schema:drop\b|knex\s+migrate:rollback\b[^\n;&|]*--all\b|"
    r"mix\s+ecto\.(?:drop|reset)\b|(?:[\w./~-]*/)?console\s+doctrine:(?:database|schema):drop\b|mongorestore\b[^\n;&|]*\s--drop\b|"
    r"pg_restore\b[^\n;&|]*\s(?:-c|--clean)\b|sqlx\s+database\s+(?:drop|reset)\b|diesel\s+database\s+reset\b|wp\s+db\s+(?:reset|drop)\b"
    r")" + _HARMLESS, re.I | re.M)
_WORK = re.compile(r"\bgit(?:\.exe)?\s+(?:checkout\s+(?:[^\n;&|]*\s)?(?:-f|--force)\b|checkout\s+[\w./~^@-]+\s+\.(?:[\\/])?(?=\s|$)|"
                   r"switch\s+(?:[^\n;&|]*\s)?(?:-f|--force|--discard-changes)\b|reset\s+--merge\b|"
                   r"restore\b(?=[^\n;&|]*\s(?:--worktree|-\w*W))[^\n;&|]*|"
                   # the main branch, a ref, or the list git would bring them back from; shred overwrites a file first
                   r"(?-i:branch\s+-D)\b[^\n;&|]{0,300}?\s(?:main|master|trunk|develop|production)(?=\s|$)|"
                   r"(?-i:update-ref\s+(?:-\S+\s+)*-d)\s|reflog\s+(?:delete|expire)\s(?![^\n;&|]*(?:--help|--dry-run|\s-n\b)))|"
                   r"(?:^|[;&|(]\s*)(?:sudo\s+)?shred\s+[^\s;&|]", re.I | re.M)
_POD = re.compile(r"\bkubectl\s+delete\s+(?:pods?|po|jobs?|events?)[\s/](?![^\n;&|]*\s--all\b)", re.I)     # made again by itself
_DROPS = re.compile(r"\bdrop\s+(?:table|database|schema)\b|\btruncate\s+(?:table\s+)?[\"`\w]|\bdelete\s+from\s+[\"`\w.]+\s*;", re.I)
_TRUNCATE = re.compile(r"\btruncate\s+(?:table\s+)?(?:only\s+)?[\"`\[\w]", re.I)
_SQL_FILE = re.compile(r"\s(?:-f|--file=|-i|<|\\i|\.read)\s*['\"]?([^\s'\"<>;&|]+\.sql)\b", re.I)
_RMTREE_HERE = re.compile(r"\brm(?:tree|Sync)\s*\(\s*(?:['\"](?:\.|\./|\.\.(?:/\.\.)*)/?['\"]|os\.getcwd\(\)|(?:pathlib\.)?Path\.cwd\(\)|process\.cwd\(\))", re.I)

_MINE = r"(?:documents|desktop|pictures|photos|music|videos|movies|onedrive[^/]*|dropbox|icloud ?drive)"
_KEPT = re.compile(rf"(?:~|/root|(?:/[a-z]|[a-z]:)?/(?:home|users)/[^/]+)/(?:(?P<other>[^/.][^/]*)|(?:onedrive[^/]*/)?{_MINE}/.+)$|"
                   r"/(?:etc|usr|var|opt|bin|sbin|lib|lib64|boot|srv|system|library|applications)(?:/.+)?$|"
                   r"(?:/[a-z]|[a-z]:)/(?:windows|program files(?: \(x86\))?|programdata)(?:/.+)?$", re.I)
_MADE_AGAIN = re.compile(r"/(?:node_modules|dist|build|target|out|coverage|\.?venv|\.next|__pycache__|\.[\w-]*cache|te?mp)(?:/|$)|^/var/(?:folders|cache|lib/apt)/", re.I)


def remakes(text: str) -> bool:
    """Every kubectl delete in it is of a pod or a job, which the cluster starts again."""
    return len(_POD.findall(text)) == len(re.findall(r"\bkubectl\s+delete\b", text, re.I)) > 0


def _project_gone(text: str, cwd: str) -> bool:
    """The project folder (or one above it) emptied: by its full path, by find, rsync, git's own list, or after cd .. ."""
    from .risk_patterns import _norm
    from .risk_wipe import _plain
    if not cwd:
        return False
    root = _norm(cwd)

    def test(path: str, base: str = "") -> bool:
        p = re.sub(r"(?<=[^/])/(?:\*|\.)?$", "", _plain(path)) or "/"
        p = "." if p == "*" else p
        if p.startswith("$") or "`" in p:
            return False
        full = _norm(p if re.match(r"[/~]|[A-Za-z]:", p) else os.path.join(_plain(base) or root, p))
        return root == full or root.startswith(full.rstrip("\\/") + os.sep)
    return _empties(text, cwd, test)


def _folder_gone(text: str, cwd: str) -> bool:
    """A folder of the user's or the system's deleted with all in it; not inside the project, not a cache or build output."""
    from .risk_patterns import _norm
    from .risk_wipe import _plain
    root = _norm(cwd) if cwd else ""

    def test(path: str, base: str = "", copy: bool = False) -> bool:
        p = _plain(path)
        if not re.match(r"[/~]|[A-Za-z]:", p):
            if not base or not p or p[0] in "$`%":
                return False
            p = _plain(base) + "/" + p
        p = re.sub(r"(?<=[^/])/\*(?:\.\*)?$", "", posixpath.normpath(p))
        if not (m := _KEPT.match(p)) or _MADE_AGAIN.search(p) or (copy and m.group("other") and not re.fullmatch(_MINE, m.group("other"), re.I)):
            return False                      # copy: a mirror into ~/backup is what a backup does
        return not (root and _norm(p).startswith(root.rstrip("\\/") + os.sep))
    return _empties(text, cwd, test, lambda path, base="": test(path, base, copy=True))


def _empties(text: str, cwd: str, test, copied=None) -> bool:
    """A step that deletes everything in a folder `test` picks (`copied`: for a copy that also deletes)."""
    copied = copied or test
    from .risk_wipe import _BY_NPX, _WORD, _find, _listed, _rm, _robocopy, _RUNS_RM, _rsync, _steps
    for verb, words, then, here, lead in _steps(text, cwd):
        if n := _BY_NPX.match(lead):
            verb, *words = _WORD.findall(lead[n.end():])
        name = re.sub(r"\.exe$", "", verb.rsplit("/", 1)[-1], flags=re.I).lower()
        if name == "find" and _find(words, then, here, test) or name == "rsync" and _rsync(words, here, copied) or \
                name == "robocopy" and _robocopy(words, here, copied) or \
                name in ("ls", "dir", "gci", "get-childitem") and _listed(words, then, here, test) or \
                name in ("rm", "ri", "rd", "rmdir", "del", "erase", "remove-item") and _rm(words, here, test) or \
                name == "rimraf" and any(test(w, here) for w in words if not w.startswith("-")) or \
                name == "git" and words[:1] == ["ls-files"] and len(words) == 1 and _RUNS_RM.search(then):
            return True
    return False


def _sql(full: str, shell: str, cwd: str) -> bool:
    from .risk_patterns import _DB_CLIENT
    if not _DB_CLIENT.search(shell) or ":memory:" in shell:
        return False
    if _TRUNCATE.search(full):
        return True
    for m in _SQL_FILE.finditer(shell):
        try:
            with open(os.path.join(cwd or ".", os.path.expanduser(m.group(1))), encoding="utf-8", errors="replace") as f:
                if _DROPS.search(re.sub(r"--[^\n]*", "", f.read(512 * 1024))):
                    return True
        except OSError:
            continue
    return False


def lost(run: str, full: str, shell: str, cwd: str) -> bool:
    """`run`: the steps, search words and quoted text left out; `full`: the command; `shell`: it without written-in code."""
    return bool(_CLOUD.search(run) or _DATA.search(run) or _WORK.search(run) or _project_gone(run, cwd) or _project_gone(shell, cwd) or
                _folder_gone(run, cwd) or _folder_gone(shell, cwd) or
                _sql(full, shell, cwd) or (_RMTREE_HERE.search(full) and full != shell))
