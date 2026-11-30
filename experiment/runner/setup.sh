#!/usr/bin/env bash
# Prepare the Linux test machine (Fedora) before testbed runs.
# Prints the machine specs for the thesis and checks the basics.
set -uo pipefail

echo "== Machine"
lscpu | grep -E "Model name|^CPU\(s\)|Thread|Core|Socket"
free -h | head -2
uname -r

echo "== Docker"
docker --version && docker compose version || echo "Docker or Compose missing"

echo "== Power profile (performance avoids CPU frequency noise)"
if command -v powerprofilesctl >/dev/null; then
  powerprofilesctl set performance && powerprofilesctl get
else
  echo "powerprofilesctl not found, set performance mode manually"
fi

echo "== Limits inside containers are set in testbed/docker-compose.yml (nofile, somaxconn)"
