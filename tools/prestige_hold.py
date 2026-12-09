"""Exp hold model (owner 2026-12-09 21:40), offline, read-only: PP/h by prestige level
once the run "arrives" (hold floor 54, Exp Gain bought, Exp Bomb firing), for an
Exp stock at arrival. Inputs measured on the 2026-12-09 level-162 run
(docs/DEVELOPMENT_NOTES.md "Prestige buffer"): XP/min 88e12 (Exp Gain 24) then
118e12 (~33), ~7x less without the Exp Bomb; Exp regen 13.5/min, battery/D20
rotation ~11/min, burn 85.5/min while firing. Cumulative XP to leave level L is
250 x 1.2^L; PP grows 1.084^L. Edit the defaults in sim() for what-if runs.

Usage: python tools/prestige_hold.py
"""
import math
LN12, PPG = math.log(1.2), 1.084
def lvl(X): return math.log(X/250)/LN12          # fractional level from cumulative XP (need(L)=250*1.2^L)
def sim(Ta=54.0, Xa=70e12, S=1823, R_eg24=88e12, R_full=118e12, eg_up_min=12, nobomb_div=7.0,
        regen=13.5, chain=11.0, burn=85.5, overhead=1.5, dt=0.05, tmax=200, carry_cap=None):
    t, X, s = 0.0, Xa, S
    out=[]; bombs_out=None
    while t < tmax:
        R = R_eg24 if t < eg_up_min else R_full
        firing = s >= 1
        if not firing:
            R /= nobomb_div
            if bombs_out is None: bombs_out=(t, lvl(X))
        s += (regen + chain - (burn if firing else 0))*dt
        X += R*dt; t += dt
        out.append((t, lvl(X), s))
    return out, bombs_out
def pph(L, T): return PPG**L/(T)*60
ref = pph(162, 73.6+1.5)
def table(name, **kw):
    out, bo = sim(**kw)
    Ta=kw.get('Ta',54.0); oh=1.5
    best=max(out, key=lambda r: pph(math.floor(r[1]), Ta+r[0]+oh))
    rows=[]
    for L in range(158,182,2):
        r=next((r for r in out if r[1]>=L), None)
        if r: rows.append(f"L{L}:{Ta+r[0]:.0f}m x{pph(L,Ta+r[0]+oh)/ref:.2f}{'*' if r[2]<1 else ''}")
    print(f"{name}\n  bombs out: {'never' if not bo else f'+{bo[0]:.0f} min hold at L{bo[1]:.1f}'};"
          f" best L{math.floor(best[1])} at {Ta+best[0]:.0f} min (x{pph(math.floor(best[1]),Ta+best[0]+oh)/ref:.2f} vs the 162 run)")
    print("  "+"  ".join(rows))
print("PP/h relative to the 162 run (162 at 73.6 min); * = Exp Bomb already out\n")
for S in (1000, 1460, 1823, 2500, 3500, 99999):
    table(f"arrive 54 min, Exp stock {S}", Ta=54.0, S=S)
print()
for S in (1000, 1460, 1823, 2500, 99999):
    table(f"arrive 42 min (Exp Gain bought right after floor 50), stock {S}", Ta=42.0, Xa=30e12, S=S)
