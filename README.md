# meowctl

`meowctl` runs meow-rs as an IPv4 LAN gateway on iptables-based Xiaomi OpenWrt.

## Features

- **REDIRECT mode** captures LAN TCP and leaves UDP beyond DNS on the router’s normal forwarding path.
- **TPROXY mode** captures LAN TCP and UDP through iptables and IPv4 policy routing.
- **TUN mode** captures LAN TCP and UDP through a meow TUN interface and meowctl-managed policy routing.
- **Plain DNS capture** redirects LAN TCP and UDP port 53 to meow in all three modes.
- **Selective fake-IP DNS** uses the example’s `gfw.mrs` whitelist with meow-rs v0.32.0 or later and resolves other domains normally.
- **Subscription example** includes a daily provider refresh, automatic proxy fallback, and HTTP, TLS, and QUIC hostname sniffing.
- **LAN capture boundaries** bypass router-originated traffic, private and multicast destinations for general proxy capture, and meow’s marked outbound traffic.
- **Mode templates** render one editable `config.yaml` into the active core config with the chosen listener and DNS settings.
- **Preflight checks** validate YAML, probe IPv4 TCP and UDP TPROXY rules or check `/dev/net/tun`, and save a rendered preview with `check <mode>`.
- **Startup readiness** checks for listener and routing conflicts, then waits for meow’s listeners before attaching capture hooks.
- **Safe restart** validates edits before stopping meow, keeps the current routing mode, and attempts rollback if the new start fails.
- **Recovery snapshot** records the config and mode after a successful start and supports `recover --check` and `recover`.
- **Opt-in boot startup** makes one background attempt from `recovery.yaml` and the saved core after the LAN gets an IPv4 address.
- **Crash cleanup** journals routing changes and removes meow’s capture rules when the core exits, without respawning it.
- **Diagnostics** report the running mode and capture status, show or follow core logs, and record boot diagnostics separately.
- **Verified bootstrap** installs meowctl and its templates from GitHub or a local bundle and seeds the example only when no editable config exists.
- **Meowctl self-update** accepts the latest release or an explicit tag, verifies the bundle checksum, and renders the installed config before activation.
- **Core install and update** select an ARM64 or ARMv7 musl build, verify its SHA-256, and switch the saved release after staging the archive.
- **Offline core startup** unpacks the saved compressed archive into `/tmp/meowctl` after reboot.
- **Configurable downloads and paths** support an HTTPS release mirror, a custom core binary, an alternate LAN interface, and directory overrides.
- **Encrypted DNS** supports DoT and DoH over HTTP/1.1 in the custom core.
- **Dashboard download** lets the custom core fetch a configured ZIP, with Zashboard preconfigured in the example.
- **Uninstall and purge** remove meowctl and its managed state, with `--purge` also removing the editable config, recovery snapshot, and standard provider caches.
- **Automatic meowctl releases** test the packaged bundle and lifecycle before publishing a numbered build for each qualifying push to `main`.
- **Automatic core builds** check upstream releases daily, validate both ARM builds under QEMU, and publish the latest version in `latest.txt`.

## Install

Run as root on the router:

```sh
(
  installer=$(mktemp /tmp/meowctl-bootstrap.XXXXXX) || exit 1
  trap 'rm -f "$installer"' EXIT
  url=https://github.com/steveqx/meowctl/releases/latest/download/install.sh
  mirror=${RELEASE_PROXY-https://v4.gh-proxy.org/}
  if [ -z "$mirror" ] || ! curl -fsSL -o "$installer" "$mirror$url"; then
    curl -fsSL -o "$installer" "$url" || exit 1
  fi
  sh "$installer"
)
```

If the router has neither `curl` nor an HTTPS-capable `wget`, use the [local-file installation steps](docs/router.md#install-from-local-files).

The installer verifies its release bundle and installs `/data/meowctl/meowctl` with its templates. Replace the provider URL placeholder in `/data/meowctl/config.yaml`, then install the core and check and start a supported mode.

```sh
cd /data/meowctl
./meowctl install
./meowctl check tproxy
./meowctl start tproxy
```

Use `tun` or `redir` if the router lacks TPROXY support. See [the router guide](docs/router.md) for mode selection, configuration, and local installation.

## Manage

Run these commands from `/data/meowctl`, or call `/data/meowctl/meowctl` from any directory.

| Command | Action |
| --- | --- |
| `./meowctl self-update [tag]` | Update meowctl and its `templates/` directory from the `steveqx/meowctl` releases. |
| `./meowctl install [tag]` | Install the custom core for this router from the `steveqx/meowctl` core releases, or reuse the installed core. |
| `./meowctl update [tag]` | Update the custom core from the `steveqx/meowctl` core releases. |
| `./meowctl restart` | Apply staged changes to the running gateway. |
| `./meowctl boot status` | Check startup at reboot. See the [router guide](docs/router.md#startup-at-reboot) for enabling or disabling it. |
| `./meowctl uninstall [--purge]` | Stop and remove meowctl. Use `--purge` to also remove its config and standard provider directories. |

## Publish a release

Push changes to `main`. A push that changes meowctl, its templates, the packaging scripts, the tests, or the publish workflow triggers one release build. If the push contains several commits, the workflow builds the last commit in the push.

The workflow runs the lifecycle tests, verifies the bundle SHA-256, and publishes the four meowctl assets. It generates the tag from the Actions run number, for example `v0.2.42`, and attaches it to the commit it built. Run `./meowctl self-update` on a router to install the latest published build, or pass a tag to select a specific build.

To build the same assets locally for testing:

```sh
sh scripts/package-release.sh v0.2.42 /tmp/meowctl-v0.2.42
```

## ARM musl core builds

GitHub Actions checks the latest stable `meow-rs` release daily at 02:18 China Standard Time (18:18 UTC). If its `core-vX.Y.Z` release is missing, the workflow builds the upstream tag for `aarch64-unknown-linux-musl` and `armv7-unknown-linux-musleabihf` and publishes both archives and SHA-256 files in a regular release.

Once the upstream release has both published router builds, the core workflow records its version in `latest.txt` on the `meow-rs-index` branch. `meowctl update` and a fresh `meowctl install` read that file when you omit the tag. Run **Build ARM musl cores** without a tag to initialize the index from the existing core release or build the latest upstream release if needed. The meowctl installer and `self-update` use GitHub’s **Latest** release for meowctl builds.

The custom core includes DoT, DoH over HTTP/1.1, and external dashboard auto-download. Before publishing, the workflow runs each binary under QEMU, checks its reported upstream version, and validates all three rendered routing modes with encrypted DNS configured.

To rebuild a published core, delete its GitHub release and run **Build ARM musl cores** manually with the same upstream tag. After publication, `./meowctl update <tag>` compares the new published checksum with the saved archive, so it picks up a changed binary under the same version.
