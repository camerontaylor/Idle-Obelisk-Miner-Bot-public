### The instant crosshair mode finishes when the banked seconds are spent (`feat/crosshairs-bank-empty`)

Owner 2026-12-31: "have that automatically finish when the 'Banked seconds'
message is no longer present. (So it can be left running until done.)"

- **Problem.** `arch_crosshairs_fast` ended only on its 15 minutes, a pause or
  leaving the Digsite. A small bank left the bot parked with every workflow
  waiting; a large one (495e3 was seen) was cut off.
- **Change.** The mode ends, back on the mine, when the "Banked Seconds:" label
  was there and has been gone for 3 s on frames that prove the Digsite. Reward
  toasts cover the label for under 0.9 s and do not end it. The 15 minutes now
  count from the last drop of the banked number (read every 5 s), so they only
  end a run in which nothing is being spent. A Digsite that never showed a bank
  behaves as before. The basic (slice) mode is unchanged.
- **Verified.** The label template against 1,653 saved Digsite frames; tests with
  a scripted 60 fps stream (`BankTests`).
- **Not verified.** In game: the end of a real bank. No frame of an empty bank is
  saved; that the label goes away at zero is the owner's statement.
