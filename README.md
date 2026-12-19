# meowctl

`meowctl` runs meow-rs as an IPv4 LAN gateway on iptables-based Xiaomi OpenWrt.

## Install

Run as root on the router:

```sh
curl -fsSL https://github.com/steveqx/meowctl/releases/latest/download/install.sh | sh
```

If the router has neither `curl` nor an HTTPS-capable `wget`, use the [local-file installation steps](docs/router.md#install-from-local-files).

The installer verifies its release bundle and installs `/data/meowctl/meowctl` with its templates. Replace the provider URL placeholder in `/data/meowctl/config.yaml`, then install the core and check and start a supported mode. For an installation that uses `/data/meow` or `/tmp/meow`, see the [migration steps](docs/router.md#migrate-an-existing-installation).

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

GitHub Actions checks the latest stable `meow-rs` release daily at 02:18 China Standard Time (18:18 UTC). If its `core-vX.Y.Z` release is missing, the workflow builds the upstream tag for `aarch64-unknown-linux-musl` and `armv7-unknown-linux-musleabihf` and publishes both archives and SHA-256 files in a regular release. `meowctl update` finds the newest core with both files for the router’s architecture. GitHub’s **Latest** label is reserved for meowctl releases so the installer and `self-update` resolve to the latest stable meowctl version.

The custom core includes DoT, DoH over HTTP/1.1, and external dashboard auto-download. Before publishing, the workflow runs each binary under QEMU, checks its reported upstream version, and validates all three rendered routing modes with encrypted DNS configured.

To rebuild a published core, delete its GitHub release and run **Build ARM musl cores** manually with the same upstream tag. After publication, `./meowctl update <tag>` compares the new published checksum with the saved archive, so it picks up a changed binary under the same version.
