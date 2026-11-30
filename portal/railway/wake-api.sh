#!/bin/sh
# Wake the VM's socket-activated Docker daemon. The existing container has
# restart policy unless-stopped. Honor an operator's explicit container stop.
set -eu
i=0
while [ "$i" -lt 30 ]; do
    if [ -S /var/run/docker.sock ] && /usr/bin/curl -q --fail --silent --max-time 3 \
        --noproxy '*' --unix-socket /var/run/docker.sock http://localhost/_ping >/dev/null; then
        exit 0
    fi
    i=$((i + 1))
    sleep 1
done
exit 1
