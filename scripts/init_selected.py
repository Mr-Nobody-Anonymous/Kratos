"""Initialize selected submodules with --depth 1 to save disk and RAM."""
import json
import subprocess
import sys
from pathlib import Path


def main() -> int:
    manifest = json.loads((Path(__file__).resolve().parent.parent / "repos.manifest.json").read_text(encoding="utf-8"))
    by_cat = {}
    for item in manifest["submodules"]:
        by_cat.setdefault(item["category"], []).append(item["name"])

    if len(sys.argv) < 2:
        print("Usage: python scripts/init_selected.py <repo_or_category> [...]")
        print("Categories:", ", ".join(sorted(by_cat)))
        return 1

    targets = []
    for arg in sys.argv[1:]:
        if arg in by_cat:
            targets.extend(by_cat[arg])
        else:
            targets.append(arg)

    for name in dict.fromkeys(targets):
        print(f"Initializing {name}...")
        subprocess.check_call(["git", "submodule", "update", "--init", "--depth", "1", name])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
