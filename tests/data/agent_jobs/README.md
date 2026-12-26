# Agent-job fixtures (2026-12-26)

Frames from the first heavy use of agent jobs, the Archaeology card read.
Saved here because `temp/agent_jobs/` is gitignored and pruned at 200 jobs,
and `docs/AGENT_JOBS_V2.md` section 10 needs them as acceptance fixtures.

| File | What it is | What it is for |
| --- | --- | --- |
| `cards_arch_section.png` | the Cards page scrolled to the Archaeology section, all 15 cards | the grid/anchor tests, and the card levels by frame colour |
| `cards_tooltip_leg2_standard.png` | "Standard Tier 2 Legendary Arch Card" | `read_text`: 25 of 30 glyphs, `d` and `C` under 0.80 |
| `cards_tooltip_leg1_polychrome.png` | "Polychrome Tier 1 Legendary Arch Card" | same, and the polychrome bonus lines |
| `cards_tooltip_myth2_standard.png` | "Standard Tier 2 Mythic Arch Card" | same, and a greyed-out Gilded line |
| `cards_refused_ambiguous_rect.png` | the frame saved when `tap_seen` refused | the refusal path: "matches in two places (1.00 and 0.98)" |

The three tooltips were read by tapping cards 12, 13 and 15 with `tap_seen`;
they are what pinned the card row to uneven groups (Dirt/Common/Rare have
three tiers, Epic/Legendary/Mythic two). See docs/ARCHAEOLOGY.md.

## Scrollbar strips (`thumb/`)

Full-height strips (x 870-900) cut from saved agent-job list frames, pasted
at x 870 of a black 900x1600 frame by the tests. `core/scrollbar.py` reads
the thumb's top and bottom from them: the track is x 874-884, the thumb
x 888-898. The values below are `thumb()` with the page's own track.

| Strip | Thumb | What it is for |
| --- | --- | --- |
| `upgrades_top.png` | 216-342 | the Archaeology Upgrades tab at the top |
| `upgrades_mid.png` | 457-586 | the same list scrolled down |
| `idols_top.png` | 497-776 | the Idols tab: its top is the second `list_top` |
| `idols_mid.png` | 668-947 | the Idols tab scrolled down |
| `cards_top.png` | 540-779 | the top of the Cards list ("Ores"): the bar stops short of the list edge |
| `cards_mid.png`, `cards_end.png` | 832-1071, 1145-1360 | cards in the middle and at the end |
| `contracts_mid.png`, `contracts_end.png` | 718-969, 1180-1377 | Contracts; the page header sits above the track, where the old `upgrade_rows.scroll_thumb` reads it as the bar |
| `contracts_top.png` | 445-662 | Contracts at the top |
| `challenges_top.png` | 216-364 | the Challenges list at the top |
| `digsite_none.png` | none | the Archaeology Dig Site page: no scrollbar at all |
