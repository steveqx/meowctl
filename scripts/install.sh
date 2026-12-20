#!/bin/sh

# The release packager fills in the version and digest before publishing.
main() {
	set -eu
	umask 077
	export LC_ALL=C
	version='@MEOWCTL_TAG@'
	expected_sha='@MEOWCTL_SHA256@'
	case $version in v[0-9]*) ;; *) die 'use install.sh from a GitHub release' ;; esac
	[ "$(id -u)" = 0 ] || die 'run this installer as root'
	[ "$#" -le 1 ] || die 'usage: install.sh [meowctl.tar.gz]'
	bootstrap_work=$(mktemp -d /tmp/meowctl-install.XXXXXX) || die 'cannot stage the installer in /tmp'
	trap 'rm -rf "$bootstrap_work"' EXIT
	trap 'exit 1' HUP INT TERM
	bundle=$bootstrap_work/meowctl.tar.gz
	if [ "$#" -gt 0 ]; then
		cp "$1" "$bundle" || die 'cannot copy the local release bundle'
	else
		download "https://github.com/steveqx/meowctl/releases/download/$version/meowctl.tar.gz" "$bundle" ||
			die "cannot download the meowctl $version bundle"
	fi
	if command -v sha256sum >/dev/null 2>&1; then
		digest=$(sha256sum "$bundle") || die 'cannot checksum the release bundle'
		digest=${digest%% *}
	else
		command -v openssl >/dev/null 2>&1 || die 'install needs sha256sum or openssl'
		digest=$(openssl dgst -sha256 "$bundle") || die 'cannot checksum the release bundle'
		digest=${digest##* }
	fi
	[ "$digest" = "$expected_sha" ] || die 'SHA-256 mismatch for the release bundle'
	tar -xOzf "$bundle" meowctl > "$bootstrap_work/meowctl" || die 'cannot extract meowctl from the bundle'
	[ -s "$bootstrap_work/meowctl" ] || die 'the bundle contains an empty meowctl script'
	# The bundled launcher owns the final layout, defaulting to /data/meowctl.
	sh "$bootstrap_work/meowctl" --bootstrap "$bundle" "$version"
}

die() {
	printf 'meowctl install: %s\n' "$*" >&2
	exit 1
}

download() {
	prefix=${RELEASE_PROXY-https://v4.gh-proxy.org/}
	case $prefix in ''|https://*/) ;; *) die 'RELEASE_PROXY must be an HTTPS URL prefix ending in /' ;; esac
	if [ -n "$prefix" ]; then
		download_url "$prefix$1" "$2" && return 0
		printf 'meowctl install: mirror download failed; retrying GitHub directly\n' >&2
	fi
	download_url "$1" "$2"
}

download_url() {
	if command -v curl >/dev/null 2>&1; then
		curl -fsSL --proto '=https' --proto-redir '=https' --connect-timeout 20 --max-time 600 -o "$2" "$1"
	else
		wget -O "$2" "$1"
	fi
}

main "$@"
