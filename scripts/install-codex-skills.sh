#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
cd "$ROOT"
# Validate source paths before the generator reads content.
python3 "$ROOT/scripts/install-codex-skills.py" --validate-source
# Verify generated content without rewriting source files or executing studies.
python3 "$ROOT/scripts/sync-codex-skills.py" --check
python3 "$ROOT/scripts/install-codex-skills.py" "$@"
echo "Restart Codex to pick up changed skills."
