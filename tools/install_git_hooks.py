#!/usr/bin/env python3
"""Install the privacy-scan pre-commit and pre-push hooks (Windows, macOS, Linux).

Git for Windows runs hooks with its bundled sh, so one POSIX script works everywhere.
"""

from __future__ import annotations

import stat
import subprocess
from pathlib import Path

HOOK = """#!/bin/sh
# Installed by tools/install_git_hooks.py
# Use the first interpreter that really runs (Windows has a python3 Store stub that doesn't).
PY=""
for c in python3 python py; do
  if "$c" -c "import sys" >/dev/null 2>&1; then PY="$c"; break; fi
done
if [ -z "$PY" ]; then
  echo "privacy scan: no working Python found; commit blocked" >&2
  exit 1
fi
exec "$PY" tools/privacy_scan.py {mode} --require-terms
"""


def main() -> int:
    hooks_dir = Path(
        subprocess.run(
            ["git", "rev-parse", "--git-path", "hooks"], check=True, capture_output=True, text=True
        ).stdout.strip()
    )
    hooks_dir.mkdir(parents=True, exist_ok=True)
    for name, mode in (("pre-commit", "--staged"), ("pre-push", "--history")):
        path = hooks_dir / name
        with path.open("w", encoding="utf-8", newline="\n") as fh:
            fh.write(HOOK.format(mode=mode))
        path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        print(f"installed {path}")
    print("Set PRIVACY_TERMS_FILE to your personal-terms list (kept outside the repo).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
