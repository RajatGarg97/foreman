import sys


def print_help():
    print("""journeyman — route implementation tasks to a local or economical model

Usage:
  journeyman worker  --task SPEC --out FILE [options]   Run the worker
  journeyman setup   [options]                          Configure backends
  journeyman detect  [--list]                           Show detected backend
  journeyman stats   [options]                          Show usage statistics

Run 'journeyman <command> --help' for details on a specific command.
""")

def main() -> int:
    args = sys.argv[1:]
    if not args:
        print_help()
        return 2

    command = args[0]
    sub_args = args[1:]

    if command in ("-h", "--help", "help"):
        print_help()
        return 0
    elif command in ("-v", "--version", "version"):
        print("journeyman 1.1.0")
        return 0
    elif command == "worker":
        from journeyman import sb_worker
        return sb_worker.main(sub_args)
    elif command == "setup":
        from journeyman import setup
        return setup.main(sub_args)
    elif command == "detect":
        from journeyman import detect_worker
        return detect_worker.main(sub_args)
    elif command == "stats":
        from journeyman import stats
        return stats.main(sub_args)
    else:
        print(f"[journeyman] Unknown command: {command}. Run 'journeyman help' for usage.", file=sys.stderr)
        return 2

if __name__ == "__main__":
    sys.exit(main())
