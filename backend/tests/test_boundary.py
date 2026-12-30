"""ADR 0002: nothing outside the engine package may know OpenHands."""
import pathlib


def test_only_the_adapter_mentions_openhands():
    root = pathlib.Path(__file__).parent.parent / "factory"
    offenders = [
        str(p.relative_to(root)) for p in root.rglob("*.py")
        if p.relative_to(root).parts[0] != "engine" and "openhands" in p.read_text().lower()
        and p.name != "config.py"
    ]
    assert offenders == [], offenders
