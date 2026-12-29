"""Which click rule keeps the rock sets in step with the auto-fire Plenty?

A model, no device (docs/TRANSMUTE_REACT_PLAN.md). Milliseconds. Measured: P (auto-fire
period), R (last death to the next set), LIFE (a set's life without clicks). Not measured:
`touch`, from a DOWN to its effect on screen, the same for the Fire tap and a click.
The results are upper bounds: only the disturbances named here are in the model.
"""
import random

FLOORS = {"84/87 (2.31x)": (541, 430, 183), "89-92 (1.73x)": (722, 575, 234), "Worlds 1/2 (3.3x)": (379, 303, 127)}
SEEN = 4            # a frame reaches the bot this long after it was drawn
SEND = 9            # frame to DOWN (crosshair mode: median 8-11)
FRAME = 16.7
WAIT = 0.3          # share of a second / speed that a tagged set waits for Plenty at most


def run(floor, rule, predict, touch, disturb=0.0, n=8000, seed=3):
    """rule: off | tag (click at the tag) | both (after the tag and Plenty). predict: send the
    first tap for the expected refill. Returns sets a minute and the shares of sets with the
    tag, Plenty, both, and the tag before Plenty."""
    period, refill, life = FLOORS[floor]
    rnd = random.Random(seed)
    now, died, count = 0.0, None, [0, 0, 0, 0]
    wait = WAIT * refill                       # refill is 1.0 s / speed
    for _ in range(n):
        late = 20 if rnd.random() < .05 else 0
        tag = now + SEEN + SEND + late + touch + rnd.gauss(0, 6)
        if predict and died is not None:
            aimed = died + refill + 15 + late + rnd.gauss(0, 8)
            if aimed >= now:                   # an early tap marks nothing; the tap on sight follows
                tag = min(tag, aimed)
        plenty = (now // period + 1) * period
        end = now + life
        if rule != "off":
            start = max(tag, plenty) if rule == "both" and plenty - now < wait else tag
            end = min(end, start + FRAME / 2 + SEEN + SEND + touch)
        if rnd.random() < disturb:
            end = now + rnd.uniform(40, life)
        tagged, hit = tag < end, plenty < end
        for i, yes in enumerate((tagged, hit, tagged and hit, tagged and hit and tag < plenty)):
            count[i] += yes
        died, now = end, end + refill + rnd.gauss(0, 6)
    return [60000 * n / now] + [c / n for c in count]


def main():
    for floor in FLOORS:
        print(f"\n{floor}\n  clicks  first tap  touch  disturbed | sets/min   tag  Plenty  both  tag first")
        for rule, predict, touches in (("off", False, (40,)), ("tag", False, (40,)),
                                       ("both", False, (35, 45, 55, 65)), ("both", True, (35, 45, 55, 65, 80))):
            for touch in touches:
                for disturb in (0.0, 0.02):
                    a = run(floor, rule, predict, touch, disturb)
                    print(f"  {rule:6}  {'predicted' if predict else 'on sight ':9}  {touch:5}  {disturb:9.0%} | {a[0]:8.0f} "
                          + " ".join(f"{x:6.0%}" for x in a[1:]))


if __name__ == "__main__":
    main()
