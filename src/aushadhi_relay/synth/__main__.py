"""CLI: `python -m aushadhi_relay.synth {list,seed,truth}`."""

from __future__ import annotations

import argparse
import sys
from datetime import timedelta

from aushadhi_relay.config import get_settings
from aushadhi_relay.db.repository import InventoryRepository
from aushadhi_relay.db.session import make_engine, session_scope
from aushadhi_relay.synth import (
    ALL_SCENARIO_IDS,
    WorldConfig,
    build_baseline_world,
    build_scenario,
    reset_tables,
    seed_world,
)


def is_production() -> bool:
    return get_settings().environment == "production"


def reset_allowed(args: argparse.Namespace) -> bool:
    """A reset is fine outside production; in production only on purpose, in demo mode (D-065)."""
    if not is_production():
        return True
    return bool(args.demo_reset) and get_settings().demo_mode


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="aushadhi_relay.synth", description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list", help="list scenarios")
    for name in ("seed", "truth"):
        p = sub.add_parser(
            name, help="seed the database" if name == "seed" else "print ground truth"
        )
        p.add_argument("--seed", type=int, default=42)
        p.add_argument(
            "--scenario", choices=ALL_SCENARIO_IDS, default=None, required=(name == "truth")
        )
        if name == "seed":
            p.add_argument("--reset", action="store_true", help="delete existing data first")
            p.add_argument(
                "--if-empty",
                action="store_true",
                help="do nothing if the database already has facilities (safe to repeat)",
            )
            p.add_argument(
                "--demo-reset",
                action="store_true",
                help="allow --reset in production, but only when DEMO_MODE is true (D-065)",
            )
            p.add_argument("--database-url", default=None)
            p.add_argument(
                "--year-week",
                type=int,
                default=None,
                help="load week N (1-52) of the simulated district-year (D-059)",
            )
            p.add_argument(
                "--demo-cases",
                type=int,
                default=0,
                help="with --year-week: also open this many cases from the worst shortages and "
                "walk some of them forward, so the inbox has work in every stage",
            )
    args = parser.parse_args(argv)

    if args.cmd == "list":
        for sid in ALL_SCENARIO_IDS:
            t = build_scenario(sid).truth
            print(f"{sid:26} {t.name}")
        return 0

    config = WorldConfig(seed=args.seed)
    if args.cmd == "seed" and args.reset and (args.if_empty or not reset_allowed(args)):
        print("refusing: --reset deletes data and is not allowed here", file=sys.stderr)
        return 2
    if args.cmd == "truth":
        print(build_scenario(args.scenario, config).truth.model_dump_json(indent=2))
        return 0

    hint = ""
    if args.cmd == "seed" and args.year_week is not None:
        from aushadhi_relay.synth.year import YearConfig, simulate_year

        weeks = YearConfig().days // 7
        if not 1 <= args.year_week <= weeks:
            print(f"--year-week must be 1..{weeks}", file=sys.stderr)
            return 2
        run = simulate_year(YearConfig(seed=args.seed))
        days = sorted(run.snapshots)
        day = days[args.year_week - 1]
        world = run.snapshots[day]
        soon = [
            e
            for e in run.episodes
            if e.stockout and day - timedelta(days=7) <= e.start <= day + timedelta(days=14)
        ]
        hint = (
            f"\nthis is {day} (week {args.year_week}). Start the API with "
            f"SIMULATED_NOW={world.now.isoformat()}\n"
            f"stock-outs starting within a week either side of it ({len(soon)}), worst first:\n"
            + "\n".join(
                f"  {e.facility_id} / {e.medicine_id}  starts {e.start}  "
                f"{e.unmet_units} units unmet  "
                f"true cause: {e.cause.value}"
                for e in sorted(soon, key=lambda e: -e.unmet_units)[:8]
            )
        )
    else:
        world = (
            build_scenario(args.scenario, config).world
            if args.scenario
            else build_baseline_world(config)
        )
    with session_scope(make_engine(args.database_url)) as session:
        if args.if_empty and InventoryRepository(session).list_facilities():
            print("database already has data; nothing to do")
            return 0
        if args.reset:
            reset_tables(session)
        seed_world(session, world)
        if args.cmd == "seed" and args.year_week is not None and args.demo_cases:
            from aushadhi_relay.policy import load_policy
            from aushadhi_relay.synth.demo import seed_demo_cases

            session.flush()
            result = seed_demo_cases(session, run, day, load_policy(), world.now, args.demo_cases)
            hint += (
                f"\nopened {len(result.cases)} demo cases: "
                + ", ".join(sorted({c.state.value for c in result.cases}))
                + f"\nset SIMULATED_NOW={result.now.isoformat()}"
            )
    label = args.scenario or ("district-year" if hint else "baseline")
    print(
        f"seeded {label}: {len(world.facilities)} facilities, {len(world.medicines)} medicines, "
        f"{len(world.stock)} stock readings, {len(world.consumption)} consumption records, "
        f"{len(world.procurement)} orders (simulated)" + hint
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
