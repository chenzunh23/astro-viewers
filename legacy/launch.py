#!/usr/bin/env python3
"""Launch a frozen legacy viewer with one shared CELLECT/Python environment."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import shlex
import sys

HERE = Path(__file__).resolve().parent
TOOLS = {
    "label": HERE / "label/server.py",
    "cellect": HERE / "hsctiles/serve_hsctile_pack_browser.py",
    "native": HERE / "hsctiles/serve_native_sam_browser.py",
    "portal": HERE / "hsctiles/browser_portal.py",
}


def command(tool: str, forwarded: list[str], python: str | None = None):
    root = Path(os.environ.get("CELLECT_ROOT", str(HERE.parents[1]))).expanduser().resolve()
    env = dict(os.environ)
    env["CELLECT_ROOT"] = str(root)
    env["VIEWER_DATA_ROOT"] = env.get("VIEWER_DATA_ROOT", "/data/czh23/viewer")
    env["PYTHONPATH"] = os.pathsep.join(filter(None, (str(root), env.get("PYTHONPATH"))))
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    for key in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
        env.setdefault(key, "1")
    argv = [python or sys.executable, "-B", "-u", str(TOOLS[tool]), *forwarded]
    return root, env, argv


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tool", choices=TOOLS)
    parser.add_argument("--python", help="Interpreter (defaults to the one running this launcher)")
    parser.add_argument("--print-command", action="store_true", help="Print resolved command; do not start a server")
    args, forwarded = parser.parse_known_args()
    if forwarded[:1] == ["--"]:
        forwarded.pop(0)
    root, env, argv = command(args.tool, forwarded, args.python)
    if args.print_command:
        print(shlex.join(argv))
        return
    os.chdir(root)
    os.execve(argv[0], argv, env)


if __name__ == "__main__":
    main()
