### Dashboard redesign: design, mockup and plan (branch thin-wombat)

**Problem.** The owner asked for a dashboard that is easier to use and more polished,
and whether a UI library would help. Measured at phone size: eight tabs do not fit,
most text is under 12 px, and target rows hide balances the bot already knows.

**Change.** Documentation only: [../DASHBOARD_REDESIGN.md](../DASHBOARD_REDESIGN.md) (owner
decisions, design, six PRs) and a clickable mockup,
[../mockups/dashboard-redesign.html](../mockups/dashboard-redesign.html). No component library; Preact
with htm, without a build step, starts with the Targets view.

**Verified.** Mockup at 390 and 1440 px: no overflow, every icon loads. The
Preact file was tried in Chrome (focus and buttons survive a redraw, typed text does
not without a draft) and in Node's `vm`.

**Not verified.** Nothing is built. Whether one page screenshot shows the costs of
several listed targets is an assumption to check on saved crops.
