"""Generate two local synthetic inputs for the issue #6 Windows witness."""

import argparse
import json
from pathlib import Path

from make_demo import wheel


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    output = parser.parse_args().output
    output.mkdir()
    for case in ("complete", "missing"):
        root = output / case
        wheels = root / "wheels"
        wheels.mkdir(parents=True)
        packages = [
            wheel(wheels, "relay-marker-app",
                  dep='relay-marker-win==1.0; sys_platform == "win32"')
        ]
        if case == "complete":
            packages.append(wheel(wheels, "relay-marker-win"))
        (root / "lock.json").write_text(
            json.dumps({"schema": 1, "packages": packages}, indent=2) + "\n",
            encoding="ascii",
        )


if __name__ == "__main__":
    main()
