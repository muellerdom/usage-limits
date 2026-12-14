<p align="center">
  <img src="Resources/usage-limits.svg" width="96" alt="">
</p>
<h1 align="center">Usage Limits</h1>

[![Desktop checks](https://github.com/muellerdom/usage-limits/actions/workflows/test.yml/badge.svg?branch=main&event=push)](https://github.com/muellerdom/usage-limits/actions/workflows/test.yml)
[![GitHub stars](https://img.shields.io/github/stars/muellerdom/usage-limits?style=flat&logo=github&color=e8a23a)](https://github.com/muellerdom/usage-limits/stargazers)
[![Last commit](https://img.shields.io/github/last-commit/muellerdom/usage-limits?logo=git&color=5c70d6)](https://github.com/muellerdom/usage-limits/commits/main/)
[![Platforms: macOS, Windows, Linux](https://img.shields.io/badge/platforms-macOS%20%7C%20Windows%20%7C%20Linux-168f82)](#install)

See how much AI quota you have left before starting your next task. Usage Limits lives in the macOS menu bar or the Windows and Linux system tray. Each logo fills from left to right with the remaining allowance.

[Install](#install) · [Arch Linux and Omarchy](#arch-linux-and-omarchy) · [Connect a provider](#connect-a-provider) · [Add a JSON feed](#add-a-json-feed) · [Privacy](#privacy-and-security) · [Tests](#tests)

## Screenshots

### macOS

<p align="center">
  <img src="docs/sample-desktop.png" width="860" alt="macOS desktop screenshot showing Usage Limits in the menu bar and the compact overview with sample quota values">
</p>

The screenshots use sample quota readings.

<details>
<summary>Menu bar and overview close-ups</summary>

<p align="center">
  <img src="docs/menu-bar.png" width="175" alt="macOS menu bar with four provider icons and percentages shown only for AGY + Claude at 19% and Codex at 13%">
</p>

<p align="center">
  <img src="docs/overview.png" width="276" alt="Compact macOS overview showing remaining weekly and five-hour quotas, reset countdowns and refresh controls">
</p>

</details>

<details>
<summary>Provider settings</summary>

<p align="center">
  <img src="docs/providers.png" width="560" alt="Provider settings with independent weekly and five-hour choices, a 13 percent threshold and automatic save confirmation">
</p>

</details>

### Windows 11

Hover over a provider logo near the clock to check the remaining quota for your selected time window.

<p align="center">
  <img src="docs/windows-tray.png" width="392" alt="Windows 11 taskbar showing the Antigravity tooltip with 72% of the weekly quota remaining">
</p>

Click the logo to see all providers and reset times. The gear opens provider settings.

<p align="center">
  <img src="docs/windows-flyout.png" width="360" alt="Windows 11 flyout with Codex selected, showing 54% weekly and 81% five-hour allowance remaining">
</p>

<details>
<summary>Windows provider settings</summary>

<p align="center">
  <img src="docs/windows-providers.png" width="430" alt="Windows settings for enabling providers, choosing quota windows and reordering tiles">
</p>

</details>

### Linux

On GNOME with AppIndicator support, Usage Limits renders all enabled provider logos and inline percentages in one top-bar strip. Clicking it opens a native GNOME top-bar menu with circular quota rings, reset countdowns, and **Settings…**. On Hyprland with Waybar, up to three logos share a tray item. A visible percentage stays with its logo in a separate item. Other Linux desktops use standard system tray icons.

<p align="center">
  <img src="docs/linux-desktop.png" width="860" alt="Ubuntu 24.04 desktop showing Usage Limits in the GNOME top bar and the open native top-bar panel menu with sample quotas">
</p>

<details>
<summary>Top bar and panel menu close-ups</summary>

<p align="center">
  <img src="docs/linux-top-bar.png" width="380" alt="Ubuntu GNOME top bar with Antigravity, Codex and Claude Code logos and percentages">
</p>

<p align="center">
  <img src="docs/linux-panel.png" width="360" alt="Native GNOME top-bar menu showing weekly and five-hour quotas, circular progress rings, reset countdowns and Settings">
</p>

</details>

<details>
<summary>Linux settings</summary>

<p align="center">
  <img src="docs/linux-providers.png" width="410" alt="Linux provider settings with weekly quotas selected and a 20% threshold">
</p>

</details>

These screenshots use sample data on Ubuntu 24.04 (GNOME). The tray and window styling depend on your desktop environment.

## Choose what you see

- **Weekly or 5 hours** — choose independently for each icon in **Providers**. The overview keeps both windows and reset countdowns visible.
- **Percentage (macOS and Linux)** — choose **Off**, **Always** or **At or below**. The default for new installs is 20%. At that setting, 20% appears and 21% stays hidden. Pick any threshold from 0 to 100. Existing macOS preferences for Off and Always are preserved.
- **AGY + Claude** — the Antigravity icon shows Gemini. The small plus identifies the separate Claude allowance reported by Antigravity. Both use one request. Claude Code has its own source.
- **Automatic updates** — enabled sources refresh every minute, with a 30-second check for Claude’s local snapshot. Opening the menu requests readings at least 15 seconds old. Use **Refresh** for an immediate check. A provider can report older data.
- **Saved settings** — use the arrows to reorder providers. A green check confirms changes. Gray indicates zero or unavailable usage. A dash means no valid reading for the selected window.

## Install

### macOS 14+ · Homebrew

Install [Homebrew](https://brew.sh/) and the Xcode Command Line Tools if needed (`xcode-select --install`). Then run:

```sh
brew tap muellerdom/usage-limits https://github.com/muellerdom/usage-limits
brew install muellerdom/usage-limits/usage-limits
open "$(brew --prefix usage-limits)/libexec/Usage Limits.app"
```

Homebrew builds and signs the app on your Mac. To update it, run `brew upgrade muellerdom/usage-limits/usage-limits`. Click the menu bar icons to see your full overview. If all providers are disabled, click the gear.

<details>
<summary>Build directly from source on macOS</summary>

Download the source with **Code → Download ZIP** on GitHub and extract it. Open a terminal in the folder containing this README. Use Xcode or the Command Line Tools with Swift 5.9 or newer.

```sh
./build.sh
open "build/Usage Limits.app"
```

You can move the app to Applications and add it to Login Items. Move it before setting up the Claude Code hook so its path stays stable.

</details>

For Windows or Linux, download and extract the source with **Code → Download ZIP**. Keep the folder in a permanent location before setting up Claude Code.

### Windows 11 · x64

Install [Python 3.13](https://www.python.org/downloads/windows/) with the Python launcher. In PowerShell, run the following from the extracted folder.

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --only-binary=:all: -r desktop\requirements.txt
.\.venv\Scripts\pythonw.exe desktop\usage_limits.py
```

Use `python.exe` instead of `pythonw.exe` to see startup errors. To keep provider logos visible beside the clock, open **^** and drag the provider icons onto the taskbar. Windows controls which icons stay visible. The client looks for native `codex.exe` and `agy.exe` on PATH. A shell alias or a standalone npm `.cmd` shim will not work.

### Linux · Ubuntu 24.04 x86-64

Run in a desktop session. On other distributions install equivalent Python, Qt platform and graphics libraries. The [Qt tray documentation](https://doc.qt.io/qtforpython-6/PySide6/QtWidgets/QSystemTrayIcon.html) describes supported desktops.

```sh
sudo apt update
sudo apt install python3-venv python3-gi libegl1 libgl1 libglib2.0-0t64 libdbus-1-3 libfontconfig1 \
  libxcb-cursor0 libxcb-icccm4 libxcb-keysyms1 libxcb-shape0 libxcb-xkb1 libxkbcommon-x11-0
python3 -m venv --system-site-packages .venv
.venv/bin/python -m pip install --only-binary=:all: -r desktop/requirements.txt
.venv/bin/python desktop/usage_limits.py --install-desktop
.venv/bin/python desktop/usage_limits.py
```

### Arch Linux and Omarchy

Run these commands from the extracted project directory. Use Arch’s system Python so Qt and PyGObject are available to the same interpreter.

```sh
sudo pacman -S --needed pyside6 qt6-svg qt6-wayland python-gobject
/usr/bin/python desktop/usage_limits.py --install-desktop
/usr/bin/python desktop/usage_limits.py
```

**Omarchy (Hyprland and Waybar)** uses the existing Waybar tray. Open the tray arrow to see hidden items. To keep the entire tray visible, replace `"group/tray-expander"` with `"tray"` in `modules-right` in `~/.config/waybar/config.jsonc` and reload Waybar. Usage Limits leaves your Waybar configuration unchanged. Choose **Off** under **Settings… → Tray percentage** for the most compact layout.

**GNOME only** requires an active AppIndicator extension for the top bar. Install `gnome-shell-extension-appindicator` with pacman, log out and back in, then run `gnome-extensions enable appindicatorsupport@rgcjonas.gmail.com` and restart Usage Limits.

If you see the overview window instead of tray icons, check that your desktop provides a system tray. If you see individual logos and detached percentages, check that the Python interpreter running Usage Limits can import `gi.repository.Gio`.

### Desktop launcher and tray

`--install-desktop` writes `~/.local/share/applications/usage-limits.desktop` so **Usage Limits** appears in application search with its icon.

On Windows, the tray shows one full-size logo per enabled provider. Click a tray icon to open the Usage Limits flyout above the clock. Each tile shows the remaining percentage for the configured window. Select a tile for reset times, or use the gear for provider settings. On Linux, click the top-bar strip (or tray icon) for the native panel menu with quota rings, reset countdowns and **Settings…**. The arrows control the order in the panel, flyout or overview. Closing the window keeps the app running when a tray is available. Use **Quit Usage Limits** to exit. If no tray is detected, keep the overview window open.

## Connect a provider

Sign in with the provider’s own tools. Enable the corresponding entry in **Providers**. On macOS **Set up…** copies the command or settings.

| Provider | Where the numbers come from | First check |
| --- | --- | --- |
| Antigravity | [Antigravity CLI usage groups](https://antigravity.google/docs/cli/commands/usage/) | Sign in with Google and run `agy usage --json`. |
| Codex | [Local app server](https://developers.openai.com/codex/app-server/), `account/rateLimits/read` | Run `codex login` and choose ChatGPT. An API key may have no weekly allowance. |
| Claude Code | [Status line input](https://code.claude.com/docs/en/statusline) from a subscription session | Set up the hook below and use Claude Code to generate a reading. |
| Custom | Local JSON file or direct HTTPS response | Open **Add Provider…** and choose [example.json](Resources/example.json). |

For multiple pools in the same group, the icon shows the lowest available percentage for its selected window. Expired readings stay unavailable until the provider supplies a new window.

### Claude Code hook

Merge the following entry into `~/.claude/settings.json`. On macOS use **Set up… → Copy settings** to get the installed path. For a Homebrew installation, use the absolute path from `command -v usage-limits` as the executable so the hook continues to work after upgrades. On Linux replace both example paths with absolute paths. On Windows use the virtual environment’s `Scripts/python.exe` and forward slashes in both absolute paths, for example `C:/Users/Alex/usage-limits/.venv/Scripts/python.exe`.

```json
{
  "statusLine": {
    "type": "command",
    "command": "\"/home/alex/usage-limits/.venv/bin/python\" \"/home/alex/usage-limits/desktop/usage_limits.py\" --claude-status"
  }
}
```

If you already use a custom status line, keep it and pass a copy of its JSON input to the command above. The hook produces no terminal text. Restart Claude Code and use it to receive the first reading. An idle session can leave an older snapshot. Remove the hook when uninstalling.

## Add a JSON feed

Give the provider a unique name. Choose a local file or paste a direct HTTPS URL. An exporter must update the data. Include either or both **remaining** percentages from 0 to 100. Reset times are optional ISO 8601 timestamps.

```json
{
  "weekly": 72,
  "fiveHour": 41,
  "weeklyReset": "2030-01-07T00:00:00Z",
  "fiveHourReset": "2030-01-01T05:00:00Z"
}
```

Choose **5 hours** if only that window is available. Files and responses are limited to 64 KiB. HTTPS feeds must return HTTP 200 without authentication, query strings or redirects. Removing a provider leaves the source untouched.

## Privacy and security

- Use trusted CLI installations and directories on PATH. The app starts the local CLI with your user permissions. It does not need your API key. Keep secrets out of feed URLs, including their paths.
- Custom HTTPS feeds contact the configured host directly. Only add feeds and local files you trust. No telemetry or separate account is required.
- macOS stores choices in preferences and Claude’s snapshot in `~/Library/Caches/UsageLimits/claude.json`. Windows uses `%LOCALAPPDATA%/UsageLimits`. Linux uses `$XDG_CONFIG_HOME/UsageLimits` or `~/.config/UsageLimits`. Settings include source paths and URLs. The Claude hook saves percentages and reset times only.

## Tests

```sh
# macOS
./build.sh
"build/Usage Limits.app/Contents/MacOS/UsageLimits" --verify-icons
# Optional live CLI check without printing account details
"build/Usage Limits.app/Contents/MacOS/UsageLimits" --check

# Linux, after installing the Qt client
.venv/bin/python desktop/test_usage.py -v
```

On Windows run `.\.venv\Scripts\python.exe desktop\test_usage.py -v`. The desktop tests use sample data, mocked HTTPS responses and an offscreen Qt window. They do not require provider accounts.

## Credits

Service logos come from [Lobe Icons](https://github.com/lobehub/lobe-icons) under the [included MIT license](Resources/LobeHub-LICENSE.txt). Trademarks belong to their owners. The Windows and Linux client uses [Qt for Python](https://pypi.org/project/PySide6-Essentials/).
