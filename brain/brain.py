"""Helper for the shared AI brain: see where things stand, log a session, pack it for a chat AI.

    python brain/brain.py status
    python brain/brain.py log --ai ChatGPT --did "Fixed Uzbek month names in parsing"
    python brain/brain.py pack --files bot/parsing.py tests/test_parsing.py
    python brain/brain.py pack --all -o -      # everything, to stdout

Standard library only, so it runs anywhere Python does.
"""

from __future__ import annotations

import argparse
import datetime as dt
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MARKER = "<!-- new entries go below this line -->"
DEFAULT_PACK = Path("brain") / "pack.md"
SKIP_DIRS = {".git", ".venv", "venv", "__pycache__", "node_modules", "data",
             ".pytest_cache", ".ruff_cache"}
LANGS = {".py": "python", ".md": "markdown", ".yml": "yaml", ".yaml": "yaml",
         ".toml": "toml", ".ini": "ini", ".json": "json", ".sh": "bash",
         ".txt": "text", ".example": "bash"}

PACK_INTRO = """\
# Project brain — {name}

Generated {date} from branch `{branch}` at commit `{commit}`.

You are joining a software project that several AIs work on in turn. You can't
see the repository, so this pack is your briefing: the shared rules
(AGENTS.md), where the project stands (STATUS), settled decisions (DECISIONS),
what the last sessions did (LOG){files_note}. Each file sits between
`===== BEGIN <path> =====` and `===== END <path> =====` lines.

Read all of it before you answer. Follow the rules in AGENTS.md, and don't
reverse anything in DECISIONS unless the human asks you to. When you write
code, give whole functions or whole files with their paths, so the human can
paste them in.

When the human says **wrap up**, reply with:
1. A LOG entry, in the template from LOG.md, describing this session.
2. The exact changes to make to STATUS.md, and to DECISIONS.md if you settled
   anything a later AI might undo.
"""


# --- git ------------------------------------------------------------------

def _git(root: Path, *args: str) -> str | None:
    try:
        out = subprocess.run(["git", *args], cwd=root, capture_output=True,
                             text=True, encoding="utf-8", check=True)
    except (OSError, subprocess.CalledProcessError):
        return None
    return out.stdout.strip()


def git_branch(root: Path) -> str:
    return _git(root, "rev-parse", "--abbrev-ref", "HEAD") or "unknown"


def git_commit(root: Path) -> str:
    return _git(root, "rev-parse", "--short", "HEAD") or "uncommitted"


def project_files(root: Path) -> list[str]:
    """Tracked files when git is available, otherwise a walk that skips the usual noise."""
    listed = _git(root, "ls-files")
    if listed is not None:
        return sorted(p for p in listed.splitlines() if (root / p).is_file())
    found = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        for name in filenames:
            found.append((Path(dirpath) / name).relative_to(root).as_posix())
    return sorted(found)


# --- log ------------------------------------------------------------------

def log_entries(text: str) -> list[str]:
    """The entries after the marker, newest first, each starting with '## '."""
    if MARKER not in text:
        return []
    body = text.split(MARKER, 1)[1]
    entries: list[list[str]] = []
    for line in body.splitlines():
        if line.startswith("## "):
            entries.append([line])
        elif entries:
            entries[-1].append(line)
    return ["\n".join(e).strip() for e in entries]


def format_entry(*, ai: str, did: str, branch: str, date: str,
                 files: str | None = None, tests: str | None = None,
                 next_step: str | None = None, heads_up: str | None = None) -> str:
    lines = [f"## {date} · {ai} · branch `{branch}`", "", f"- **Did:** {did}"]
    if files:
        lines.append(f"- **Files:** {files}")
    lines.append(f"- **Tests:** {tests or 'not run'}")
    if next_step:
        lines.append(f"- **Next:** {next_step}")
    if heads_up:
        lines.append(f"- **Heads-up:** {heads_up}")
    return "\n".join(lines)


def add_log_entry(root: Path, entry: str) -> Path:
    """Insert an entry at the top of brain/LOG.md, just under the marker."""
    path = root / "brain" / "LOG.md"
    text = path.read_text(encoding="utf-8")
    if MARKER not in text:
        raise SystemExit(f"{path} has lost its marker line: {MARKER}")
    head, tail = text.split(MARKER, 1)
    path.write_text(f"{head}{MARKER}\n\n{entry.strip()}\n\n{tail.lstrip()}",
                    encoding="utf-8")
    return path


# --- pack -----------------------------------------------------------------

def is_secret(path: str) -> bool:
    name = Path(path).name
    if name == ".env.example":
        return False
    return (name == ".env" or name.startswith(".env.")
            or Path(name).suffix in {".pem", ".key", ".p12"})


def _block(label: str, content: str, lang: str | None = None) -> str:
    """Wrap content in BEGIN/END lines; anything that isn't markdown also gets a code fence."""
    content = content.rstrip("\n")
    if lang is None or lang == "markdown":
        body = content
    else:
        # A fence longer than any backtick run inside the file can't be closed early.
        longest = max((len(run) for run in re.findall(r"`+", content)), default=0)
        ticks = "`" * max(3, longest + 1)
        body = f"{ticks}{lang}\n{content}\n{ticks}"
    return f"===== BEGIN {label} =====\n{body}\n===== END {label} ====="


def _lang(path: str) -> str:
    p = Path(path)
    return "dockerfile" if p.name == "Dockerfile" else LANGS.get(p.suffix, "")


def _read_text(path: Path) -> str | None:
    data = path.read_bytes()
    if b"\0" in data:
        return None
    return data.decode("utf-8", errors="replace")


def _expand(root: Path, raw: list[str]) -> list[str]:
    """Turn the user's paths (files or folders, relative to cwd or repo) into repo paths."""
    tracked = project_files(root)
    out: list[str] = []
    for item in raw:
        candidate = Path(item)
        if not candidate.is_absolute():
            candidate = Path.cwd() / item if (Path.cwd() / item).exists() else root / item
        candidate = candidate.resolve()
        try:
            rel = candidate.relative_to(root.resolve()).as_posix()
        except ValueError:
            print(f"skipped {item}: outside the project", file=sys.stderr)
            continue
        if candidate.is_dir():
            prefix = "" if rel == "." else rel + "/"
            out.extend(p for p in tracked if p.startswith(prefix))
        elif candidate.is_file():
            out.append(rel)
        else:
            print(f"skipped {item}: not found", file=sys.stderr)
    return list(dict.fromkeys(out))


def build_pack(root: Path, files: list[str] | None = None, include_all: bool = False,
               entries: int = 3, date: str | None = None) -> str:
    brain_docs = ["AGENTS.md", "brain/STATUS.md", "brain/DECISIONS.md"]
    chosen = _expand(root, files or [])
    if include_all:
        chosen = list(dict.fromkeys(chosen + [
            p for p in project_files(root)
            if p not in brain_docs and not p.startswith("brain/")]))

    parts = [PACK_INTRO.format(
        name=root.name, date=date or dt.date.today().isoformat(),
        branch=git_branch(root), commit=git_commit(root),
        files_note=", and the source files the human picked" if chosen else "",
    )]
    for doc in brain_docs:
        parts.append(_block(doc, (root / doc).read_text(encoding="utf-8")))

    log_text = (root / "brain" / "LOG.md").read_text(encoding="utf-8")
    newest = log_entries(log_text)[:entries]
    parts.append(_block(f"brain/LOG.md (newest {len(newest)} entries)",
                        "\n\n".join(newest) or "(no entries yet)"))
    parts.append(_block("file tree", "\n".join(project_files(root)), lang="text"))

    for path in chosen:
        if is_secret(path):
            print(f"skipped {path}: looks like a secrets file", file=sys.stderr)
            continue
        text = _read_text(root / path)
        if text is None:
            print(f"skipped {path}: binary", file=sys.stderr)
            continue
        parts.append(_block(path, text, lang=_lang(path)))
    return "\n\n".join(parts) + "\n"


# --- status ---------------------------------------------------------------

def status_text(root: Path) -> str:
    status = (root / "brain" / "STATUS.md").read_text(encoding="utf-8").strip()
    newest = log_entries((root / "brain" / "LOG.md").read_text(encoding="utf-8"))
    last = newest[0] if newest else "(no log entries yet)"
    return (f"On branch {git_branch(root)} at {git_commit(root)}\n\n"
            f"{status}\n\n---- latest log entry ----\n\n{last}\n")


# --- CLI ------------------------------------------------------------------

def main(argv: list[str] | None = None, root: Path = ROOT) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")  # Windows consoles default to cp1252
        except (AttributeError, ValueError):
            pass

    parser = argparse.ArgumentParser(prog="brain", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("status", help="where the project stands, plus the latest log entry")

    log_p = sub.add_parser("log", help="add a session entry at the top of brain/LOG.md")
    log_p.add_argument("--ai", required=True, help="who worked: ChatGPT, Gemini, Cursor, ...")
    log_p.add_argument("--did", required=True, help="what changed and why")
    log_p.add_argument("--files", help="main files touched")
    log_p.add_argument("--tests", help="e.g. 'pytest -> 85 passed'")
    log_p.add_argument("--next", dest="next_step", help="the very next step")
    log_p.add_argument("--heads-up", dest="heads_up", help="traps or half-done work")
    log_p.add_argument("--branch", help="defaults to the current git branch")

    pack_p = sub.add_parser("pack", help="bundle the brain into one file to give a chat AI")
    pack_p.add_argument("--files", nargs="+", default=[], metavar="PATH",
                        help="source files or folders to include")
    pack_p.add_argument("--all", action="store_true", dest="include_all",
                        help="include every tracked file")
    pack_p.add_argument("--entries", type=int, default=3, help="log entries to include (3)")
    pack_p.add_argument("-o", "--output", default=str(DEFAULT_PACK),
                        help="where to write it; '-' prints it instead (brain/pack.md)")

    args = parser.parse_args(argv)

    if args.cmd == "status":
        print(status_text(root), end="")
    elif args.cmd == "log":
        entry = format_entry(ai=args.ai, did=args.did, files=args.files, tests=args.tests,
                             next_step=args.next_step, heads_up=args.heads_up,
                             branch=args.branch or git_branch(root),
                             date=dt.date.today().isoformat())
        path = add_log_entry(root, entry)
        print(f"Added to {path.relative_to(root)}:\n\n{entry}")
    elif args.cmd == "pack":
        text = build_pack(root, files=args.files, include_all=args.include_all,
                          entries=args.entries)
        if args.output == "-":
            print(text, end="")
        else:
            out = Path(args.output)
            out = out if out.is_absolute() else root / out
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(text, encoding="utf-8")
            print(f"Wrote {out} — {len(text):,} characters, about "
                  f"{len(text) // 4:,} tokens. Paste or upload it to the AI.",
                  file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
