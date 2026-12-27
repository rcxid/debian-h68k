#!/usr/bin/env bash
# Apply to a staged Debian root or the disposable SSH test container.
set -euo pipefail
root=${1:?missing target root}
config="$root/etc/ssh/sshd_config"
# AcceptEnv is additive. Keep unrelated entries such as COLORTERM and NO_COLOR.
tmp=$(mktemp)
trap 'rm -f "$tmp"' EXIT
awk '
    tolower($1) != "acceptenv" { print; next }
    {
        line = $1
        for (i = 2; i <= NF; i++) {
            if ($i ~ /^#/) break
            if ($i != "LANG" && $i !~ /^LC_/) line = line " " $i
        }
        if (line != $1) print line
    }
' "$config" > "$tmp"
cat "$tmp" > "$config"
ln -sfn ../locale.conf "$root/etc/default/locale"
