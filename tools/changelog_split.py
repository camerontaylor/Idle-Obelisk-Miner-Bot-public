#!/usr/bin/env python3
"""Split docs/CHANGELOG.md by month.

docs/CHANGELOG.md keeps its introduction, an index of the month files, the
day sections (`## YYYY-MM-DD`) of the current month and every other section
(the local-configuration table). The day sections of every earlier month move
to docs/changelog/YYYY-MM.md, newest first, with their relative links
re-based for the new directory.

    uv run python tools/changelog_split.py            # keep the newest month in the file
    uv run python tools/changelog_split.py --month 2027-01
    uv run python tools/changelog_split.py --check     # exit 1 if a run would change a file

The month that stays is read from the file, not from the clock: the newest
month that has an entry. So docs/CHANGELOG.md holds entries of one month, and
the move happens in the change that adds a new month's first entry: run this
then (tests/test_changelog_split.py fails in CI until it is run), and on
fresh `main` right before a merge if `docs/CHANGELOG.md` conflicted. It is idempotent: a
second run changes nothing. It refuses to run on a file with merge conflict
markers. New entries always go to the top of docs/CHANGELOG.md; nobody
edits a month file by hand.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DAY = re.compile(r"^## (\d{4}-\d{2})-\d{2}\b")
SECTION = re.compile(r"^## ")
MARKER = re.compile(r"^(<{7}|={7}|>{7}|\|{7})")
INDEX_START = "<!-- changelog-index:start (written by tools/changelog_split.py) -->"
INDEX_END = "<!-- changelog-index:end -->"
LINK = re.compile(r"(\]\()([^)\s]+)")
MONTH_FILE = re.compile(r"^\d{4}-\d{2}\.md$")


def _sections(text):
    """(preamble, [(heading line, body lines)]) split at `## ` headings
    outside code fences."""
    preamble, sections, fenced = [], [], False
    for line in text.split("\n"):
        if line.lstrip().startswith("```"):
            fenced = not fenced
        if not fenced and SECTION.match(line):
            sections.append((line, []))
        elif sections:
            sections[-1][1].append(line)
        else:
            preamble.append(line)
    return preamble, sections


def _rebase(lines):
    """Relative link targets, seen from docs/changelog/ instead of docs/."""
    def target(match):
        link = match.group(2)
        if re.match(r"[a-z][a-z0-9+.-]*:|#|/|<", link):
            return match.group(0)
        if link.startswith("changelog/"):
            return match.group(1) + link[len("changelog/"):]
        return f"{match.group(1)}../{link}"

    out, fenced = [], False
    for line in lines:
        if line.lstrip().startswith("```"):
            fenced = not fenced
        out.append(line if fenced else LINK.sub(target, line))
    return out


def _block(heading, body):
    """One section as lines, ending in exactly one blank line."""
    lines = [heading] + list(body)
    while lines and lines[-1] == "":
        lines.pop()
    return lines + [""]


def _month_header(month):
    return [f"# Change Log {month} (fork)", "",
            f"The entries of {month}, newest first, moved here from",
            "[../CHANGELOG.md](../CHANGELOG.md) by `tools/changelog_split.py`. New entries go to",
            "the top of that file, not here.", ""]


def _days(sections):
    return [(heading, body) for heading, body in sections if DAY.match(heading)]


def plan(changelog_text, month_texts, keep):
    """The files a run writes: {relative path: text}. `month_texts` maps
    `YYYY-MM` to the current text of docs/changelog/YYYY-MM.md."""
    if any(MARKER.match(line) for line in changelog_text.split("\n")):
        raise ValueError("docs/CHANGELOG.md has merge conflict markers; resolve them first")
    preamble, sections = _sections(_without_index(changelog_text))
    while preamble and preamble[-1] == "":
        preamble.pop()

    kept, moved = [], {}
    for heading, body in sections:
        match = DAY.match(heading)
        if match and match.group(1) < keep:      # a newer month than `keep` stays too
            moved.setdefault(match.group(1), []).append((heading, _rebase(body)))
        else:
            kept.append((heading, body))

    months = {}
    for month in sorted(set(month_texts) | set(moved)):
        existing = _days(_sections(month_texts[month])[1]) if month in month_texts else []
        # Newest first, and stable: a moved day goes before an existing one of
        # the same date (it was nearer the top of CHANGELOG.md).
        merged = sorted(moved.get(month, []) + existing, key=lambda item: item[0][3:13], reverse=True)
        lines = _month_header(month)
        for heading, body in merged:
            lines += _block(heading, body)
        months[month] = (len(merged), "\n".join(lines).rstrip("\n") + "\n")

    index = [INDEX_START, "## Earlier months", ""]
    if months:
        index += ["| Month | Days with entries | File |", "| --- | --- | --- |"]
        index += [f"| {month} | {months[month][0]} | [changelog/{month}.md](changelog/{month}.md) |"
                  for month in sorted(months, reverse=True)]
    else:
        index += ["None yet: every entry is below."]
    index += ["", "This file holds the entries of the newest month, newest first, and the",
              "local configuration table at its end. With the first entry of a new month,",
              "`uv run python tools/changelog_split.py` moves the finished month to its own file.",
              INDEX_END]
    # The index is its own section for a reader, but not for the parser: the
    # markers let a later run take it out before it looks for sections.
    lines = preamble + [""] + index + [""]
    for heading, body in kept:
        lines += _block(heading, body)
    out = {"docs/CHANGELOG.md": "\n".join(lines).rstrip("\n") + "\n"}
    for month, (_count, text) in months.items():
        out[f"docs/changelog/{month}.md"] = text
    return out


def _without_index(text):
    """CHANGELOG.md text with the generated index block removed, so that its
    `## Earlier months` heading is not read as a section."""
    lines = text.split("\n")
    if INDEX_START in lines and INDEX_END in lines:
        start, end = lines.index(INDEX_START), lines.index(INDEX_END)
        lines = lines[:start] + lines[end + 1:]
    return "\n".join(lines)


def newest_month(changelog_text):
    """The newest month with a day section in docs/CHANGELOG.md; with none,
    a month later than any, so that nothing is there to move either way."""
    headings = [heading for heading, _body in _sections(_without_index(changelog_text))[1]]
    months = [match.group(1) for match in map(DAY.match, headings) if match]
    return max(months) if months else "9999-12"


def run(root, keep=None, check=False):
    """Write (or with `check` only name) the files a split changes. `keep`
    is the month that stays; None reads it from the file (`newest_month`)."""
    changelog = root / "docs" / "CHANGELOG.md"
    directory = root / "docs" / "changelog"
    month_texts = {path.stem: path.read_text(encoding="utf-8")
                   for path in sorted(directory.glob("*.md")) if MONTH_FILE.match(path.name)} \
        if directory.is_dir() else {}
    text = changelog.read_text(encoding="utf-8")
    files = plan(text, month_texts, keep or newest_month(text))
    changed = []
    for relative, text in files.items():
        path = root / relative
        if not path.exists() or path.read_text(encoding="utf-8") != text:
            changed.append(relative)
            if not check:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text, encoding="utf-8")
    return changed


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--month", default=None,
                        help="the month that stays in docs/CHANGELOG.md "
                             "(default: the newest month that has an entry in it)")
    parser.add_argument("--check", action="store_true",
                        help="write nothing; exit 1 if a run would change a file")
    parser.add_argument("--root", default=str(ROOT), help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.month is not None and not re.fullmatch(r"\d{4}-\d{2}", args.month):
        parser.error("--month expects YYYY-MM")
    try:
        changed = run(Path(args.root), args.month, check=args.check)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    verb = "would change" if args.check else "wrote"
    print(f"{verb} {len(changed)} file(s)" + (": " + ", ".join(changed) if changed else ""))
    return 1 if args.check and changed else 0


if __name__ == "__main__":
    sys.exit(main())
