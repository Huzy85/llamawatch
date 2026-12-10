"""llamawatch CLI entry point."""

import argparse
import os
import sys


def main():
    parser = argparse.ArgumentParser(prog="llamawatch", description="Self-hosted ops dashboard for local LLMs")
    subparsers = parser.add_subparsers(dest="command")

    init_parser = subparsers.add_parser("init", help="Auto-detect backends and write config")
    init_parser.add_argument("--guided", action="store_true", help="Interactive setup wizard")

    parser.add_argument("--port", type=int, help="Override port")
    parser.add_argument("--host", type=str, help="Override host")
    parser.add_argument("--no-auth", action="store_true", help="Disable auth for this session")
    parser.add_argument("--demo", action="store_true",
                        help="Look around with made-up demo data; nothing on this machine is read or changed")
    parser.add_argument("--sample", type=str, metavar="FILE",
                        help="Serve a fixed JSON snapshot (demo/tests); config is read from the file's folder")

    args = parser.parse_args()

    if args.command == "init":
        from .auto_detect import run_init
        run_init(guided=args.guided)
        return

    cli_overrides = {}
    if args.port:
        cli_overrides["port"] = args.port
    if args.host:
        cli_overrides["host"] = args.host
    if args.no_auth:
        cli_overrides["auth_enabled"] = False

    from .config import load_config
    config_dir = None
    demo_dir = None
    if args.demo and not args.sample:
        # The demo data ships inside the package. Serve it from a throwaway
        # copy so nothing is ever written next to the installed code.
        import shutil
        import tempfile
        from pathlib import Path
        demo_dir = tempfile.mkdtemp(prefix="llamawatch-demo-")
        packaged = Path(__file__).parent / "demo"
        for name in ("snapshot.json", "config.local.json"):
            shutil.copy(packaged / name, demo_dir)
        args.sample = str(Path(demo_dir) / "snapshot.json")
        # The server removes this folder in its shutdown step: uvicorn
        # re-raises Ctrl+C / SIGTERM after shutdown, so the finally below
        # does not always run.
        os.environ["LLAMAWATCH_DEMO_DIR"] = demo_dir
    if args.sample:
        from pathlib import Path
        from .sample import ENV
        sample_path = Path(args.sample).resolve()
        os.environ[ENV] = str(sample_path)
        config_dir = sample_path.parent
    config = load_config(cli_overrides, config_dir=config_dir)

    host = config.get("host", "127.0.0.1")
    port = config.get("port", 8400)

    # Secure-by-default warning: exposing to the network with no password means
    # only the localhost-gated dangerous actions are protected; reads are open.
    loopback = host in ("127.0.0.1", "::1", "localhost")
    if not loopback and not config.get("auth_enabled"):
        print(
            "\n  ⚠  llamawatch is bound to a NETWORK address (" + str(host) + ") with NO password.\n"
            "     Anyone on your network can view the dashboard. Shell/Docker actions stay\n"
            "     localhost-only, but you should set a password: Settings → General → Authentication.\n",
            file=sys.stderr,
        )

    if args.demo:
        print(
            "\n  llamawatch demo: open http://" + ("localhost" if loopback else str(host)) + ":" + str(port) + "/studio\n"
            "  Made-up data. Nothing on this machine is read or changed. Ctrl+C to stop.\n"
        )

    import uvicorn
    # Give open streams (SSE, websockets, terminals) five seconds to finish,
    # then leave hard: a leftover worker thread must not hang the stop until
    # systemd aborts the process and writes a core dump.
    try:
        uvicorn.run("llamawatch.server:app", host=host, port=port, log_level="info",
                    timeout_graceful_shutdown=5)
    finally:
        if demo_dir:
            import shutil
            shutil.rmtree(demo_dir, ignore_errors=True)
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(0)


if __name__ == "__main__":
    main()
