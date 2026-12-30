### Faster CI and a lighter merge rule (branch `ci/light-merge-policy`)

- **Problem.** PRs waited on CI again and again. Measured on 2026-12-31 over
  the last 200 runs (about two days): a run took 14.1 minutes (median), 13.2 of
  them one serial `unittest discover` of 4,137 tests on `windows-latest`; a PR
  branch averaged 2.8 runs, the worst 11 (#286) and 9 (#300). Since 2026-12-28
  there were 59 PR merges into `main` and 48 merges of `main` into a branch,
  and 111 of 164 commits touched `docs/CHANGELOG.md`: each merge made the
  other open PRs conflict at the top of that file, and each update started a
  new run. `main` has no branch protection, so the waiting was a working rule,
  not a GitHub requirement.
- **Change (owner 2026-12-31: "Approve. Implement please").**
  - `AGENTS.md` has a section "Merging": one green run per PR, still valid
    when `main` moves or documentation changes; no independent review or crq
    run required; the push run on `main` is the integration check and is fixed
    forward; deploy to `runtime` only from a green `main` commit.
  - Change notes are one file per change in `docs/changelog.d/`
    ([README](README.md)). `docs/CHANGELOG.md` is closed. The conflict-marker
    grep rule left `AGENTS.md` with it.
  - `.github/workflows/tests.yml`: PRs and pushes run on `ubuntu-latest` with
    uv (`uv sync --frozen`), the Python suite in four parallel shards
    (`tools/ci_shard.py`, split by `def test_` count), and all 14
    `tests/*.cjs` in a job `dashboard` (the old list ran 9). A new push to a
    PR cancels the run before it. A change that only touches `docs/` or
    Markdown starts no run (no test opens such a file). Windows runs the whole
    suite nightly and with `-f windows=true`. CI now sets `OBELISK_NO_DEVICE=1`.
  - `tests/test_ci_shard.py`: every test file is in exactly one shard.
- **Verified.** `tests/test_ci_shard.py` (4 tests) and `node --test
  tests/*.cjs` (219 tests) pass on saturn; the four shards list 37/37/39/39
  files with 1,033 or 1,034 tests each. The run times on Ubuntu are in the PR.
- **Not verified.** The Windows job has not run in its new place (first
  nightly). Two PRs that are each green can still break `main` together; the
  rule accepts that and fixes it forward.
