#!/bin/zsh
# Weekday after-close refresh: sync fills, rebuild the dashboard CSVs, upload them with Claude, open the page.
# Run by ~/Library/LaunchAgents/com.newroad20.market-daily.plist. Log: data/daily.log
set -u
cd "$(dirname "$0")/.."
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"
echo "=== $(date '+%F %T')"
.venv/bin/python -m research.brokers "$(date -v-30d +%F)" || echo "체결 동기화 실패 (계속 진행)"
.venv/bin/python tools/export_dashboard.py || { echo "export 실패"; exit 1; }
claude -p "$(cat tools/daily_prompt.md)" \
  --allowedTools "Read" "Artifact" "ArtifactData" "WebSearch" "ToolSearch" \
  --disallowedTools "Bash" "Edit" "Write" || echo "업로드 실패"
open "https://claude.ai/artifact/Ev7ZiH64CBXyhTK8qXXzXy"
