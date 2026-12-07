"""Write definitions/emulators.json from the built-in lists in src/emutracker/tracker.py.

    python3 packaging/export_definitions.py

Run it after changing EMULATORS / LAUNCHERS / TOOLS, and after raising __version__ in
src/emutracker/__init__.py, and commit the result. Once the project is on
GitHub, the app downloads this file (see APP_REPO in src/emutracker/tracker.py), so fixes to it reach
everyone without a new release. You can also edit the JSON directly for a quick fix -
but copy the change into src/emutracker/tracker.py too, or the next export overwrites it."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from emutracker import tracker as T  # noqa: E402

data = T.definitions_snapshot()
data["min_app_version"] = "1.0.0"      # older apps ignore the file
# The version this list comes from: apps newer than it keep their own built-in list (see
# T.definitions_usable). Export again after raising __version__.
data["app_version"] = T.app_version()
out = ROOT / "definitions" / "emulators.json"
out.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
print(f"wrote {out}: {len(data['emulators'])} emulators, {len(data['launchers'])} launchers, "
      f"{len(data['tools'])} tools")
