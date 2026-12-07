from pathlib import Path

path = Path("app/main.py")
source = path.read_text(encoding="utf-8-sig")

import_line = "from app.api.satellite import router as satellite_router"
include_line = "app.include_router(satellite_router)"

if import_line not in source:
    source = import_line + "\n" + source

if include_line not in source:
    source += "\n" + include_line + "\n"

path.write_text(source, encoding="utf-8")
print("Sentinel-1 satellite routes registered")
