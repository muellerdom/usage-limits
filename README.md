# Usage Limits

A native macOS menu bar app for Antigravity, Codex and Claude Code. The three logos show weekly quota remaining, from red through yellow to green. Gray means there is no current weekly reading. Hover for percentages or click to see all reported pools, reset countdowns and shorter windows.

When a service reports several weekly pools, its logo shows the lowest known percentage. This keeps shared model limits together. An expired window shows a dash until the service reports a new reading.

## Build and run

Requires macOS 14 or later and Xcode or its Command Line Tools with Swift 5.9 or later.

```sh
./build.sh
open "build/Usage Limits.app"
```

The script runs the quota tests, builds for the current Mac and signs the bundle locally. There are no package dependencies. Move the app to its permanent location before configuring Claude Code. To start automatically, add it to Login Items in System Settings.

## Connect your accounts

- **Antigravity** uses [agy usage --json](https://antigravity.google/docs/cli/commands/usage/). Sign in to the CLI with your Google account and verify that command returns usage groups.
- **Codex** uses the local [Codex app server](https://developers.openai.com/codex/app-server/) and its `account/rateLimits/read` request. Run `codex login` and choose ChatGPT. An API key alone may have no weekly allowance.
- **Claude Code** uses the [status line](https://code.claude.com/docs/en/statusline) of a signed-in subscription session. Click **Set up…** beside Claude Code and choose **Copy settings**. Merge the copied entry into `~/.claude/settings.json`, preserving other keys. Restart Claude Code and use it to receive the first reading. The app does not edit your settings.

If you already have a custom Claude status line, keep it and pass a copy of its JSON input to the app from your existing script. For example, with the app installed in Applications, use this Bash snippet before your script consumes stdin.

```bash
input=$(cat)
printf '%s' "$input" | "/Applications/Usage Limits.app/Contents/MacOS/UsageLimits" --claude-status
exec <<< "$input"
```

The standalone hook produces no terminal text. Remove the hook if you uninstall the app. Claude readings update when Claude Code provides quota data. The app checks the local snapshot every 30 seconds. An idle session may show an older reading. Antigravity and Codex refresh every five minutes and after wake. The refresh button checks all three sources immediately.

## Troubleshooting and privacy

The app looks in `~/.local/bin`, `/opt/homebrew/bin`, `/usr/local/bin` and its inherited PATH. Apps launched from Finder may have a different PATH from your shell. Run the following from the repository to check availability without printing account details.

```sh
"build/Usage Limits.app/Contents/MacOS/UsageLimits" --check
"build/Usage Limits.app/Contents/MacOS/UsageLimits" --verify-icons
```

Provider CLIs handle network requests and sign-in. Usage Limits doesn't read token files or send prompts. Only Claude percentages and reset timestamps are saved by the app, in `~/Library/Caches/UsageLimits/claude.json`. The app ignores other status line fields.

Service icons come from [Lobe Icons](https://github.com/lobehub/lobe-icons), with SVG dimensions and fill normalized for AppKit. See [the included MIT license](Resources/LobeHub-LICENSE.txt). Trademarks belong to their respective owners.
