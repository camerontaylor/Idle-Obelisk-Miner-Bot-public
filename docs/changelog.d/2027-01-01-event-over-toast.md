### Event over dialog: a reward toast over the title no longer hides it (rooster)

- Follow-up to the 2027-01-01 guard: in the 15:00-16:00 AEDT hour it missed twice (15:29 and
  15:40): the visit clicked the dialog's six slots 36 times in 6 rounds and logged 6 dud warnings
  each. The frame the bot saved on those dud rounds (eventdud_20270101_152930_0.png) still matches
  the title at 1.00, so the arrival frame was not the frame that was clicked. The 10:00:08 frame
  shows why: the game draws a reward toast ("+5.0e2% Star SpawnRate") over the dialog title, so the
  title match fails while the toast is up; the message lines below it stay clear (they score 1.00
  under the toast). A second cause is an arrival frame taken before the dialog is drawn.
- Change (`features/event_collect.py`):
  - `EVENT_OVER_MSG_TPL` (`images/workflows/event/event_over_msg_tpl.png`, cut from the 15:29:30
    frame, ROI (150, 740, 760, 900) so both field layouts are covered). `event_over()` now matches
    the title OR the message; other event frames score <= 0.20 on the message template.
  - `_click_visit` re-checks `event_over()` at the top of every round on the frame it already has
    and stops the visit (with the rate-limited line) if the dialog has appeared since arrival.
- Verified: `tests.test_autoplay` `EventOverDialogTest` grows to 6 cases (the toast frame fails the
  title match and passes `event_over`; a dialog that appears after arrival stops the clicks after
  the first round) with the new fixture `tests/data/event/event_over_toast.png`. Not yet seen live:
  the next visits while the event stays over.
