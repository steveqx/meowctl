#!/bin/sh
# BE6500 stock firmware (32-bit ARM, iptables 1.6.2):
# Download this OpenWrt package on a workstation:
# https://downloads.openwrt.org/releases/18.06.9/targets/ipq40xx/generic/packages/
# ipk=iptables-mod-tproxy_1.6.2-3_arm_cortex-a7_neon-vfpv4.ipk
# tar -xOzf "$ipk" ./data.tar.gz | tar -xOzf - ./usr/lib/iptables/libxt_TPROXY.so > libxt_TPROXY.so
# On the router, create /data/meowctl/xtlib and copy libxt_TPROXY.so there.
# For an initial setup with no new release, add the export below to
# /data/meowctl/meowctl manually. Check with sh -n and meowctl check tproxy.

set -eu

launcher=${MEOWCTL_DIR:-/data/meowctl}/meowctl
before=$(sha256sum "$launcher")
"$launcher" self-update "$@"
after=$(sha256sum "$launcher")

if [ "$before" != "$after" ]; then
	sed -i '1a\
export XTABLES_LIBDIR=/usr/lib/iptables:/data/meowctl/xtlib
' "$launcher"
	printf 'Patched %s for XTABLES_LIBDIR path.\n' "$launcher"
fi
