"""Enable selected repository trees in a sparse checkout (or verify them in a full clone)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path


def main() -> int:
    root = Path(__file__).resolve().parent.parent
    manifest = json.loads((root / "repos.manifest.json").read_text(encoding="utf-8"))
    by_cat: dict[str, list[str]] = {}
    for item in manifest["submodules"]:
        by_cat.setdefault(item["category"], []).append(item["name"])

    if len(sys.argv) < 2:
        print("Usage: python scripts/init_selected.py <repo_or_category> [...]")
        print("Categories:", ", ".join(sorted(by_cat)))
        return 1

    targets: list[str] = []
    for arg in sys.argv[1:]:
        if arg in by_cat:
            targets.extend(by_cat[arg])
        else:
            targets.append(arg)
    targets = list(dict.fromkeys(targets))

    sparse = subprocess.run(
        ["git", "-C", str(root), "config", "--bool", "core.sparseCheckout"],
        capture_output=True,
        text=True,
        check=False,
    ).stdout.strip()

    if sparse == "true":
        subprocess.check_call(["git", "-C", str(root), "sparse-checkout", "add", *targets])
        print("Checked out selected directories:", ", ".join(targets))
    else:
        present = [t for t in targets if (root / t).is_dir()]
        missing = [t for t in targets if t not in present]
        print("Full clone active. Present:", ", ".join(present) or "none")
        if missing:
            print("Missing:", ", ".join(missing))
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
