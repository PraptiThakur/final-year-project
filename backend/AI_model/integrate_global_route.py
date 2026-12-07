from pathlib import Path
from datetime import datetime
import re

path = Path("src/App.jsx")
content = path.read_text(encoding="utf-8-sig")

if "GlobalMonitoring" in content:
    print("Global Monitoring already referenced; no changes made.")
    raise SystemExit(0)

# Confirm this is a React Router application before changing it.
if not re.search(r"<Routes(?:\s|>)", content):
    raise SystemExit(
        "App.jsx does not use a recognizable <Routes> structure. "
        "No changes made."
    )

if not re.search(r"<Route(?:\s|>)", content):
    raise SystemExit("No React Router routes found. No changes made.")

backup = path.with_name(
    "App_backup_" +
    datetime.now().strftime("%Y%m%d_%H%M%S") +
    ".jsx.bak"
)
backup.write_text(content, encoding="utf-8")

import_line = 'import GlobalMonitoring from "./pages/GlobalMonitoring";\n'
content = import_line + content

match = re.search(r"<Routes(?:\s[^>]*)?>", content)
insertion = '\n        <Route path="/global-monitoring" element={<GlobalMonitoring />} />'

content = (
    content[:match.end()] +
    insertion +
    content[match.end():]
)

path.write_text(content, encoding="utf-8")

print("Global Monitoring route registered.")
print("Backup:", backup)
