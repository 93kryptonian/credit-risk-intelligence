"""Guards against the pinned requirements drifting from the recorded lockfile."""

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _pins(path: Path) -> dict:
    pins = {}
    for line in path.read_text().splitlines():
        line = line.split("#", 1)[0].strip()
        if "==" in line:
            name, version = line.split("==", 1)
            pins[name.strip().lower().replace("_", "-")] = version.strip()
    return pins


def test_every_direct_pin_matches_the_lockfile():
    lock = _pins(ROOT / "requirements-lock.txt")
    for requirements in ("requirements.txt", "requirements-dev.txt"):
        for name, version in _pins(ROOT / requirements).items():
            assert lock.get(name) == version, (
                f"{name}: {requirements} pins {version}, lock has {lock.get(name)}"
            )
