### Activity, Settings and More (feat/dash-6-activity-more, PR 6 of DASHBOARD_REDESIGN.md)

- Problem: workflow rows showed raw conditions, settings were listed by key, the report by ids with German
  number formats in some browsers, and More was a pile of diagnostics cards.
- Workflows: lists On, Off and On demand in plain words, a sheet per row. Switched rows stay in place.
- Log: "What it did" first, the raw log with its filters behind a button. It has the latest result per workflow.
- Report: names instead of target ids, English numbers everywhere, Reset statistics under "Start over".
  Fixed: the report read "Bomb of Plenty" as "Bomb".
- Settings: a plain name per setting (`config/setting_names.py`), the key in its detail, only "needs a
  restart" is marked. Keys, values and saving are unchanged.
- More: a short list with four resources on top. Notices, Workflow editor and Diagnostics are views of their own.
- Resources: smaller tiles; on a phone only the newest world of ores is open.
- `/api/state` workflows carry `summary` and `/api/report` has `targets.names`: the bot needs a restart on deploy.
- Removed: the Gem and Actions buttons of the statistics card, dead styles and ids of the old layout.
- Verified: all JavaScript tests, named Python tests, real touch events in the preview at 360, 390 and 844 px and
  the mouse at 1440 px (switches, Run now, sheets, a held finger, log filter, settings save and discard, notices,
  links and back), no overflow at 360, 390, 768 and 1440 px, the incident viewer with a loaded bundle.
- Not verified: a real phone (Safari) and the live bot.
