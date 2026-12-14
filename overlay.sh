#!/bin/sh
# Start the Overdrive overlay from WSL.
# Usage: sh overlay.sh [SONG] [overlay options]   SONG = folder in songs/; no SONG = automatic mode (a known song
# gets advice, a new one is learned)
# Example: sh overlay.sh beanie -NoSound
cd "$(dirname "$0")" || exit 1
if [ $# -gt 0 ] && [ "${1#-}" = "$1" ]; then
    song="$1"; shift
    set -- -Song "$song" "$@"
fi
exec powershell.exe -NoProfile -ExecutionPolicy Bypass -File "$(wslpath -w overlay.ps1)" -Compact "$@"
