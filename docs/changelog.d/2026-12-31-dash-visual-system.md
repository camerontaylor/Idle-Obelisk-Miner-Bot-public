### Dashboard visual system (feat/dash-2-visual)

**Problem.** The dashboard had almost 40 font sizes, more than ten corner radii and
colours with several meanings (orange was Run, paused, restart and ordinary log
lines), partly in inline styles in the template and the scripts.

**Change.** PR 2 of [../DASHBOARD_REDESIGN.md](../DASHBOARD_REDESIGN.md). Tokens and shared
classes in `dashboard.css` (listed at its top), Lucide icons in
`dashboard-icons.js`, a bottom sheet helper in `dashboard-sheet.js` (no page uses
it yet). The styles the workflow editor injected from scripts moved into the
stylesheet. Places, order and API calls are the same. Visible differences:

- Pause is filled amber, Resume filled green.
- A running workflow is green and a queued one amber (they were orange and green);
  the Run button is blue. Ordinary log lines have no colour, failures stay red.
- Cards open with a chevron instead of + and -.
- The step controls of the workflow editor are 40 x 44 px on a phone, on a line of
  their own when they do not fit. Its long selects no longer run off the right
  edge at 390 px, and the template picker opens inside the screen.
- A setting's key breaks after an underscore instead of inside a word.

A deploy needs a bot restart: the template names two new scripts.

**Verified.** `node --test tests/*.cjs`; `tests.test_dashboard_security`. All eight
views and the workflow editor, closed and opened, compared before and after in
`tools/dashboard_preview.py` with a replay of the live state at 390 and 1440 px,
also paused, pausing, with toasts, unsaved edits, log filters and an open sheet; no
horizontal overflow.

**Not verified.** A real phone (Safari on iOS, notch insets), the notice inbox with
real notices, and the incident viewer with a loaded bundle.
