# meowctl for Xiaomi OpenWrt

`meowctl` installs and runs meow-rs as an IPv4 LAN gateway on iptables-based OpenWrt. It runs on the router with BusyBox `sh`, `iptables`, and `ip`.

| Routing mode | LAN TCP | LAN UDP beyond DNS | Plain DNS |
| --- | --- | --- | --- |
| `redir` | REDIRECT | Ordinary forwarding | TCP and UDP port 53 redirected to meow |
| `tproxy` | TPROXY | TPROXY | TCP and UDP port 53 redirected to meow |
| `tun` | TUN | TUN | TCP and UDP port 53 redirected to meow |

Use `tproxy` when the router supports IPv4 TPROXY. Use `tun` when `/dev/net/tun` works and TPROXY is unavailable. Use `redir` when neither is available. Keep one transparent capture service per LAN interface. ShellCrash and meow can intercept the same packets even when they use different listener ports.

## Install and run

Use the [bootstrap command](../README.md#install) as root on the router. It installs `/data/meowctl/meowctl` and seeds `/data/meowctl/config.yaml` from the example. Replace the provider URL placeholder in that source file. Then run:

```sh
cd /data/meowctl
./meowctl install
./meowctl check tproxy
./meowctl start tproxy
./meowctl status
```

- `check <mode>` renders and validates the current config, then prints the generated path under `/tmp/meowctl/rendered/`. The TPROXY check exercises TCP and UDP rules in a temporary, unhooked chain. The TUN check verifies that `/dev/net/tun` exists.
- `start [mode]` renders the current config to `/data/meowctl/core/config.yaml`. With no argument, it uses the last successful routing mode recorded in `/data/meowctl/recovery.yaml`, or `tproxy` on a fresh install.
- `restart` validates edits before stopping meow, keeps the current routing mode, and attempts to restore the previous running config if startup fails. To change modes, run `stop` followed by `start <mode>`.
- `logs` prints the last 100 lines. Use `logs -f` to follow the current session and run it again after a restart. The log grows in RAM until the next start replaces it. The example config uses warning-level logging to limit routine output.
- `recover --check` validates `/data/meowctl/recovery.yaml`. If meow is down, `recover` removes any remaining session rules and starts from that snapshot. The snapshot survives reboot and is refreshed after a successful start when its contents change.

### Startup at reboot

On Xiaomi firmware with iptables-based OpenWrt, use the installation at `/data/meowctl/meowctl` with the default core and runtime directories. Disable ShellCrash autostart through its own menu if it uses the same LAN bridge.

```sh
cd /data/meowctl
./meowctl boot enable
./meowctl boot status
./meowctl boot disable
```

`boot enable` registers a `firewall.meowctl` include for the generated `/data/meowctl/boot.sh`. The hook waits in the background for an IPv4 address on the LAN bridge, then makes one attempt per boot using `recovery.yaml` and the cached core. Use `restart` to apply edits to the source config and save a new snapshot. If startup fails, read `/tmp/meowctl/boot.log`. If the core exits after startup, meowctl removes its capture hooks and rules without respawning the core. `boot disable` clears the hook. Use `stop` to stop the current session.

### Install from local files

If the router cannot reach the meowctl release, download `install.sh` and `meowctl.tar.gz` from the same release on a workstation and copy them to the router.

```sh
sh install.sh meowctl.tar.gz
```

### Migrate an existing installation

Stop meow with the installed `meowctl` before upgrading from a version that uses `/tmp/meow`. Create `/data/meowctl/core/` and move `providers/` and `ruleset/` from `/data/meow` if present. Update any absolute paths to those directories in your source config. If you use `/tmp/meow/ui`, update `external-ui` to `/tmp/meowctl/ui`.

- If `meowctl` is already at `/data/meowctl/meowctl`, keep `/data/meowctl/config.yaml`, `recovery.yaml`, and `releases/` there and run `self-update`. The next start generates the new core config and unpacks the saved binary into `/tmp/meowctl`.
- If `meowctl` is at `/data/meow/meowctl`, move the old editable `/data/meow/config.yaml` into `/data/meowctl/` along with `recovery.yaml` and `releases/` if present. Move the old `meowctl` script to a backup path, then use the new release’s bootstrap installer. Update any boot scripts to call `/data/meowctl/meowctl`.

### meowctl updates and uninstall

`./meowctl self-update [tag]` downloads a stable meowctl release, verifies its checksum, and renders the existing config with the candidate version. If the core executable is available, it also runs a config test before installing the update. `./meowctl version` prints the installed meowctl tag. Run `./meowctl restart` to apply the new version and templates to a running gateway.

When upgrading from a version that writes `/tmp/meowctl/lan.interface`, run `./meowctl stop` before `self-update`. After updating, run `./meowctl start` to use the mode saved in `recovery.yaml`.

`./meowctl uninstall` stops the gateway, cleans up its rules, and removes the `meowctl` script, templates, core cache, generated config, and session runtime files. `./meowctl uninstall --purge` also removes the editable config, recovery snapshot, and the standard provider caches.

### Binary updates

`install [tag]` reuses the saved core archive if one exists. For a fresh install, it selects the latest custom core or the given tag. Use `update [tag]` to change the installed core or fetch a same-version rebuild. `v0.32.0` and `core-v0.32.0` both select the `core-v0.32.0` release in `steveqx/meowctl`. The repository publishes static musl binaries for `aarch64` and `armv7l`. `meowctl` verifies the published SHA-256 and stages the archive under that checksum in `/data/meowctl/releases/`. It switches `current.release` only after the new archive is in place, then removes superseded archives. After reboot it can unpack the selected archive into `/tmp/meowctl` without downloading again.

An update needs space for both archives during replacement. If meow is running, the new binary validates the active config and takes effect on the next `restart`. The meowctl runtime uses `flock` to release command and session locks automatically on process exit. Config tests use `timeout`, including the BusyBox applet when it is available. Downloads require `curl` or an HTTPS-capable `wget`, `tar`, and `sha256sum` or `openssl`. `MEOW_BIN` selects a custom executable. `MEOWCTL_DIR`, `MEOW_DIR`, and `MEOW_RUN_DIR` override the meowctl installation, core data, and runtime directories. Use the same directories across invocations.

Set `RELEASE_PROXY` to a trusted HTTPS mirror prefix ending in `/`. It applies to meowctl and core downloads, including release lookups. An empty value uses GitHub directly.

```sh
RELEASE_PROXY=https://v4.gh-proxy.org/ ./meowctl update v0.32.0
```

## Config and LAN capture

Edit `/data/meowctl/config.yaml` and keep its three template markers. `# @gateway-dns@` supplies `enable: true` and the DNS listener. All three modes use `DNS_PORT=18153` from `meowctl` for both the listener and the firewall redirect. The `meowctl-template-v1` headers in `templates/` carry the mode’s proxy port and, for TUN, the device and IPv4 address. The rendered `meowctl-v1` header records the effective DNS port and outbound mark as well.

The example uses `gfw.mrs` for both selective fake-IP DNS and the `PROXY` route. The `fake-ip-filter` whitelist imports `rule-set:gfw` so matching IPv4 DNS queries get fake IPs and other domains get ordinary DNS answers. Rule-set imports in `fake-ip-filter` require meow-rs v0.32.0 or later. The sniffer can classify connections that arrive with a real IP when it can read the hostname.

The custom core supports `tls://` for DoT and `https://` for DoH over HTTP/1.1 in `dns.nameserver`.

The default bridge is `br-lan`. Set `MEOW_LAN_IF` to use another bridge. REDIRECT listens on TCP `18292`, and TPROXY uses TCP and UDP `18293`. Leave policy table `113`, priorities `10909` and `10911`, and ingress mark `7909` available. The default outbound mark is `18290`. Generic capture skips router-originated traffic and private or multicast destinations. LAN queries to port 53 are redirected, including queries addressed to the router. IPv6 and encrypted DNS are outside the plain DNS redirect.

The binary, previews, logs, and session state share `/tmp/meowctl/`. Meow reads the generated `/data/meowctl/core/config.yaml` and uses `/data/meowctl/core` as its `-d` data directory. Its process working directory is inherited from the caller. Keep persistent edits in `/data/meowctl/config.yaml`. On a manual start, meowctl writes the rendered config to flash only when its contents change.

## Dashboard

With the controller listening on port `9999`, open the built-in panel at `/ui` without a trailing slash. It serves its API from the same origin. [Open the meow dashboard](http://192.168.31.1:9999/ui)

With the custom core, set `external-ui` to an absolute directory such as `/tmp/meowctl/ui` and `external-ui-url` to the dashboard ZIP URL. When the controller starts and that directory is absent, meow attempts to download and extract the dashboard. Files in `/tmp` clear on reboot, so meow can download them again at the next start.

A dashboard hosted on another origin requires a non-empty controller `secret`. Set `external-controller-cors.allow-origins` to the dashboard’s exact origin and set `allow-private-network: true` when its browser preflight requests private-network access. Restart meow after changing controller settings. [Controller CORS documentation](https://github.com/meow-rs/meow-rs/blob/v0.31.2/docs/mihomo-api-compatibility.md)
