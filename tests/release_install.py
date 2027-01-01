import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from router_lifecycle import FLOCK_FALLBACK, PROJECT


class ReleaseInstall(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        workspace = tempfile.TemporaryDirectory(prefix='meowctl-bundles-')
        cls.addClassCleanup(workspace.cleanup)
        root = Path(workspace.name)
        cls.previous = root / 'previous'
        cls.package('v0.1.99', cls.previous)
        packaged = os.environ.get('MEOWCTL_TEST_RELEASE')
        cls.latest = Path(packaged).resolve() if packaged else root / 'latest'
        if not packaged:
            cls.package('v0.2.99', cls.latest)
        cls.version = (cls.latest / 'release.txt').read_text().strip()

    @staticmethod
    def package(version, destination):
        subprocess.run(['sh', PROJECT / 'scripts/package-release.sh', version, destination],
                       check=True, capture_output=True, text=True, timeout=20)

    def setUp(self):
        workspace = tempfile.TemporaryDirectory(prefix='meowctl-release-test-')
        self.addCleanup(workspace.cleanup)
        root = Path(workspace.name)
        self.installation = root / 'installed'
        self.core = self.installation / 'core'
        self.launcher = self.installation / 'meowctl'
        self.config = self.installation / 'config.yaml'
        self.requests = root / 'http.log'
        self.remote = root / 'releases'
        self.remote.mkdir()
        shutil.copytree(self.previous, self.remote / 'v0.1.99')
        shutil.copytree(self.latest, self.remote / self.version)
        (self.remote / 'latest').symlink_to(self.version, target_is_directory=True)
        tools = root / 'bin'
        tools.mkdir()
        self.tool(tools / 'id', "printf '0\\n'")
        self.tool(tools / 'stat', "printf '0:700\\n'")
        if not shutil.which('flock'):
            flock = tools / 'flock'
            flock.write_text(f'#!{sys.executable}\n{FLOCK_FALLBACK}')
            flock.chmod(0o755)
        self.tool(tools / 'curl', r'''
set -eu
mirror=
while [ "$#" -gt 0 ]; do
    case $1 in
        -o) output=$2; shift ;;
        https://v4.gh-proxy.org/https://github.com/steveqx/meowctl/releases/*)
            mirror=mirror:; path=${1#*/releases/} ;;
        https://github.com/steveqx/meowctl/releases/*) path=${1#*/releases/} ;;
    esac
    shift
done
printf '%s\n' "$mirror$path" >> "$TEST_HTTP_LOG"
if [ -n "$mirror" ] && [ "${TEST_FAIL_MIRROR:-0}" = 1 ]; then
    printf 'partial download' > "$output"
    exit 18
fi
case $path in
    latest/download/release.txt) source=latest/release.txt ;;
    download/*) source=${path#download/} ;;
    *) exit 1 ;;
esac
cp "$TEST_RELEASES/$source" "$output"
''')
        self.env = dict(os.environ, PATH=f'{tools}:{os.environ["PATH"]}', MEOWCTL_DIR=str(self.installation),
                        MEOW_DIR=str(self.core), MEOW_RUN_DIR=str(root / 'run'), MEOW_BIN=str(root / 'test-core'),
                        MEOW_LAN_IF='br-lan', MEOW_WAIT='5', RELEASE_PROXY='',
                        TEST_HTTP_LOG=str(self.requests), TEST_RELEASES=str(self.remote))

    @staticmethod
    def tool(path, body):
        path.write_text('#!/bin/sh\n' + body + '\n')
        path.chmod(0o755)

    def run_shell(self, *args, code=0, **env):
        result = subprocess.run(['sh', *args], env={**self.env, **env},
                                text=True, capture_output=True, timeout=20)
        self.assertEqual(result.returncode, code, (args, result.stdout, result.stderr))
        return result

    def installed_files(self):
        files = [self.launcher, self.config, *sorted((self.installation / 'templates').iterdir())]
        return {file.relative_to(self.installation): file.read_bytes() for file in files}

    def test_published_installer_downloads_and_installs_its_exact_bundle(self):
        self.run_shell(self.latest / 'install.sh')
        self.assertEqual(self.requests.read_text().splitlines(), [f'download/{self.version}/meowctl.tar.gz'])
        self.assertEqual(self.run_shell(self.launcher, 'version').stdout.strip(), self.version)
        self.assertTrue(os.access(self.launcher, os.X_OK))
        self.assertEqual(self.config.read_bytes(), (PROJECT / 'templates/config.example.yaml').read_bytes())
        for template in (PROJECT / 'templates').iterdir():
            self.assertEqual((self.installation / 'templates' / template.name).read_bytes(), template.read_bytes())

    def test_published_installer_uses_the_default_mirror(self):
        del self.env['RELEASE_PROXY']
        self.run_shell(self.latest / 'install.sh')
        self.assertEqual(self.requests.read_text().splitlines(), [f'mirror:download/{self.version}/meowctl.tar.gz'])
        self.assertEqual(self.run_shell(self.launcher, 'version').stdout.strip(), self.version)

    def test_mirror_failure_falls_back_during_bootstrap_and_self_update(self):
        del self.env['RELEASE_PROXY']
        self.run_shell(self.previous / 'install.sh', TEST_FAIL_MIRROR='1')
        bundle = 'download/v0.1.99/meowctl.tar.gz'
        self.assertEqual(self.requests.read_text().splitlines(), [f'mirror:{bundle}', bundle])
        self.requests.unlink()
        self.run_shell(self.launcher, 'self-update', TEST_FAIL_MIRROR='1')
        bundle = f'download/{self.version}/meowctl.tar.gz'
        paths = ['latest/download/release.txt', f'{bundle}.sha256', bundle]
        self.assertEqual(self.requests.read_text().splitlines(), [url for path in paths for url in (f'mirror:{path}', path)])
        self.assertEqual(self.run_shell(self.launcher, 'version').stdout.strip(), self.version)

    def test_installed_bundle_renders_each_routing_mode(self):
        self.run_shell(self.latest / 'install.sh', self.latest / 'meowctl.tar.gz')
        config = self.config.read_text()
        marker = '# @gateway-listener@'
        custom_listener = '  - name: custom\n    type: redir\n    listen: 127.0.0.1\n    port: 8118\n'
        layouts = {
            'standalone marker': (marker, 1153),
            'existing listeners': (f'listeners:\n  {marker}\n{custom_listener.rstrip()}', 15353),
        }
        for layout, (replacement, dns_port) in layouts.items():
            updated = config.replace(marker, replacement, 1)
            self.config.write_text(updated.replace('0.0.0.0:1153', f'0.0.0.0:{dns_port}', 1))
            for mode in ('redir', 'tproxy', 'tun'):
                with self.subTest(layout=layout, mode=mode):
                    rendered = self.core / f'{mode}.yaml'
                    self.run_shell(self.launcher, '--check-update', mode, rendered)
                    text = rendered.read_text()
                    header = text.splitlines()[0].split()
                    self.assertEqual(header[2], mode)
                    self.assertEqual(header[4], str(dns_port))
                    self.assertIn(f'dns:\n  enable: true\n  listen: 0.0.0.0:{dns_port}\n', text)
                    self.assertEqual(text.splitlines().count('listeners:'), 1)
                    self.assertIn(f'listeners:\n  - name: gateway\n    type: {mode}\n', text)
                    self.assertIn('  - MATCH,DIRECT\n', text)
                    self.assertNotIn('\ntun:\n', text)
                    self.assertNotIn('@gateway-', text)
                    if mode == 'tun':
                        self.assertIn('    auto-route: false\n    dns-hijack: []\n', text)
                        self.assertIn('    device: meow-tun\n    inet4-address: 198.20.0.1/30\n', text)
                        self.assertIn('    mtu: 1500\n    udp-timeout: 60\n', text)
                    if layout == 'existing listeners':
                        self.assertIn(custom_listener, text)

    def test_renderer_rejects_incompatible_dns_settings(self):
        self.run_shell(self.latest / 'install.sh', self.latest / 'meowctl.tar.gz')
        config = self.config.read_text()
        for original, replacement, error in (
            ('listen: 0.0.0.0:1153', 'listen: 127.0.0.1:1153', 'set dns.listen to 0.0.0.0:<port>'),
            ('listen: 0.0.0.0:1153', 'listen: 0.0.0.0:0', 'dns.listen port must be between 1 and 65535'),
            ('listen: 0.0.0.0:1153', 'listen: 0.0.0.0:65536', 'dns.listen port must be between 1 and 65535'),
            ('listen: 0.0.0.0:1153', 'listen: 0.0.0.0:1155', 'dns.listen port conflicts with the tproxy listener port'),
            ('  listen: 0.0.0.0:1153\n', '', 'set dns.enable to true and dns.listen to 0.0.0.0:<port>'),
            ('dns:\n  enable: true', 'dns:\n  enable: false', 'set dns.enable to true'),
        ):
            with self.subTest(replacement=replacement):
                self.config.write_text(config.replace(original, replacement, 1))
                result = self.run_shell(self.launcher, '--check-update', 'tproxy', self.core / 'check.yaml', code=1)
                self.assertIn(error, result.stderr)

    def test_bootstrap_rejects_corrupt_bundle_before_installing(self):
        archive = self.remote / self.version / 'meowctl.tar.gz'
        with archive.open('ab') as file:
            file.write(b'corrupt')
        result = self.run_shell(self.latest / 'install.sh', archive, code=1)
        self.assertIn('SHA-256 mismatch', result.stderr)
        self.assertFalse(self.installation.exists())

    def test_self_update_preserves_local_data_and_skips_current_version(self):
        self.run_shell(self.previous / 'install.sh', self.previous / 'meowctl.tar.gz')
        config = self.config.read_bytes() + b'\n# local settings\n'
        self.config.write_bytes(config)
        snapshot = self.installation / 'recovery.yaml'
        self.run_shell(self.launcher, '--check-update', 'redir', snapshot)
        recovery = snapshot.read_bytes()
        self.assertIn(b'dns:\n  enable: true\n  listen: 0.0.0.0:1153\n', recovery)
        old_template = self.installation / 'templates' / 'previous-only.yaml'
        old_template.write_text('# older template\n')
        self.assertIn(f'updated meowctl to {self.version}', self.run_shell(self.launcher, 'self-update').stdout)
        self.assertFalse(old_template.exists())
        self.assertTrue((self.installation / 'templates' / 'redir.yaml.in').is_file())
        self.assertEqual(self.config.read_bytes(), config)
        self.assertEqual(snapshot.read_bytes(), recovery)
        self.assertEqual(self.run_shell(self.launcher, 'version').stdout.strip(), self.version)
        self.assertEqual(self.requests.read_text().splitlines(), [
            'latest/download/release.txt', f'download/{self.version}/meowctl.tar.gz.sha256',
            f'download/{self.version}/meowctl.tar.gz',
        ])
        self.requests.unlink()
        self.assertIn('already installed', self.run_shell(self.launcher, 'self-update').stdout)
        self.assertEqual(self.requests.read_text().splitlines(), ['latest/download/release.txt'])
        self.run_shell(self.launcher, 'self-update', 'v0.1.99')
        self.assertEqual(self.run_shell(self.launcher, 'version').stdout.strip(), 'v0.1.99')
        self.assertEqual(self.config.read_bytes(), config)

    def test_self_update_leaves_installation_intact_when_validation_fails(self):
        self.run_shell(self.previous / 'install.sh', self.previous / 'meowctl.tar.gz')
        before = self.installed_files()
        for failure in ('checksum', 'core validation'):
            with self.subTest(failure=failure):
                archive = self.remote / self.version / 'meowctl.tar.gz'
                shutil.copyfile(self.latest / archive.name, archive)
                if failure == 'checksum':
                    with archive.open('ab') as file:
                        file.write(b'corrupt')
                    expected = 'SHA-256 mismatch'
                else:
                    self.tool(Path(self.env['MEOW_BIN']), 'exit 1')
                    expected = 'could not validate the tproxy config'
                result = self.run_shell(self.launcher, 'self-update', self.version, code=1)
                self.assertIn(expected, result.stderr)
                self.assertEqual(self.installed_files(), before)
