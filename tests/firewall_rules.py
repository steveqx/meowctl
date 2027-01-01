import os
from pathlib import Path
import subprocess
import tempfile
import unittest

PROJECT = Path(__file__).resolve().parents[1]
EXCLUDE = ('0.0.0.0/8 10.0.0.0/8 100.64.0.0/10 127.0.0.0/8 169.254.0.0/16 172.16.0.0/12 '
           '192.168.0.0/16 224.0.0.0/4 240.0.0.0/4').split()


def bypass(chain):
    return [f'-A {chain} -m addrtype --dst-type LOCAL -j RETURN', *(f'-A {chain} -d {net} -j RETURN' for net in EXCLUDE)]


NAT = [
    '*nat', ':MEOW_GW_NAT - [0:0]', '-A MEOW_GW_NAT -m mark --mark 1152 -j RETURN',
    '-A MEOW_GW_NAT -m addrtype --dst-type BROADCAST,MULTICAST -j RETURN',
    '-A MEOW_GW_NAT -p udp --dport 53 -j REDIRECT --to-ports 1153',
    '-A MEOW_GW_NAT -p tcp --dport 53 -j REDIRECT --to-ports 1153',
]
NAT_HOOK = ['-I PREROUTING -i br-lan -j MEOW_GW_NAT', 'COMMIT']


def mangle(action):
    rules = ['*mangle', ':MEOW_GW_ROUTE - [0:0]', '-A MEOW_GW_ROUTE -m mark --mark 1152 -j RETURN', *bypass('MEOW_GW_ROUTE')]
    for proto in ('udp', 'tcp'):
        rules += [f'-A MEOW_GW_ROUTE -p {proto} --dport 53 -j RETURN', f'-A MEOW_GW_ROUTE -p {proto} {action}']
    return rules + ['-I PREROUTING -i br-lan -j MEOW_GW_ROUTE', 'COMMIT']


EXPECTED = {
    'redir': NAT + bypass('MEOW_GW_NAT') + ['-A MEOW_GW_NAT -p tcp -j REDIRECT --to-ports 1154'] + NAT_HOOK,
    'tproxy': NAT + NAT_HOOK + mangle('-j TPROXY --on-port 1155 --tproxy-mark 1151/0xffffffff'),
    'tun': NAT + NAT_HOOK + mangle('-j MARK --set-mark 1151') + [
        '*filter', ':MEOW_GW_FORWARD - [0:0]',
        '-A MEOW_GW_FORWARD -i br-lan -o meow0 -m mark --mark 1151 -j ACCEPT',
        '-A MEOW_GW_FORWARD -i meow0 -o br-lan -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT',
        '-I FORWARD -j MEOW_GW_FORWARD', 'COMMIT',
    ],
}

STUBS = r'''
ipt() {
	case "$*" in
		'-t nat -S') printf '%s\n' '-P PREROUTING ACCEPT' '-N MEOW_GW_NAT' '-N zone_lan_prerouting' \
			'-A PREROUTING -i br-lan -j MEOW_GW_NAT' '-A PREROUTING -j zone_lan_prerouting' \
			'-A MEOW_GW_NAT -p udp -m udp --dport 53 -j REDIRECT --to-ports 1153' ;;
		'-t mangle -S') printf '%s\n' '-P PREROUTING ACCEPT' '-N MEOW_GW_ROUTE' \
			'-A PREROUTING -i br-lan -j MEOW_GW_ROUTE' '-A MEOW_GW_ROUTE -p tcp -j MARK --set-xmark 0x47f/0xffffffff' ;;
		'-t filter -S') printf '%s\n' '-P FORWARD ACCEPT' '-A FORWARD -j forwarding_rule' ;;
		*) return 1 ;;
	esac
}
ip() {
	case "$*" in
		'-4 rule show')
			# Two duplicate capture rules, minus those already deleted.
			printf '%s\n' '0:	from all lookup local' '1150:	from all lookup 1150'
			deleted=$(grep -c 'rule del' "$TEST_ROOT/calls" 2>/dev/null) || deleted=0
			while [ "$deleted" -lt 2 ]; do
				printf '%s\n' '1150:	from all fwmark 0x47f iif br-lan lookup 115'
				deleted=$((deleted + 1))
			done ;;
		'-4 route show table 115') printf '%s\n' 'local default dev lo scope host' ;;
		*) printf 'ip %s\n' "$*" >> "$TEST_ROOT/calls" ;;
	esac
}
'''


class FirewallRules(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory(prefix='meowctl-firewall-test-')
        self.addCleanup(workspace.cleanup)
        self.root = Path(workspace.name)
        source = (PROJECT / 'meowctl').read_text()
        dispatch = '\ncase ${1:-} in\n'
        self.assertEqual(source.count(dispatch), 1)
        self.functions = source[:source.index(dispatch)]
        tools = self.root / 'bin'
        tools.mkdir()
        # Shells such as dash cannot define a function named iptables-restore.
        restore = tools / 'iptables-restore'
        restore.write_text('#!/bin/sh\n{ printf \'restore %s\\n\' "$*"; cat; } >> "$TEST_ROOT/calls"\n')
        restore.chmod(0o755)
        self.env = dict(os.environ, MEOWCTL_DIR=str(self.root), TEST_ROOT=str(self.root),
                        PATH=f'{tools}:{os.environ["PATH"]}')

    def run_functions(self, commands):
        script = f'{self.functions}\n{STUBS}\ninterrupted=0\n{commands}\n'
        result = subprocess.run(['sh', '-c', script, 'meowctl'], env=self.env, text=True,
                                capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def test_firewall_rules_for_each_mode(self):
        for mode, expected in EXPECTED.items():
            with self.subTest(mode=mode):
                proxy = {'redir': 1154, 'tproxy': 1155, 'tun': 0}[mode]
                output = self.run_functions(
                    f'mode={mode} LAN=br-lan proxy_port={proxy} dns_port=1153 outbound_mark=1152 device=meow0\n'
                    'firewall_rules')
                self.assertEqual(output.splitlines(), expected)

    def test_remove_firewall_clears_owned_rules_only(self):
        self.run_functions('remove_firewall')
        self.assertEqual((self.root / 'calls').read_text().splitlines(), [
            'restore -w 3 --noflush', '*nat', '-D PREROUTING -i br-lan -j MEOW_GW_NAT',
            '-F MEOW_GW_NAT', '-X MEOW_GW_NAT', 'COMMIT',
            'restore -w 3 --noflush', '*mangle', '-D PREROUTING -i br-lan -j MEOW_GW_ROUTE',
            '-F MEOW_GW_ROUTE', '-X MEOW_GW_ROUTE', 'COMMIT',
            'ip -4 rule del pref 1150 lookup 115', 'ip -4 rule del pref 1150 lookup 115',
            'ip -4 route flush table 115',
        ])


if __name__ == '__main__':
    unittest.main()
