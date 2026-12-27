#!/usr/bin/env bash
# Run only in a fresh throwaway Actions container, never on the build host.
set -euo pipefail
[[ ${GITHUB_ACTIONS:-} == true && -f /.dockerenv && ! -e /var/lib/h68k/initial-password ]]
dir=$(mktemp -d)
trap 'if [[ -s "$dir/pid" ]]; then kill "$(cat "$dir/pid")"; fi; rm -rf "$dir"' EXIT
install -d /run/sshd /boot/firmware /var/lib/h68k
touch /var/lib/h68k/initial-password
ssh-keygen -q -t ed25519 -N '' -f "$dir/id"
cp "$dir/id.pub" /boot/firmware/authorized_keys
echo sdtester > /boot/firmware/username.txt
cp rootfs/overlay/etc/ssh/sshd_config.d/00-h68k.conf /etc/ssh/sshd_config.d/
install -m644 rootfs/overlay/etc/locale.conf /etc/locale.conf
bash scripts/configure-locale.sh /
rootfs/overlay/usr/local/sbin/h68k-provision
test ! -e /var/lib/h68k/initial-password
test ! -e /boot/firmware/authorized_keys
test "$(stat -c %a /home/sdtester/.ssh/authorized_keys)" = 600
ssh-keygen -A
echo "[127.0.0.1]:2222 $(cat /etc/ssh/ssh_host_ed25519_key.pub)" > "$dir/known_hosts"
/usr/sbin/sshd -o ListenAddress=127.0.0.1 -p 2222 -o PidFile="$dir/pid" -E "$dir/log"
ssh -F /dev/null -o 'SetEnv=LANG=en_US.UTF-8 LC_CTYPE=invalid.UTF-8 LC_ALL=invalid.UTF-8' -p 2222 -o BatchMode=yes -o IdentitiesOnly=yes -o StrictHostKeyChecking=yes \
    -o UserKnownHostsFile="$dir/known_hosts" -i "$dir/id" sdtester@127.0.0.1 \
    'test "$(id -un)" = sdtester && test "$(sudo -n id -u)" = 0 &&
     test "$LANG" = C.UTF-8 && test -z "${LC_ALL-}${LC_CTYPE-}" &&
     test "$(locale charmap)" = UTF-8 && warnings=$(perl -e 1 2>&1) && test -z "$warnings"' || {
    cat "$dir/log" >&2
    exit 1
}
