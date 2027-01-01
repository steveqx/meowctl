import hashlib
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import time
import unittest


PROJECT = Path(__file__).resolve().parents[1]
MOCK_ROUTER = r'''
id() { printf '0\n'; }
stat() { printf '0:700\n'; }
uname() { printf 'armv7l\n'; }
download() {
	printf '%s\n' "$1" >> "$TEST_ROOT/downloads"
	cp "$TEST_ROOT/assets/${1##*/}" "$2"
}
tar() {
	case $1 in *J*) [ "${TEST_NO_XZ:-0}" = 0 ] || return 1 ;; esac
	command tar "$@"
}
boot_enabled() { [ "${TEST_BOOT:-0}" = 1 ]; }
check_start_conditions() { :; }
ready() { [ "${TEST_NOT_READY:-0}" = 0 ] && alive; }
capture_present() { [ -e "$TEST_ROOT/network.nat-hook" ]; }
ip() {
	case "$*" in
		*-4\ addr\ show*) printf '%s\n' '    inet 192.0.2.1/24 scope global br-lan' ;;
	esac
}
validate_config() {
	read_config_header "$1" || die 'invalid test recovery config'
	ensure_binary
	if [ "${TEST_HOLD_COMMAND:-0}" = 1 ]; then
		: > "$TEST_ROOT/command-held"
		while [ ! -e "$TEST_ROOT/release-command" ]; do sleep 0.1; done
	fi
}
configure_firewall() {
	: > "$TEST_ROOT/network.nat-hook"
	if [ "${TEST_INTERRUPT_START:-0}" = 1 ]; then kill -KILL "$$"; fi
	if grep -q '# fail the next configuration' "$ACTIVE"; then return 1; fi
	[ "$mode" = redir ] || : > "$TEST_ROOT/network.capture-hook"
}
remove_firewall() {
	if [ -f "$TEST_ROOT/block-first-cleanup" ]; then
		rm -f "$TEST_ROOT/block-first-cleanup"
		return 1
	fi
	rm -f "$TEST_ROOT"/network.*
}
if [ "${TEST_INTERRUPT_RELEASE:-0}" = 1 ]; then
	mv() {
		if [ "${3:-}" = "$CORE_RELEASE" ]; then kill -KILL "$$"; fi
		command mv "$@"
	}
fi
'''

FLOCK_FALLBACK = '''
import fcntl
import sys
import time

fd = int(sys.argv[-1])
deadline = time.monotonic() + (float(sys.argv[2]) if sys.argv[1] == "-w" else 0)
while True:
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        break
    except BlockingIOError:
        if time.monotonic() >= deadline:
            sys.exit(1)
        time.sleep(0.01)
'''


class RouterLifecycle(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory(prefix='meowctl-test-')
        self.addCleanup(workspace.cleanup)
        self.root = Path(workspace.name)
        self.runtime = self.root / 'run'
        self.release = self.root / 'releases'
        self.assets = self.root / 'assets'
        self.assets.mkdir()
        self.launcher = self.root / 'meowctl'
        shutil.copytree(PROJECT / 'templates', self.root / 'templates')
        self.config = self.root / 'config.yaml'
        shutil.copy(PROJECT / 'templates/config.example.yaml', self.config)
        self.env = dict(os.environ, MEOWCTL_DIR=str(self.root), MEOW_DIR=str(self.root / 'core'),
                        MEOW_RUN_DIR=str(self.runtime), TEST_ROOT=str(self.root), MEOW_LAN_IF='br-lan', MEOW_WAIT='5')
        self.env.pop('MEOW_BIN', None)
        mock = MOCK_ROUTER
        if not Path('/proc/self/stat').exists():
            mock += r'''
process_birth() {
	kill -0 "$1" 2>/dev/null || return 1
	printf '%s\n' "$1"
}
'''
        if not shutil.which('flock'):
            tools = self.root / 'bin'
            tools.mkdir()
            self.executable(tools / 'flock', f'#!{sys.executable}\n{FLOCK_FALLBACK}')
            self.env['PATH'] = f'{tools}:{self.env["PATH"]}'
        source = (PROJECT / 'meowctl').read_text()
        dispatch = '\ninterrupted=0\nsettings\n'
        self.assertEqual(source.count(dispatch), 1)
        self.launcher.write_text(source.replace(dispatch, f'\n{mock}{dispatch}'))
        self.core = self.root / 'test-core'
        self.executable(self.core, '''#!/bin/sh
printf 'mock core started\\n'
exec sleep 120
''')
        self.addCleanup(self.stop_mock_core)

    @staticmethod
    def executable(path, text):
        path.write_text(text)
        path.chmod(0o755)

    def cli(self, *args, code=0, **env):
        result = subprocess.run(['sh', self.launcher, *args], env={**self.env, **env},
                                text=True, capture_output=True, timeout=20)
        self.assertEqual(result.returncode, code, (args, result.stdout, result.stderr))
        return result

    def stop_mock_core(self):
        if (self.runtime / 'process.state').exists():
            self.cli('stop', MEOW_BIN=str(self.core))

    def wait_for(self, condition):
        deadline = time.monotonic() + 6
        while time.monotonic() < deadline:
            if condition():
                return
            time.sleep(0.05)
        log = self.runtime / 'meow.log'
        self.fail(f'timed out waiting for mock gateway\n{log.read_text()[-1500:] if log.exists() else ""}')

    def make_release(self, version, compression='gz'):
        asset = f'meow-{version}-armv7-unknown-linux-musleabihf'
        binary = self.assets / f'{asset}.meow'
        self.executable(binary, f'''#!/bin/sh
if [ "${{1:-}}" = --version ]; then
    printf 'meow {version[1:]}\\n'
    exit 0
fi
exec sleep 120
''')
        archive = self.assets / f'{asset}.tar.{compression}'
        with tarfile.open(archive, f'w:{compression}') as bundle:
            bundle.add(binary, arcname=f'{asset}/meow')
        checksum = hashlib.sha256(archive.read_bytes()).hexdigest()
        archive.with_suffix(f'.{compression}.sha256').write_text(f'{checksum}  {archive.name}\n')
        return checksum

    def test_interrupted_core_commit_keeps_previous_archive(self):
        first = self.make_release('v0.32.0')
        second = self.make_release('v0.32.1', 'xz')
        self.cli('install', 'v0.32.0')
        self.cli('update', 'v0.32.1', TEST_INTERRUPT_RELEASE='1', code=-signal.SIGKILL)
        self.assertIn(first, (self.release / 'current.release').read_text())
        self.assertIn('meow 0.32.0', self.cli('install').stdout)
        self.cli('update', 'v0.32.1')
        self.assertEqual(list(self.release.glob('*.tar.*')), [self.release / f'meow-core-{second}.tar.xz'])
        (self.runtime / 'meow').unlink()
        self.assertIn('meow 0.32.1', self.cli('install').stdout)

    def test_core_install_and_update_use_the_meow_rs_index(self):
        index = self.assets / 'latest.txt'
        downloads = self.root / 'downloads'
        for command, tag in [('install', 'v0.32.0'), ('update', 'v0.32.1')]:
            with self.subTest(command=command):
                checksum = self.make_release(tag)
                self.make_release(tag, 'xz')
                index.write_text(f'{tag}\n')
                downloads.write_text('')
                self.assertIn(f'meow {tag[1:]}', self.cli(command, TEST_NO_XZ='1').stdout)
                asset = f'https://github.com/steveqx/meowctl/releases/download/core-{tag}/meow-{tag}-armv7-unknown-linux-musleabihf.tar.gz'
                self.assertEqual(downloads.read_text().splitlines(), [
                    'https://raw.githubusercontent.com/steveqx/meowctl/meow-rs-index/latest.txt',
                    f'{asset}.sha256', asset,
                ])
                self.assertIn(checksum, (self.release / 'current.release').read_text())

    def test_xz_core_replaces_legacy_gzip_cache(self):
        tag = 'v0.32.1'
        self.make_release(tag)
        self.cli('install', tag, TEST_NO_XZ='1')
        record = self.release / 'current.release'
        record.write_text(record.read_text().replace('format=gz\n', ''))
        (self.runtime / 'meow').unlink()
        self.assertIn('meow 0.32.1', self.cli('install').stdout)

        checksum = self.make_release(tag, 'xz')
        self.cli('update', tag)
        self.assertIn('format=xz\n', record.read_text())
        self.assertEqual(list(self.release.glob('*.tar.*')), [self.release / f'meow-core-{checksum}.tar.xz'])

    def test_core_falls_back_when_xz_archive_is_unavailable(self):
        tag = 'v0.32.1'
        checksum = self.make_release(tag)
        self.make_release(tag, 'xz')
        next(self.assets.glob('*.tar.xz')).unlink()
        result = self.cli('install', tag)
        self.assertIn('XZ download failed; trying gzip', result.stderr)
        self.assertEqual(list(self.release.glob('*.tar.*')), [self.release / f'meow-core-{checksum}.tar.gz'])

    def test_invalid_or_unavailable_core_index_allows_an_explicit_tag(self):
        index = self.assets / 'latest.txt'
        self.assertIn('try an explicit tag', self.cli('install', code=1).stderr)
        index.write_text('v0.32.0\nv0.32.1\n')
        self.assertIn('invalid tag in the meow-rs core index', self.cli('install', code=1).stderr)
        self.assertFalse((self.release / 'current.release').exists())
        self.make_release('v0.32.1')
        self.assertIn('meow 0.32.1', self.cli('install', 'v0.32.1').stdout)

    def test_interrupted_rule_addition_can_be_stopped(self):
        self.cli('start', 'redir', MEOW_BIN=str(self.core), TEST_INTERRUPT_START='1', code=-signal.SIGKILL)
        self.assertTrue((self.root / 'network.nat-hook').exists())
        self.assertIn('existing session', self.cli('start', 'redir', MEOW_BIN=str(self.core), code=1).stderr)
        self.cli('stop', MEOW_BIN=str(self.core))
        self.assertEqual(list(self.root.glob('network.*')), [])

    def test_core_exit_detaches_capture_even_during_another_command(self):
        self.cli('start', 'tproxy', MEOW_BIN=str(self.core))
        self.assertIn('on br-lan', self.cli('status').stdout)
        self.assertIn('mock core started', self.cli('logs').stdout)
        check = subprocess.Popen(['sh', self.launcher, 'check', 'tproxy'], stdout=subprocess.DEVNULL,
                                 env={**self.env, 'MEOW_BIN': str(self.core), 'TEST_HOLD_COMMAND': '1'})
        try:
            self.wait_for(lambda: (self.root / 'command-held').exists())
            (self.root / 'block-first-cleanup').touch()
            pid = int((self.runtime / 'process.state').read_text().split()[0])
            os.kill(pid, signal.SIGKILL)
            self.wait_for(lambda: not (self.runtime / 'process.state').exists())
            self.assertEqual(list(self.root.glob('network.*')), [])
            self.assertIsNone(check.poll())
        finally:
            (self.root / 'release-command').touch()
            self.assertEqual(check.wait(timeout=10), 0)

    def test_readiness_timeout_leaves_no_capture(self):
        self.cli('start', 'redir', MEOW_BIN=str(self.core), TEST_NOT_READY='1', MEOW_WAIT='1', code=1)
        self.assertFalse((self.runtime / 'process.state').exists())
        self.assertEqual(list(self.root.glob('network.*')), [])

    def test_unknown_mode_is_rejected_by_start_and_check(self):
        for command in ('start', 'check'):
            with self.subTest(command=command):
                self.assertIn('choose redir, tproxy, or tun', self.cli(command, 'nope', code=1).stderr)

    def test_status_reports_gateway_details(self):
        self.cli('start', 'tproxy', MEOW_BIN=str(self.core))
        details = self.cli('status').stdout
        for expected in ('mode       tproxy on br-lan', 'process    pid ', 'core       ',
                         'ports      dns 1153, tproxy 1155', 'marks      ingress 1151, outbound 1152',
                         'routing    table 115, priority 1150', 'boot       does not start at reboot'):
            self.assertIn(expected, details)
        for removed in ('log ', 'traffic', 'dashboard'):
            self.assertNotIn(removed, details)
        self.assertNotIn('config.yaml changed', details)
        self.config.write_text(self.config.read_text() + '\n# local edit\n')
        self.assertIn('config.yaml changed since start', self.cli('status').stdout)

    def test_restart_rolls_back_to_previous_config(self):
        self.cli('start', 'redir', MEOW_BIN=str(self.core))
        active = self.root / 'core' / 'config.yaml'
        previous = active.read_bytes()
        self.config.write_text(self.config.read_text() + '\n# fail the next configuration\n')
        failed = self.cli('restart', MEOW_BIN=str(self.core), code=1)
        self.assertIn('previous config restored', failed.stderr)
        self.assertEqual(previous, active.read_bytes())
        self.assertIn('on br-lan', self.cli('status').stdout)

    def test_restart_switches_modes_and_then_keeps_the_new_mode(self):
        self.cli('start', 'redir', MEOW_BIN=str(self.core))
        self.cli('restart', 'tproxy', MEOW_BIN=str(self.core))
        self.assertIn('tproxy on br-lan', self.cli('status').stdout)
        self.cli('restart', MEOW_BIN=str(self.core))
        self.assertIn('tproxy on br-lan', self.cli('status').stdout)

    def test_firewall_reload_restores_missing_rules(self):
        self.cli('start', 'tproxy', MEOW_BIN=str(self.core))
        for hook in self.root.glob('network.*'):
            hook.unlink()
        self.cli('status', code=1)
        # The hook waits for a command that holds the lock instead of giving up.
        check = subprocess.Popen(['sh', self.launcher, 'check', 'tproxy'], stdout=subprocess.DEVNULL,
                                 env={**self.env, 'MEOW_BIN': str(self.core), 'TEST_HOLD_COMMAND': '1'})
        self.wait_for(lambda: (self.root / 'command-held').exists())
        boot = subprocess.Popen(['sh', self.launcher, '--boot'],
                                env={**self.env, 'MEOW_BIN': str(self.core), 'TEST_BOOT': '1'})
        time.sleep(0.5)
        self.assertIsNone(boot.poll())
        (self.root / 'release-command').touch()
        self.assertEqual(check.wait(timeout=10), 0)
        self.assertEqual(boot.wait(timeout=10), 0)
        self.assertIn('restoring tproxy rules on br-lan', (self.runtime / 'boot.log').read_text())
        self.assertIn('tproxy on br-lan', self.cli('status').stdout)

    def test_boot_recreates_runtime_from_disk_once_and_never_respawns(self):
        self.make_release('v0.32.1', 'xz')
        self.cli('install', 'v0.32.1')
        self.cli('start', 'redir')
        self.cli('stop')
        self.config.write_text('invalid source; boot should not render this\n')
        # A reboot clears processes and firewall rules as well as the entire runtime directory.
        shutil.rmtree(self.runtime)
        shutil.rmtree(self.assets)
        self.cli('--boot', TEST_BOOT='1')
        self.assertTrue(os.access(self.runtime / 'meow', os.X_OK))
        self.assertIn('redir active', (self.runtime / 'boot.log').read_text())
        self.assertIn('redir on br-lan', self.cli('status').stdout)
        self.cli('stop')
        self.cli('--boot', TEST_BOOT='1')
        self.assertFalse((self.runtime / 'process.state').exists())
        shutil.rmtree(self.runtime)
        (self.root / 'recovery.yaml').write_text('invalid snapshot\n')
        self.cli('--boot', TEST_BOOT='1', code=1)
        self.assertIn('invalid test recovery config', (self.runtime / 'boot.log').read_text())
        self.assertEqual(list(self.root.glob('network.*')), [])


if __name__ == '__main__':
    unittest.main()
