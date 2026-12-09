# DS916 Linux

Linux monitor and visual theme editor for the **Jonsbo DS916** USB sensor panel.
Community project · MIT licensed · Python 3.10+ · 中文说明见下方

Verified on Ubuntu 22.04 / GNOME / Python 3.10, AMD Ryzen, two NVIDIA GPUs and
**VMAXB16 firmware, 462×1920**. Other firmware is not verified: the transport
refuses unknown identities and unexpected screen sizes.

## Features

- Native GTK control window, application-list entry and login autostart.
- Identity-checked raw JPEG transmission at approximately 6 FPS.
- Linux CPU temperature, load, frequency, package power and RAM metrics.
- Two independent NVIDIA GPUs: temperature, load, board power, fan % and VRAM.
- Optional PSU output/efficiency from [MSI PSU Monitor](https://github.com/LexYoung2005/msi-psu-monitor).
- DS916 visual Theme Builder: drag/resize, layers, fonts, bars, rings, graphs,
  text, clocks, images and GIFs. Default template has 53 editable layers.
- Dynamic backend preview (~6 FPS), independent one-second clock updates,
  draft/apply/restore and `.ds916theme` import/export.
- Original generated background; no vendor artwork, firmware or Windows binaries.

## Install

On Ubuntu/Debian with a graphical desktop and systemd user services:

```bash
sudo apt update
sudo apt install python3 python3-pil python3-psutil python3-serial python3-gi \
  gir1.2-gtk-3.0 fontconfig fonts-dejavu-core fonts-liberation \
  desktop-file-utils gnome-terminal
git clone https://github.com/LexYoung2005/ds916-linux.git
cd ds916-linux
python3 install_linux.py
```

Run the installer **as your desktop user, without sudo**. It generates the default
background, installs in `~/.local/share/ds916-linux/app/`, adds **DS916 副屏** to
applications, and enables monitor/editor user services for login autostart.
Open **DS916 副屏 → 主题编辑器**, or <http://127.0.0.1:9166/> locally.

Serial access is required. On distributions using `dialout`:

```bash
sudo usermod -aG dialout "$USER"
```

Log out and back in after changing groups. VID:PID `33c3:f101` is auto-detected.
The installed `DS916-DualGPU.config.json` controls port, orientation, rotation,
refresh interval and JPEG quality. Restart the monitor after changing it.

## Editing

Choose a sensor on the left, drag/resize layers in the center and edit properties
on the right. Save draft does not change the panel. Live preview plays the draft
with the same Linux renderer and live sensors; apply validates and activates it
at the next frame boundary. Restore returns to the built-in layout, keeping the
draft. Import/export uses `.ds916theme` JSON with embedded images/fonts.

Horizontal 1920×462 and vertical 462×1920 layouts work; transmission always uses
native 462×1920 JPEGs. Browser fonts can differ slightly: check the backend live
preview. Graphs accumulate actual samples while the renderer runs.
ZIP themes, MP4/video, Windows HWiNFO index mapping and AI generation are unsupported.

## Sensors and permissions

CPU watts use Linux powercap energy deltas. **授权 CPU 功耗读取** in the control
window opens a terminal for sudo and installs a udev rule granting your primary
group read access (`0440`) to package energy counters, including after reboot.
It does not modify CPU power limits or frequency. Other sensors work without it.

NVIDIA fan readings are **percent, not RPM**. VRAM is converted from MiB to GiB
(the existing editor unit label says GB). Unavailable readings show `--`.
PSU data requires a fresh connected MSI PSU Monitor cache; CPU/GPU watts are
never summed to impersonate PSU total output. No Windows/HWiNFO service is needed.

The editor listens only on loopback, checks Host/Origin/session token on writes,
and reads the monitor's cache without opening the serial device. Do not expose
it through a public proxy. Only one program should own the serial port.

## Services and files

```bash
systemctl --user status ds916-monitor.service ds916-editor.service
systemctl --user restart ds916-monitor.service
systemctl --user stop ds916-monitor.service
```

Closing the GTK window leaves monitoring running. Stopping transmission can
make the screen return to the manufacturer logo. Themes live in
`~/.config/ds916-linux/`: `draft-theme.json`, `active-theme.json` and
`previous-theme.json`. Logs/state: `~/.cache/ds916-linux/`. Continuous GTK preview
frames use `$XDG_RUNTIME_DIR` to avoid constant disk writes.

Disable autostart and remove the installed app, keeping themes:

```bash
systemctl --user disable --now ds916-monitor.service ds916-editor.service
rm -f ~/.config/systemd/user/ds916-monitor.service ~/.config/systemd/user/ds916-editor.service
rm -f ~/.local/share/applications/io.local.DS916Monitor.desktop
rm -rf ~/.local/share/ds916-linux/app
systemctl --user daemon-reload
```

If CPU access was enabled, remove `/etc/udev/rules.d/90-ds916-cpu-power.rules`
with sudo and reload udev rules to remove persistent permission changes.
Existing counter permissions reset at the next boot.

## Tests and protocol

```bash
python3 create_background.py
python3 -m unittest -v test_ds916.py test_themes.py
python3 DS916-DualGPU-Community.py --preview-landscape /tmp/ds916-preview.jpg
```

17 tests check framing, identity rejection, missing/stale metrics, CPU frequency
units, stable clock placement, theme validation/fallback, preview/save/apply/
restore, local request authorization and changing animated preview frames.
Tests do not open a physical serial device.

Handshake: `F0 A5 5A 0F`. Verified VMAXB16 firmware accepts **bare JPEG** after
its identity reply; the older 60-byte community envelope is not used.
No firmware flashing or device configuration writes are implemented.

## 中文说明

乔思伯 DS916 副屏 Linux 社区版：后台监控、GTK 控制窗口、拖拽主题编辑器。
支持 CPU、内存、两张 NVIDIA 显卡，以及 MSI PSU Monitor 的总输出功率/效率。

安装系统依赖后，以普通桌面用户运行 `python3 install_linux.py`。应用列表
搜索 **DS916 副屏**，点击 **主题编辑器**；服务随用户登录自动启动。
串口权限不足时加入 `dialout` 并重新登录；CPU 功耗可在控制窗口单独授权。

先点 **实屏预览** 查看 GIF、时钟和实时数据，再点 **应用到副屏**。
**保存草稿** 不改变屏幕；**恢复原 DS916** 回到内置布局，保留草稿。
已验证 VMAXB16 / 462×1920；其他固件需先核对协议。显卡风扇单位是百分比。

## License and credits

MIT. The visual editor derives from
[Mike Novotny's sensor-panel](https://github.com/mike-novotny/sensor-panel),
whose README declares MIT. Attribution and protocol references are in
[LICENSE](LICENSE) and [THIRD_PARTY.md](THIRD_PARTY.md).
