import argparse
import json
import sys
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(
        description="PCGuvnah • local workstation controller"
    )
    commands = parser.add_subparsers(dest="command")
    bench = commands.add_parser("compare", help="Run paired vector search batches")
    bench.add_argument("--pairs", type=int, default=8)
    plan = commands.add_parser(
        "plan", help="Preview or schedule a trusted list of commands"
    )
    plan.add_argument("path", type=Path)
    plan.add_argument(
        "--apply",
        action="store_true",
        help="Execute commands with your user privileges",
    )
    plan.add_argument(
        "--learn", action="store_true", help="Use local category peak estimates"
    )
    plan.add_argument("--mode", choices=["interactive", "batch"], default="interactive")
    commands.add_parser("mcp", help="Serve stdio capacity and leases")
    commands.add_parser("status", help="Print aggregate resource numbers")
    args = parser.parse_args()
    if args.command == "compare":
        from .benchmark import compare

        print(
            json.dumps(
                compare(
                    args.pairs, report=lambda s: print(s, file=sys.stderr, flush=True)
                )
            )
        )
    elif args.command == "plan":
        from .plans import execute

        execute(args.path, args.apply, args.mode, args.learn)
    elif args.command == "mcp":
        from .agent import serve

        serve()
    elif args.command == "status":
        import time
        from .telemetry import snapshot

        snapshot(False)
        time.sleep(0.3)
        print(json.dumps(snapshot()))
    else:
        from .dashboard import dashboard

        dashboard()


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, ValueError, TypeError, OSError, ImportError) as error:
        sys.exit(str(error))
