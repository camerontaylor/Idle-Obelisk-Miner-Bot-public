### The Upgrade Pickaxe follows its bar when the cost changes (fix/pickaxe-bar-change)

**Problem.** Bought to 124/171 at 20:49, the bot went on farming Rationium on
floor 96 while the row cost Vaporium. The first frame after the buy still
flashed, so the icon read was ambiguous (Vaporium 485, runner-up 585) and
rejected. The amount of level 124 was stored all the same, and the check from
the data paired it with the bar read at level 123, so the page stayed closed
(for up to 30 minutes). `farm_floor` 96 would also have kept the miner on a
floor without Vaporium.

**Change.** `features/targets.py`: the data check and `_claims` use a stored
pickaxe amount only with a bar read at the same level, otherwise the page is
opened again. `_bar_floor`: a pinned `farm_floor` counts only while one of the
missing bars drops there, or while the ore map knows none of them.

**Local configuration.** `config/build_targets.json`: `farm_floor` 96 removed
from `upgrade_pickaxe` (2027-01-01 21:11).

**Verified.** Unit tests. The settled row reads as Vaporium (439, runner-up 916)
on the owner's screenshot. The sprites of Vaporium, Palmite, Ransomite and
MVPD-1988 are told apart.

**Unverified.** Which bar the row costs after MVPD-1988, if it gets that far
before level 171.
