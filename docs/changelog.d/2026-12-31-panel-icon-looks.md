### Resource panel: both looks of an icon, and fast delves (feat/panel-icon-shift)

- Owner 2026-12-31: "Ensure the 1px shift is tolerated. [...] if it requires two checks at 1s gap then
  fast delve doesn't work."
- Problem 1: the game draws a panel icon in one of two looks, with some of the art's pixel rows one
  screen pixel higher or lower. The looks were 22 to 38 apart, so the second one of almost every
  resource read as unknown until somebody labelled it.
- Change: `IconSet.match` lets each pixel match its vertical neighbour, both ways round, for the eight
  nearest icons. The 25 icons saved in two looks went to 0.0; different icons stay at 21.7 or more
  (Mithril and Runite bar), so `ICON_MATCH_MAX` went from 22 to 15. Shifting the whole icon by a pixel was
  measured too and left up to 21.6. A second look needs no label any more.
- Problem 2: a total and an unknown icon needed two reads a second or more apart, the icon also in the
  same row. On a fast delve a row is gone or has moved by then.
- Change: while something waits for its second read, the next frame (~0.43 s) is read too, at most one
  extra read per interval and not logged. An icon may have moved to another row. A total also counts
  on its first read when it is within a factor of 2 of the recorded balance.
- Verified: unit tests; the second look of the Angelite bar, saved by the live bot at 16:22:58 after
  the library was made, matches `bar_white_blue` at 0.0. Five rows take about 13 ms to read.
- Not verified: a fast delve with this code (not deployed). A resource that shows for a single frame and
  is far from its recorded balance is still not recorded.
