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
