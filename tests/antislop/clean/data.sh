#!/usr/bin/env bash
# A newline is needed because the receiving process reads complete records.
printf '%s\n' "# TODO: user data"
read_settings || { echo 'Cannot read settings file' >&2; exit 1; }
cat <<'DATA'
# TODO: user data
read_settings || true
DATA
