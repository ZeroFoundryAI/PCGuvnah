import argparse
import json
import sys
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(
        description="PCGuvnah • Active resource switcher for Windows with optional AI backup from Codex"
    )
    commands = parser.add_subparsers(dest="command")
    auto = commands.add_parser(
        "auto", help="Manage automatic regulation for this Windows user session"
    )
    auto.add_argument(
        "mode", choices=("codex", "local", "off", "status"), nargs="?", default="status"
    )
    commands.add_parser("widget", help="Show the desktop widget")
    focus = commands.add_parser(
        "focus", help="Select a local window owner or worker until it exits"
    )
    focus.add_argument("task", help="Process ID or follow")
    game = commands.add_parser(
        "game", help="Recognize a window as a game without pinning it"
    )
    game.add_argument("task", help="Window process ID or auto")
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
    ask = commands.add_parser(
        "advise",
        help="Ask Codex via ChatGPT about an aggregate snapshot and job estimates",
    )
    ask.add_argument("--threads", type=int, default=2)
    ask.add_argument("--ram", type=int, default=1024, help="RAM in MiB")
    ask.add_argument("--vram", type=int, default=0, help="VRAM in MiB")
    args = parser.parse_args()
    if args.command == "auto":
        from .auto import configure, preference
        from .signals import live

        if args.mode != "status":
            import time

            configure(args.mode)
            for _ in range(80):
                signal = live()
                if (args.mode == "off" and not signal) or signal.get(
                    "mode"
                ) == args.mode:
                    break
                time.sleep(0.1)
            else:
                raise RuntimeError(
                    "Controller did not acknowledge the mode change. Check auto status."
                )
        print(json.dumps(dict(preference=preference(), controller=live())))
    elif args.command == "game":
        from .target import choose_game

        choose_game(0 if args.task == "auto" else int(args.task))
        print("Game detection updated. Priority follows the active window.")
    elif args.command == "focus":
        from .target import choose

        choose(0 if args.task == "follow" else int(args.task))
        print("Selection sent. Check the widget for the live result.")
    elif args.command == "widget":
        from .widget import show
        from .auto import resume

        resume()
        show()
    elif args.command == "compare":
        from .benchmark import compare

        print(
            json.dumps(
                compare(
                    args.pairs, report=lambda s: print(s, file=sys.stderr, flush=True)
                )
            )
        )
    elif args.command == "advise":
        from .advisor import MODEL, advise
        from .policy import Need, Policy
        from .telemetry import snapshot

        need = Need(args.threads, args.ram, args.vram)
        policy = Policy()
        state = snapshot(interval=0.3)
        policy.observe(state)
        reason = policy.hold(state, need)
        print("HOLD / " + reason if reason else "FITS", flush=True)
        print(MODEL, advise(state, need, reason, policy))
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
