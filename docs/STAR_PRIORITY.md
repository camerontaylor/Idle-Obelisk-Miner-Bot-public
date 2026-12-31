# Star Priority

Which star floor star chasing goes to. Owner 2026-12-30; replaces the two
settings `STAR_PREFER_ZONE` ("Star zone") and `STAR_SIGN` ("Star sign") with one
ordered list, `STAR_PRIORITY`.

## Why

The star zone setting had grown one choice per wish: a zone, two zones joined
with `+`, `stone_lowest`, `stone_2_7`, `most_left`, `least_level`,
`roman_or_w2w1`. The star sign was a second setting that ran before it. Three
problems followed:

- A new wish needed a new choice and code for it (`roman_or_w2w1` was a table
  of floor bands; the next one would have been another).
- The level orders (`most_left`, `least_level`) are about the star, not about a
  zone, and sat in the wrong setting.
- `STAR_SIGN` was chased past its level cap. The owner used the level orders as
  a proxy for "the stars I want" to avoid exactly that.

## The Setting

`STAR_PRIORITY` (section `stars`, live, on the Run page under Follow
star floors as "Which star floor first"): an ordered list of tags, each used at most
once. The dashboard shows it as numbered chips with names and icons
(`TAG_DETAILS`); "Add" opens a sheet where several are picked in order. The group
"Meta" below is called "By rule" there.

| Group | Tags | Kind | Matches / ranks |
| --- | --- | --- | --- |
| Meta | `target_veins` | filter | floors of the vein zone a waiting build target is short of (was `auto`); matches nothing when no target is short |
| Meta | `cheapest` | order | the star whose next level costs the fewest stars (`game/star_costs.py`, level from the stats export) |
| Meta | `most_left` | order | the star with the most levels still to gain (cap minus level) |
| Meta | `least_level` | order | the star at the lowest level |
| Meta | `deepest` | order | the deepest floor |
| Meta | `shallowest` | order | the shallowest floor |
| Vein zones | `stone` ... `neon` (all 16 of `game/zones.py`) | filter | floors of that zone |
| Stars | `aries` ... `draco` (all of `features/zodiac.py` `SIGNS`) | filter | floors whose glyph reads as that sign |
| Worlds | `w1`, `w2`, `w3` | filter | floors 1-42, 43-72, 73-102 |

## The Rule

Start with the usable star floors (the last panel read, up to
`veins_unlocked_to`). Then:

1. Drop floors with a bomb recharge penalty (`STAR_AVOID_BOMB_PENALTY`). None
   left: no star floor.
2. Drop floors whose star is at its level cap. None left: no star floor, unless
   `STAR_CHASE_MAXED` allows the maxed ones, and then the rule goes on among
   them. A star named in the list is **not** exempt: a maxed star is skipped
   like any other (this is a change, `STAR_SIGN` was chased past its cap).
   The cap is the base cap plus the bought "Star Level Caps", or the higher
   cap the star's row on the Stars page showed (`zodiac.note_cap`, kept in
   `temp/star_caps.json`): other sources raise single stars, and until the
   bot has read such a row it takes the star for maxed (2026-12-31: Aries
   24/28 and Gemini 22/28 were skipped with a calculated cap of 22). The
   workflow "Star Levels" reads the whole page every 30 minutes for this
   (`caps_read_s`).
3. Walk the list in order. Each tag narrows the floors that are still in:
   - a **filter** keeps the floors that match it. When none of the remaining
     floors match, the tag is skipped and the floors stay as they are.
   - an **order** keeps the floors that are best by its key (several when they
     tie). A floor that cannot be ranked (unread glyph, no level in the export,
     no known cost) is dropped when at least one floor can be ranked; when none
     can, the tag is skipped.
4. `deepest` is always the last entry, written or not: the deepest floor still
   in is the answer.

So an earlier tag decides, and a later tag only chooses among the floors the
earlier ones left. Examples:

| List | Reads as |
| --- | --- |
| (empty) or `deepest` | the deepest star floor |
| `cheapest` | the star with the cheapest next level; the deepest floor on a tie |
| `roman`, `w2`, `w1` | a Roman floor; else a World 2 floor; else a World 1 floor; the deepest of them each time |
| `w1`, `cheapest` | World 1 floors only when there is one, and among them the cheapest star |
| `orion`, `hercules`, `cheapest` | Orion while it has levels left, then Hercules, then whichever is cheapest |
| `valley`, `stone` | was `valley+stone` |
| `target_veins` | was `auto`: the zone a waiting target is short of, else the deepest |

An order tag ends the choice unless floors tie on it, so a filter after an
order only breaks ties. Put filters first.

The strategy field `floor_mode` = `platinize` still overrides the list, with
`stone`, `shallowest` (the lowest Stone floor, as before). One difference: with
no Stone star floor the zone is skipped and `shallowest` still applies, so the
shallowest star floor is picked where the deepest was. The same holds for a
saved `stone_lowest`.

## Removed

- `STAR_PREFER_ZONE` choices `stone_lowest`, `stone_2_7`, `virtual+cloud`,
  `valley+stone`, `roman_or_w2w1`, and the floor band table
  `floors.STAR_FLOOR_TIERS`.
- `STAR_SIGN` and `zodiac.wanted()`.
- The exemption of the chosen sign in `zodiac.maxed_signs()`.

## Migration

A saved `STAR_PREFER_ZONE` / `STAR_SIGN` becomes `STAR_PRIORITY` on load
(`config/settings_migration.py`, `star_priority_from_legacy`), unless
`STAR_PRIORITY` is already saved. The sign, when one was set, comes first. An
old value that is not a tag today is left out.

| Old zone | New tags |
| --- | --- |
| `auto` | `target_veins` |
| `deepest`, `most_left`, `least_level`, one zone | the same name |
| `virtual+cloud` | `cloud`, `virtual` |
| `valley+stone` | `valley`, `stone` |
| `stone_lowest` | `stone`, `shallowest` |
| `stone_2_7`, `stone_2_6` | `stone` (floors 1-8, not 2-7) |
| `roman_or_w2w1` | `neon`, `warfront`, `industrial`, `roman`, `jungle`, `valley`, `beach`, `deepsea`, `w1` (the same floors in the same order) |

## Where

| What | File |
| --- | --- |
| The rule (pure) | `features/star_priority.py` `choose` |
| Live inputs, penalty and maxed filters | `features/floors.py` `pick_sign`, `star_priority` |
| Setting, tags and groups | `config/registry.py` `STAR_PRIORITY`, `STAR_TAG_GROUPS`, `TAG_DETAILS`; kind `tags` |
| Validation | `config/validation.py` `tags` |
| Migration | `config/settings_migration.py` |
| Chip list widget | `web/static/js/dashboard-tags.js` (Run page and Settings page) |
| Tests | `tests/test_star_priority.py`, `tests/test_dashboard_tags.cjs` |

A newly discovered star is unread until it is added (2026-12-31, Draco): its
floor reads "?", a sign tag cannot name it and an order drops it while another
star can be ranked, so `cheapest` never goes to it. `tests/test_zodiac.py`
`test_every_sign_is_labelled_priced_capped_and_selectable` lists what a star
needs.

Adding a star or a vein zone: add its tag to `STAR_TAG_GROUPS`;
`tests/test_star_priority.py` fails while the registry and
`zodiac.SIGNS` / `zones.ZONE_ORDER` disagree.
