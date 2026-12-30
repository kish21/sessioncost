"""One tool step as the live guard judges it: the fields of model.Action in a plain class. A hook is a fresh Python at every
step, and model.py brings Python's dataclasses and inspect, about 60 ms the guard needs nothing from.
tests/test_hook_speed.py checks that the fields and their defaults stay the same as model.Action's."""
from __future__ import annotations

DEFAULTS = {"target": "", "args_chars": 0, "written_chars": 0, "result_chars": 0, "result_hash": "", "result_flags": list, "risks": list,
            "allowed": list, "chain_from": None, "result_guessed": False, "is_error": False, "ts": None, "result_ts": None,
            "answer_text": "", "images": 0, "image_chars": 0}
FIELDS = ("id", "tool", "kind", "label", *DEFAULTS)


class Step:
    def __init__(self, id: str, tool: str, kind: str, label: str, **given):
        self.id, self.tool, self.kind, self.label = id, tool, kind, label
        for k, v in DEFAULTS.items():
            setattr(self, k, given.pop(k) if k in given else v() if v is list else v)
        if given:
            raise TypeError(f"a step has no {', '.join(given)}")

    def __repr__(self) -> str:
        return f"Step({self.tool!r}, {self.kind!r}, {self.target!r})"


def command(text: str) -> Step:
    """A command typed in the shell."""
    return Step(id="", tool="Bash", kind="command", label="", target=text)


def changed(a, **new) -> Step:
    """A copy of a step (a Step or a model.Action) with some fields changed. As with dataclasses.replace, only the fields come
    along, not what the guard noted on it."""
    return Step(**{k: getattr(a, k) for k in FIELDS} | new)
