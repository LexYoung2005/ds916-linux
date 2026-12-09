#!/usr/bin/env python3
"""Allow this desktop user's primary group to read CPU package energy only."""
import argparse
import os
from pathlib import Path
import pwd
import subprocess


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--uid', type=int, required=True)
    args = parser.parse_args()
    if os.geteuid() != 0 or args.uid < 1000:
        parser.error('Run with sudo and the non-root desktop user UID')
    user = pwd.getpwuid(args.uid)
    gid = user.pw_gid
    rule = ('# DS916: read-only CPU package energy for the desktop user group.\n'
            f'SUBSYSTEM=="powercap", KERNEL=="intel-rapl:*", ATTR{{name}}=="package-*", '
            f'RUN+="/usr/bin/chgrp {gid} /sys%p/energy_uj", '
            'RUN+="/usr/bin/chmod 0440 /sys%p/energy_uj"\n')
    destination = Path('/etc/udev/rules.d/90-ds916-cpu-power.rules')
    destination.write_text(rule)
    destination.chmod(0o644)
    count = 0
    for directory in Path('/sys/class/powercap').glob('intel-rapl:*'):
        if (directory / 'name').read_text().strip().startswith('package-'):
            path = directory / 'energy_uj'
            os.chown(path, 0, gid)
            os.chmod(path, 0o440)
            count += 1
    subprocess.run(['/usr/bin/udevadm', 'control', '--reload-rules'], check=True)
    print(f'Installed read-only access to {count} package energy counter(s) for {user.pw_name}.')


if __name__ == '__main__':
    main()
