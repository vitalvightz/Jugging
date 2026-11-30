"""Export the shared injury location aliases for the browser's body map."""
import json
import sys
from pathlib import Path



if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root))
    from fightcamp.injury_synonyms import LOCATION_MAP

    output = root / "web/lib/body-map-aliases.generated.json"
    groups: dict[str, list[str]] = {}
    for alias, canonical in sorted(LOCATION_MAP.items()):
        if canonical != "unspecified":
            groups.setdefault(canonical, []).append(alias)
    lines = [f"  {json.dumps(key)}: {json.dumps(aliases)}" for key, aliases in sorted(groups.items())]
    output.write_text("{\n" + ",\n".join(lines) + "\n}\n", encoding="utf-8")
