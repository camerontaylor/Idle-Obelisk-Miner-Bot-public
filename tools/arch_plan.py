#!/usr/bin/env python3
"""Read and write the Archaeology plan, and have the bot enact it
(config/arch_plan.py, docs/ARCH_PLAN.md).

This is the agent's and the owner's hand on the plan: it talks to the running
bot over /api/arch/plan, so the bot reloads nothing and no file is edited
behind its back.

  uv run python tools/arch_plan.py show
  uv run python tools/arch_plan.py set --split 18/8/1/0/23 \
      --buy 22:8:epic:68 --buy 29:3:legendary:33 --buy 36:20:mythic:38 --enable
  uv run python tools/arch_plan.py set --clear-buys --disable
  uv run python tools/arch_plan.py run [--wait 300]
  uv run python tools/arch_plan.py status

A buy is `row:level[:currency:amount[:from_level]]`. The cost is what the
row's next levels are expected to take altogether; it is only used to work
out when the fragments will have accrued, never to decide what to pay.
`from_level` is the level that total was costed from - give it when you know
it, because a part-bought ladder otherwise leaves every remaining level
priced too high. Gem rows need
--allow-gems, which is the authorisation to spend a currency the rest of the
bot uses too.
"""
import argparse
import json
import sys
import time
import urllib.error
import urllib.request

DEFAULT_BASE_URL = "http://127.0.0.1:6001"
STAT_KEYS = ("Str", "Agi", "Per", "Int", "Luck")


def _request(url, method="GET", body=None, timeout=20):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode() or "{}")
    except urllib.error.HTTPError as exc:
        text = exc.read().decode(errors="replace")
        try:
            return json.loads(text)
        except ValueError:
            raise SystemExit(f"{method} {url}: HTTP {exc.code} {text[:200]}")
    except urllib.error.URLError as exc:
        raise SystemExit(f"{method} {url}: {exc.reason} (is the bot running?)")


def _check(answer):
    if not answer.get("ok"):
        raise SystemExit("error: " + str(answer.get("error") or answer))
    return answer


def parse_split(text):
    parts = text.replace("/", " ").split()
    if len(parts) != len(STAT_KEYS):
        raise SystemExit(f"--split: expected five numbers Str/Agi/Per/Int/Luck, got {text!r}")
    try:
        return {k: int(v) for k, v in zip(STAT_KEYS, parts)}
    except ValueError:
        raise SystemExit(f"--split: expected whole numbers, got {text!r}")


def parse_buy(text):
    parts = text.split(":")
    if len(parts) not in (2, 4, 5):
        raise SystemExit("--buy: expected row:level, row:level:currency:amount or "
                         f"row:level:currency:amount:from_level, got {text!r}")
    try:
        buy = {"row": int(parts[0]), "level": int(parts[1])}
        if len(parts) >= 4:
            buy["cost"] = {"currency": parts[2], "amount": float(parts[3])}
        if len(parts) == 5:
            # The level the amount was costed from. Give it whenever you know
            # it: without it, a run that buys only part of the ladder leaves
            # the plan over-pricing every level that is left, because `amount`
            # still covers levels that are already bought.
            buy["cost"]["from_level"] = int(parts[4])
    except ValueError:
        raise SystemExit(f"--buy: expected numbers, got {text!r}")
    return buy


def show(state, verbose=True):
    plan = state["plan"]
    print(f"plan: {'ON' if plan['enabled'] else 'off'}"
          + (" (dry run)" if plan["dry_run"] else "")
          + (", gems authorised" if plan["allow_gems"] else "")
          + f"  revision {state['revision']}")
    print(f"split: {plan['split'] or 'left alone'}")
    for buy in plan["buys"]:
        cost = buy.get("cost")
        print(f"  row {buy['row']:>3} -> level {buy['level']}"
              + (f"  ({cost['amount']:g} {cost['currency']}"
                 + (f" from {cost['from_level']}" if cost.get("from_level") is not None else "")
                 + ")" if cost else "")
              + (f"  {buy['note']}" if buy.get("note") else ""))
    if not plan["buys"]:
        print("  (no buys)")
    print(f"due: {state['due']} - {state['due_reason']}")
    if state.get("error"):
        print(f"FILE NOT IN USE: {state['error']}")
    if verbose and state.get("last_read"):
        read = state["last_read"]
        print(f"last read {read.get('read_at')}: level {read.get('arch_level')}, "
              f"stage {read.get('highest_stage')}, split {read.get('split')}, "
              f"fragments {read.get('fragments')}")
    if verbose and state.get("last_apply"):
        last = state["last_apply"]
        bought = sum(b.get("bought", 0) for b in last.get("buys") or [])
        print(f"last apply {last.get('at')}: {bought} level(s) bought, "
              f"stats {(last.get('split') or {}).get('after')}, ended on {last.get('ended_on')}")
        for rec in last.get("buys") or []:
            if rec.get("stopped") or rec.get("bought"):
                print(f"  row {rec['row']}: +{rec.get('bought', 0)} ({rec.get('stopped') or 'done'})")
        for failure in last.get("failed") or []:
            print(f"  ! {failure}")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base-url", default=DEFAULT_BASE_URL)
    sub = ap.add_subparsers(dest="command", required=True)
    sub.add_parser("show", help="the plan, when it is next due, the last read and the last run")
    sub.add_parser("status", help="the last run only")

    st = sub.add_parser("set", help="change the plan")
    st.add_argument("--split", help="Str/Agi/Per/Int/Luck, e.g. 18/8/1/0/23; `none` leaves stats alone")
    st.add_argument("--buy", action="append", default=[],
                    help="row:level[:currency:amount]; repeatable, replaces the list")
    st.add_argument("--clear-buys", action="store_true")
    st.add_argument("--enable", action="store_true")
    st.add_argument("--disable", action="store_true")
    st.add_argument("--allow-gems", action="store_true")
    st.add_argument("--no-gems", action="store_true")
    st.add_argument("--dry-run", action="store_true")
    st.add_argument("--no-dry-run", action="store_true")
    st.add_argument("--max-buys", type=int)
    st.add_argument("--min-interval-s", type=int)
    st.add_argument("--max-interval-s", type=int)
    st.add_argument("--note")

    rn = sub.add_parser("run", help="have the bot enact the plan now")
    rn.add_argument("--wait", type=float, default=300.0, help="seconds to wait for the result (0 = don't)")

    args = ap.parse_args(argv)
    url = args.base_url.rstrip("/")

    if args.command in ("show", "status"):
        state = _check(_request(f"{url}/api/arch/plan"))
        show(state, verbose=True)
        return 0

    if args.command == "set":
        changes = {}
        if args.split is not None:
            changes["split"] = None if args.split.lower() in ("none", "off", "-") else parse_split(args.split)
        if args.clear_buys:
            changes["buys"] = []
        if args.buy:
            changes["buys"] = [parse_buy(b) for b in args.buy]
        for flag, key, value in (("enable", "enabled", True), ("disable", "enabled", False),
                                 ("allow_gems", "allow_gems", True), ("no_gems", "allow_gems", False),
                                 ("dry_run", "dry_run", True), ("no_dry_run", "dry_run", False)):
            if getattr(args, flag):
                changes[key] = value
        for flag, key in (("max_buys", "max_buys_per_run"), ("min_interval_s", "min_interval_s"),
                          ("max_interval_s", "max_interval_s"), ("note", "note")):
            if getattr(args, flag) is not None:
                changes[key] = getattr(args, flag)
        if not changes:
            raise SystemExit("set: nothing to change")
        state = _check(_request(f"{url}/api/arch/plan", "PATCH", changes))
        show(state, verbose=False)
        return 0

    # run
    before = _check(_request(f"{url}/api/arch/plan")).get("last_apply") or {}
    answer = _request(f"{url}/api/command", "POST", {"cmd": "wf_run:arch_apply"})
    print(f"queued wf_run:arch_apply ({answer})")
    if args.wait <= 0:
        return 0
    deadline = time.time() + args.wait
    while time.time() < deadline:
        time.sleep(5)
        state = _check(_request(f"{url}/api/arch/plan"))
        last = state.get("last_apply") or {}
        if last and last.get("at") != before.get("at"):
            show(state, verbose=True)
            # An agent reads the exit status: a run that recorded problems is
            # not a success (review of PR #157).
            return 1 if last.get("failed") else 0
    print(f"no new result within {args.wait:g}s; the run may still be queued (the bot may be paused)")
    return 1


if __name__ == "__main__":
    sys.exit(main())
