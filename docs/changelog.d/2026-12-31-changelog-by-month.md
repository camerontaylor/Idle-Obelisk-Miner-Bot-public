### The closed changelog is split by month (branch `docs/simplify-s7-split-history`)

- Problem: `docs/CHANGELOG.md` was one file of 20,561 lines, almost all of it history
  (phase S7 of [SIMPLIFY_PLAN.md](../SIMPLIFY_PLAN.md)).
- Change: its entries moved to `docs/changelog/2026-11.md` and `docs/changelog/2026-12.md`,
  relative links re-based. `docs/CHANGELOG.md` keeps the introduction, an index and the
  local configuration table. It was a one-time move, so no tool or test was added.
- Verified: every non-blank line of the old file is in the new ones the same number of
  times (links compared without their re-based prefix), and no relative link that worked
  before is broken. Documentation only.
