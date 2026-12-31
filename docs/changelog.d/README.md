# Change notes, one file per change

Since 2026-12-31 every change adds one file here instead of an entry at the
top of [../CHANGELOG.md](../CHANGELOG.md). That file is the index of the history up
to that day ([../changelog/](../changelog/), one file per month) and gets no new entries.

**Why.** Every PR used to add its entry at the same place, under the same date
heading, so each merge into `main` made every other open PR conflict. A
conflicted PR gets no CI run, the branch had to take `main` in, and that
started another run. Between 2026-12-28 and 2026-12-30 there were 59 PR merges
and 48 such update merges. A file of its own cannot conflict.

## Format

- Name: `YYYY-MM-DD-short-slug.md`, the date the change was made, lower case,
  words joined by hyphens. Pick a slug another session will not pick (the
  branch name works).
- First line: `### Title (branch or PR)`, then the same content as before:
  problem, change, commit, how it was verified, what is still unverified.
- Local `config/user_*.json` changes, which git ignores, go in the same file
  under a line `**Local configuration.**` with the file and the change.
- A `runtime` tweak gets a file too. It reaches `main` unchanged with the PR
  that brings the tweak back.
- Never edit another change's file. A correction is a new file that names the
  old one.

## Reading

Newest first: `ls -r docs/changelog.d/*.md | head`. One day:
`cat docs/changelog.d/2026-12-31-*.md`. A word: `rg -l word docs/changelog.d docs/changelog`.
