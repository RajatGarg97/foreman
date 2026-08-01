import sys


def print_help():
    print("""foreman — route implementation tasks to a local or economical model

Usage:
  foreman worker  --task SPEC --out FILE [options]   Run the worker
  foreman setup   [options]                          Configure backends
  foreman detect  [--list]                           Show detected backend
  foreman stats   [options]                          Show usage statistics

Run 'foreman <command> --help' for details on a specific command.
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
        print("foreman 1.1.0")
        return 0
    elif command == "worker":
        from foreman import sb_worker
        return sb_worker.main(sub_args)
    elif command == "setup":
        from foreman import setup
        return setup.main(sub_args)
    elif command == "detect":
        from foreman import detect_worker
        return detect_worker.main(sub_args)
    elif command == "stats":
        from foreman import stats
        return stats.main(sub_args)
    else:
        print(f"[foreman] Unknown command: {command}. Run 'foreman help' for usage.", file=sys.stderr)
        return 2

if __name__ == "__main__":
    sys.exit(main())
