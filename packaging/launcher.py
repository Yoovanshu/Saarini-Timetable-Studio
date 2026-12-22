"""Entry point of the packaged app (PyInstaller) and of `python launcher.py`.

Double-click (Saarini.exe): one copy only, a free port (8765 first), opens the browser, shows a
tray icon with Open / Back up now / Quit.

Saarini-Tools.exe (a console version of the same program) also runs the maintenance commands:
  Saarini-Tools backup          make a backup now
  Saarini-Tools diagnostics     write a small zip of technical details for support
  Saarini-Tools selftest        check that the solver runs
  Saarini-Tools serve           run in the console (no tray)

Flags for the app itself: --no-browser, --no-tray, --port N, --smoke-test [--smoke-out FILE].
All the logic is in backend/saarini/app_launcher.py so it is tested like the rest.
"""

from __future__ import annotations

import multiprocessing
import sys

CLI_COMMANDS = {
    "serve", "selftest", "bench", "synth", "seed-demo", "backup", "diagnostics",
}  # fmt: skip


def run(argv: list[str]) -> int:
    if argv and argv[0] in CLI_COMMANDS:
        from saarini.cli import main as cli_main

        return cli_main(argv)
    from saarini.app_launcher import main

    return main(argv)


if __name__ == "__main__":
    multiprocessing.freeze_support()
    sys.exit(run(sys.argv[1:]))
