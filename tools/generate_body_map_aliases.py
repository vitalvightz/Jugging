"""Export the shared injury location aliases for the browser's body map."""
import json
from pathlib import Path

from fightcamp.injury_synonyms import LOCATION_MAP


if __name__ == "__main__":
    output = Path(__file__).resolve().parents[1] / "web/lib/body-map-aliases.generated.json"
    groups: dict[str, list[str]] = {}
    for alias, canonical in sorted(LOCATION_MAP.items()):
        if canonical != "unspecified":
            groups.setdefault(canonical, []).append(alias)
    lines = [f"  {json.dumps(key)}: {json.dumps(aliases)}" for key, aliases in sorted(groups.items())]
    output.write_text("{\n" + ",\n".join(lines) + "\n}\n", encoding="utf-8")
