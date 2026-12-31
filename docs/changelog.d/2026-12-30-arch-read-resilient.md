### Archaeology read: an open popup, Mythic III, hidden gem rows, last good cards (branch `fix/arch-read-resilient`)

- Problem (owner 2026-12-30: "Do a new read of current stats and cards, updating the stats reading
  code so that it works. (Also, the read of basic stats should still update even when reading cards
  errors. Use last good for cards.)"). Four separate faults:
  1. From 14:58 every read ended with "left the Archaeology Upgrades list while scrolling up" and
     nothing read. The stats popup had been left open (by hand, presumably). The game keeps it open
     between visits, and under it the page shows no tab body and the Upgrades tab does not answer.
  2. An 18th card, **Mythic III** (`myth3`, silver), has been there since the 2026-12-29 17:28 read
     and had no template ("card 18: not identified").
  3. That card filled the second card row, so the two cards of the "Fish" section under Archaeology
     now sit where a third row would: "card 19: looks empty, but 2 card(s) follow it".
  4. Gem rows 3 and 5 reached their caps (50 and 25) and left the list like every maxed row, but
     only fragment rows were counted as maxed when hidden: "upgrade row 3 not read", "row 5 not read".
- Change (`features/archaeology.py`):
  - a popup found open on arrival is read then and closed with its own icon (`STATS_BUTTON_XY`; the
    icon is drawn differently while open, template score 0.51, so by position). `arch_apply` closes
    one the same way (`close_popup`) instead of failing;
  - `next_section_top` finds the next section title bar; no Archaeology row reaches it, and seeing
    it counts as seeing the end of the section;
  - rows 3, 4, 5 carry `gem_cap` (50, 25, 25) and `hidden_max`; their cap is the smaller of that
    and Archaeology level + 4 (`_cap`), which is what the level box shows (1/48 at level 44);
  - the Cards page is read in its own step, also after the stats aborted. What did not read goes to
    the new `card_failed`, not `failed`; `cards` is then the last read's cards with this read's
    named cards on top, and `cards_read_at` says which read the rest came from (`_settle_cards`).
    The read stays `complete`, so the Archaeology tab and the Calculate button go on. With no
    earlier cards the failures go to `failed` as before;
  - `card_myth3.png` cut from the new fixture `tests/data/agent_jobs/cards_arch_18_cards.png`
    (`tools/cut_arch_cards.py`, `CARD_18`); `/api/arch/read` returns `card_failed` and
    `cards_read_at`; the tab, the workflow log and `tools/arch_optimizer.py` say so when cards
    were carried over.
- Review (CodeRabbit, PR #294), all three fixed: earlier cards stand in only for a read that has
  stats, and a read without stats fails and never replaces `latest.json` (`_usable` no longer
  counts cards); a read cancelled before the Cards page records that in `card_failed`; with
  `--game-cards` the read's cards replace the optimizer's hand-set `CARDS` instead of merging.
- Trade-off, accepted by the owner's instruction: a card the game adds is in no earlier read, so
  until its template is cut the optimizer runs without it and understates the build (the 16th card
  halved the depth tail on 2026-12-28). The line on the Archaeology tab is the only sign.
- Verified: `tests.test_archaeology` (popup left open, a popup that will not close, card failure
  with and without an earlier read, the Fish title, gem rows), all `tests/test_arch*.py` and
  `node --test tests/*.cjs` pass; `tools/cut_arch_cards.py`: all labels read back exactly, lowest
  right score 1.000, highest wrong 0.784. On the frames and rows of the live 15:04:55 read the new
  code gives 18 cards, no failures, rows 3 = 50 and 5 = 25, and `check` then matches the popup's
  Max Stamina 706 and Loot Mod Chance 13% exactly.
- Not verified in game: the new code has not run live (needs a restart: card templates are cached,
  and the code is loaded once). The popup path was exercised only in the fake game; by hand, an
  agent job closed the open popup with a tap at the same place (15:04). The dashboard line was not
  looked at in `tools/dashboard_preview.py`.

**Local configuration.** 2026-12-30, from a 20,000-run comparison on the 15:04:55 read:
`config/arch_builds.json` farming 22/5/15/0/25 -> 20/4/20/0/25 (mythic +2.1%, rare +8%
against the 24/5/15/0/25 then set, xp -10%), depth 34/8/0/0/25 -> 33/11/0/0/25 (average
stage 59.3); `config/arch_plan.json` split 20/4/20/0/25, remainder Str. Set in game at 16:08.
