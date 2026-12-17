"""The `postcard` command's entry point. Kept tiny and import-light on purpose: if an update brought a new
dependency that isn't installed yet, the user gets the fix instead of a traceback."""

from __future__ import annotations

import sys


def main() -> None:
    try:
        from .cli import main as real_main
    except ModuleNotFoundError as e:
        if e.name and e.name.split(".")[0] in ("postcard",):
            raise
        from .selfupdate import detect_install

        inst = detect_install()
        cmd = " ".join(inst.upgrade_cmd) if inst.upgrade_cmd else "pip install --upgrade postcard"
        print(
            f"✗ Postcard needs the Python package “{e.name}”, which isn't installed.\n"
            "  This usually means Postcard was updated but its dependencies weren't.\n"
            f"  Fix it with:\n\n      {cmd}\n",
            file=sys.stderr,
        )
        sys.exit(1)
    real_main()
