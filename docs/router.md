# meowctl for Xiaomi OpenWrt

`meowctl` installs and runs meow-rs as an IPv4 LAN gateway on iptables-based OpenWrt. It runs on the router with BusyBox `sh`, `iptables`, and `ip`.

| Routing mode | LAN TCP | LAN UDP beyond DNS | Plain DNS |
| --- | --- | --- | --- |
| `redir` | REDIRECT | Ordinary forwarding | TCP and UDP port 53 redirected to meow |
| `tproxy` | TPROXY | TPROXY | TCP and UDP port 53 redirected to meow |
| `tun` | TUN | TUN | TCP and UDP port 53 redirected to meow |

Use `tproxy` when the router supports IPv4 TPROXY. Use `tun` when `/dev/net/tun` works and TPROXY is unavailable. Use `redir` when neither is available. Keep one transparent capture service per LAN interface. ShellCrash and meow can intercept the same packets even when they use different listener ports.

TUN mode sends marked LAN traffic to policy table `115` with one `ip rule`, which works with the iproute2 3.3 `ip` on older Xiaomi firmware. That firmware lacks the TPROXY kernel target, so use `redir` or `tun` there.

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
- `status` prints the mode, process, core version, ports, marks, routing table and priority, boot setting, and whether `config.yaml` changed since start. It exits non-zero with a specific message when meow, a listener, a firewall hook, or the capture route is missing.
- `restart [mode]` validates edits before stopping meow, keeps the current routing mode unless another is given, and attempts to restore the previous running config if startup fails.
- `logs` prints the last 100 lines. Use `logs -f` to follow the current session and run it again after a restart. The log grows in RAM until the next start replaces it. The example config uses warning-level logging to limit routine output.
- `/data/meowctl/recovery.yaml` is the snapshot used for startup at reboot. It survives reboot and is refreshed after a successful start when its contents change.

### Startup at reboot

On Xiaomi firmware with iptables-based OpenWrt, use the installation at `/data/meowctl/meowctl` with the default core and runtime directories. Disable ShellCrash autostart through its own menu if it uses the same LAN bridge.

```sh
cd /data/meowctl
./meowctl boot enable
./meowctl boot status
./meowctl boot disable
```

`boot enable` registers a `firewall.meowctl` include for the generated `/data/meowctl/boot.sh`. The hook waits in the background for an IPv4 address on the LAN bridge, then makes one attempt per boot using `recovery.yaml` and the cached core. fw3 also runs the hook on firewall restarts and reloads. If meow is running and any of its capture hooks, policy rule, or route is missing, the hook removes any remaining gateway rules and adds them again. If another meowctl command is running, the hook waits up to 15 minutes for it to finish. Installations enabled by an earlier release need `boot enable` again to register the reload hook. Use `restart` to apply edits to the source config and save a new snapshot. If startup fails, read `/tmp/meowctl/boot.log`. If the core exits after startup, meowctl removes its capture hooks and rules without respawning the core. `boot disable` clears the hook. Use `stop` to stop the current session.

### Install from local files

If the router cannot reach the meowctl release, download `install.sh` and `meowctl.tar.gz` from the same release on a workstation and copy them to the router.

```sh
sh install.sh meowctl.tar.gz
```

### meowctl updates and uninstall

`./meowctl self-update [tag]` downloads a stable meowctl release, verifies its checksum, and renders the existing config with the candidate version. If the core executable is available, it also runs a config test before installing the update. `./meowctl version` prints the installed meowctl tag. Run `./meowctl restart` to apply the new version and templates to a running gateway.

`./meowctl uninstall` stops the gateway, cleans up its rules, and removes the `meowctl` script, templates, core cache, generated config, and session runtime files. `./meowctl uninstall --purge` also removes the editable config, recovery snapshot, and the standard provider caches.

### Binary updates

`meowctl` downloads the smaller XZ core archive when the router's `tar` can extract it, and gzip on routers such as the AX5. Releases without an XZ archive, published before XZ builds were added, install only on routers that use gzip.

`install [tag]` reuses the saved core archive if one exists. For a fresh install or `update` without a tag, meowctl reads `latest.txt` from the `meow-rs-index` branch. Use `update [tag]` to change the installed core or fetch a same-version rebuild. `v0.32.0` and `core-v0.32.0` both select the `core-v0.32.0` release in `steveqx/meowctl`. The repository publishes static musl binaries for `aarch64` and `armv7l`. `meowctl` verifies the published SHA-256 and stages the archive under that checksum in `/data/meowctl/releases/`. It switches `current.release` only after the new archive is in place, then removes superseded archives. After reboot it can unpack the selected archive into `/tmp/meowctl` without downloading again.

An update needs space for both archives during replacement. If meow is running, the new binary validates the active config and takes effect on the next `restart`. The meowctl runtime uses `flock` to release command and session locks automatically on process exit. Config tests use `timeout`, including the BusyBox applet when it is available. Downloads require `curl`. Release archives require `tar` and either `sha256sum` or `openssl`. `MEOW_BIN` selects a custom executable. `MEOWCTL_DIR`, `MEOW_DIR`, and `MEOW_RUN_DIR` override the meowctl installation, core data, and runtime directories. Use the same directories across invocations.

The installer and meowctl try `https://v4.gh-proxy.org/` first for release downloads and lookups. A failed mirror download is retried using the original GitHub URL. Set `RELEASE_PROXY` to a different trusted HTTPS mirror prefix ending in `/`, or set it to an empty value to use GitHub directly.

```sh
RELEASE_PROXY= ./meowctl update v0.32.0
```

## Config and LAN capture

Edit `/data/meowctl/config.yaml` and keep `# @gateway-listener@` for the mode’s `gateway` listener. A top-level marker creates the `listeners:` list. To add the gateway to an existing list, indent the marker by two spaces under `listeners:`.

Set `enable: true` and `listen: 0.0.0.0:<port>` under `dns:`. Meowctl reads that port for readiness checks and the firewall redirect in every mode. The example uses `1153`. Choose a free port that differs from the gateway listener’s port. If your config uses a DNS marker from an older release, replace it with these two settings before running `self-update`.

The `meowctl-template-v1` headers in `templates/` carry the mode’s proxy port and, for TUN, the device and IPv4 address. The rendered `meowctl-v1` header records the effective DNS port and outbound mark as well.

The example uses `gfw.mrs` for both selective fake-IP DNS and the `PROXY` route. The `fake-ip-filter` whitelist imports `rule-set:gfw` so matching IPv4 DNS queries get fake IPs and other domains get ordinary DNS answers. Rule-set imports in `fake-ip-filter` require meow-rs v0.32.0 or later. The sniffer can classify connections that arrive with a real IP when it can read the hostname.

The custom core supports `tls://` for DoT and `https://` for DoH over HTTP/1.1 in `dns.nameserver`.

The default bridge is `br-lan`. Set `MEOW_LAN_IF` to use another bridge. REDIRECT listens on TCP `1154`, and TPROXY uses TCP and UDP `1155`. Leave policy table `115`, priority `1150`, and ingress mark `1151` available. Meowctl loads its `MEOW_GW_*` iptables chains with one `iptables-restore --noflush` commit per table. `stop` removes those chains, the jumps into them, the priority `1150` rule, and every route in table `115`. The default outbound mark is `1152`. Generic capture skips router-originated traffic and private or multicast destinations. LAN queries to port 53 are redirected, including queries addressed to the router. IPv6 and encrypted DNS are outside the plain DNS redirect.

The binary, previews, logs, and session state share `/tmp/meowctl/`. Meow reads the generated `/data/meowctl/core/config.yaml` and uses `/data/meowctl/core` as its `-d` data directory. Its process working directory is inherited from the caller. Keep persistent edits in `/data/meowctl/config.yaml`. On a manual start, meowctl writes the rendered config to flash only when its contents change.

## Dashboard

With the controller listening on port `9999`, open the built-in panel at `/ui` without a trailing slash. It serves its API from the same origin. [Open the meow dashboard](http://192.168.31.1:9999/ui)

With the custom core, set `external-ui` to an absolute directory such as `/tmp/meowctl/ui` and `external-ui-url` to the dashboard ZIP URL. When the controller starts and that directory is absent, meow attempts to download and extract the dashboard. Files in `/tmp` clear on reboot, so meow can download them again at the next start.

A dashboard hosted on another origin requires a non-empty controller `secret`. Set `external-controller-cors.allow-origins` to the dashboard’s exact origin and set `allow-private-network: true` when its browser preflight requests private-network access. Restart meow after changing controller settings. [Controller CORS documentation](https://github.com/meow-rs/meow-rs/blob/v0.31.2/docs/mihomo-api-compatibility.md)
