#!/usr/bin/env python3
"""Install the migrated DS916 monitor and enable its user service."""
from pathlib import Path
import shutil
import subprocess


def main():
    source = Path(__file__).resolve().parent
    from create_background import create_background
    if not (source / "ds916-background.gif").exists():
        create_background(source / "ds916-background.gif")
    destination = Path.home() / '.local/share/ds916-linux/app'
    destination.mkdir(parents=True, exist_ok=True)
    for name in ('DS916-DualGPU-Community.py', 'DS916-DualGPU.config.json', 'ds916-background.gif',
                 'linux_sensors.py', 'ds916_transport.py', 'ds916_control.py',
                 'install_cpu_power_access.py', 'authorize_cpu_power.sh', 'theme_engine.py', 'default_theme.py',
                 'editor_server.py', 'theme_builder.html', 'linux_editor.js'):
        shutil.copy2(source / name, destination / name)
    unit = Path.home() / '.config/systemd/user/ds916-monitor.service'
    unit.parent.mkdir(parents=True, exist_ok=True)
    unit.write_text('[Unit]\nDescription=DS916 Linux DS916 dual-GPU monitor\n\n'
                    '[Service]\nType=simple\n'
                    f'ExecStart=/usr/bin/python3 "{destination / "DS916-DualGPU-Community.py"}"\n'
                    'Restart=on-failure\nRestartSec=3\nTimeoutStopSec=8\n\n'
                    '[Install]\nWantedBy=default.target\n')
    editor = unit.with_name('ds916-editor.service')
    editor.write_text('[Unit]\nDescription=DS916 Linux local theme editor\n\n'
                     '[Service]\nType=simple\n'
                     f'ExecStart=/usr/bin/python3 "{destination / "editor_server.py"}"\n'
                     'Restart=on-failure\nRestartSec=3\n\n[Install]\nWantedBy=default.target\n')
    applications = Path.home() / '.local/share/applications'
    applications.mkdir(parents=True, exist_ok=True)
    desktop = applications / 'io.local.DS916Monitor.desktop'
    desktop.write_text('[Desktop Entry]\nType=Application\nName=DS916 副屏\n'
                       f'Exec=/usr/bin/python3 "{destination / "ds916_control.py"}"\n'
                       'Icon=video-display\nTerminal=false\nCategories=System;Monitor;\n')
    subprocess.run(['desktop-file-validate', str(desktop)], check=True)
    subprocess.run(['update-desktop-database', str(applications)], check=True)
    subprocess.run(['systemctl', '--user', 'daemon-reload'], check=True)
    subprocess.run(['systemctl', '--user', 'enable', 'ds916-monitor.service'], check=True)
    subprocess.run(['systemctl', '--user', 'enable', 'ds916-editor.service'], check=True)
    subprocess.run(['systemctl', '--user', 'restart', 'ds916-monitor.service'], check=True)
    subprocess.run(['systemctl', '--user', 'restart', 'ds916-editor.service'], check=True)
    print('Installed:', destination)
    print('Application entry:', desktop)
    print('Background service: ds916-monitor.service (login autostart enabled)')


if __name__ == '__main__':
    main()
