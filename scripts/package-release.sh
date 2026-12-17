#!/bin/sh
set -eu
umask 022
export LC_ALL=C COPYFILE_DISABLE=1

die() { printf 'package-release: %s\n' "$*" >&2; exit 1; }

[ "$#" -eq 2 ] || die 'usage: package-release.sh MEOWCTL_TAG OUTPUT_DIR'
version=$1
case $version in ''|*[!v0-9.]*) die "invalid stable release tag: $version" ;; esac
printf '%s\n' "$version" | grep -Eq '^v[0-9]+\.[0-9]+\.[0-9]+$' || die "invalid stable release tag: $version"
root=$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)
mkdir -p "$2"
output=$(CDPATH= cd -- "$2" && pwd)
stage=$(mktemp -d "$output/.package.XXXXXX")
trap 'rm -rf "$stage"' EXIT
trap 'exit 1' HUP INT TERM

mkdir -p "$stage/bundle/templates"
for file in config.example.yaml redir.yaml.in tproxy.yaml.in tun.yaml.in; do
	[ -s "$root/templates/$file" ] || die "missing or empty template: $file"
	cp "$root/templates/$file" "$stage/bundle/templates/$file"
done
sed "s/^MEOWCTL_VERSION=development$/MEOWCTL_VERSION=$version/" "$root/meowctl" > "$stage/bundle/meowctl"
chmod 755 "$stage/bundle/meowctl"
sh -n "$stage/bundle/meowctl"
[ "$(sh "$stage/bundle/meowctl" version)" = "$version" ] || die 'cannot embed the release version in meowctl'
tar -czf "$stage/meowctl.tar.gz" -C "$stage/bundle" meowctl templates
if command -v sha256sum >/dev/null 2>&1; then
	digest=$(sha256sum "$stage/meowctl.tar.gz")
	digest=${digest%% *}
else
	digest=$(openssl dgst -sha256 "$stage/meowctl.tar.gz")
	digest=${digest##* }
fi
printf '%s  %s\n' "$digest" meowctl.tar.gz > "$stage/meowctl.tar.gz.sha256"
printf '%s\n' "$version" > "$stage/release.txt"
sed -e "s/@MEOWCTL_TAG@/$version/g" -e "s/@MEOWCTL_SHA256@/$digest/g" "$root/scripts/install.sh" > "$stage/install.sh"
sh -n "$stage/install.sh"
for asset in install.sh meowctl.tar.gz meowctl.tar.gz.sha256 release.txt; do
	mv -f "$stage/$asset" "$output/$asset"
done
printf 'Packaged meowctl %s in %s\n' "$version" "$output"
