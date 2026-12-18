"""Conservative scan of tracked files. It is not a substitute for secret scanning."""
import pathlib
import re
import subprocess
import sys

root = pathlib.Path(__file__).resolve().parents[1]
names = subprocess.check_output(["git", "ls-files", "-z"], cwd=root).decode().split("\0")
patterns = {
    "private key": rb"-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----",
    "GitHub token": rb"\b(?:gh[pousr]_[a-zA-Z0-9]{36,}|github_pat_[a-zA-Z0-9_]{50,})\b",
    "OpenAI key": rb"\bsk-(?:proj-)?[a-zA-Z0-9_-]{40,}\b",
    "AWS access key": rb"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b",
    "Telegram bot token": rb"\b[0-9]{8,12}:[A-Za-z0-9_-]{35}\b",
    "live Stripe key": rb"\b(?:sk|rk)_live_[0-9a-zA-Z]{24,}\b",
}
blocked_names = {".env", "credentials.local.json", "config.local.json", "services.local.json"}
errors = []
for name in filter(None, names):
    path = root / name
    if path.name in blocked_names or path.suffix in {".pem", ".key", ".p12", ".pfx", ".db", ".sqlite", ".sqlite3"}:
        errors.append((name, "sensitive filename"))
    if name == "scripts/check_public_tree.py":
        continue
    data = path.read_bytes()
    for kind, pattern in patterns.items():
        if re.search(pattern, data):
            errors.append((name, kind))
for name, kind in errors:
    print(f"{name}: {kind}", file=sys.stderr)
if errors:
    raise SystemExit(1)
print(f"Scanned {len([n for n in names if n])} tracked files: no matching credential patterns or blocked filenames")
