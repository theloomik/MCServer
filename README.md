<div align="center">

<img src="docs/images/logo.svg" width="88" alt="MCServer logo">

# MCServer

**A simple, modern way to host and manage Minecraft servers.**

[![Release](https://img.shields.io/github/v/release/theloomik/MCServer?include_prereleases&sort=semver)](https://github.com/theloomik/MCServer/releases)
[![Quality](https://github.com/theloomik/MCServer/actions/workflows/quality.yml/badge.svg?branch=dev)](https://github.com/theloomik/MCServer/actions/workflows/quality.yml)
[![Platform](https://img.shields.io/badge/platform-Windows%2010%20%7C%2011-0078D4)](#requirements)
[![License](https://img.shields.io/github/license/theloomik/MCServer)](LICENSE)

<img src="docs/images/dashboard.png" width="860" alt="MCServer running a Minecraft server: status, players, memory, CPU, uptime and the live console">

</div>

MCServer is a Windows desktop app for running Minecraft Java servers on your own PC — no command
line, no batch files. Create a server in a minute, start it with one click, and keep an eye on
players, performance and the console in one window.

## Features

- **Create in a minute** — download Paper, Purpur, Vanilla, Fabric or NeoForge, or use your own server JAR; start from a template; memory is sized for your PC.
- **Import what you have** — bring in an existing server folder; the original is never changed.
- **Run it safely** — start, stop and restart with proper saving, automatic restart after a crash, and a daily restart or commands on a schedule.
- **See what's happening** — live console with find and command suggestions, plus players, memory, CPU and uptime.
- **Manage players** — who is online, kick and ban, whitelist and operators, play time per player.
- **Play over the internet** — open the router port in one click, check it from outside, connect over IPv6, or use a free tunnel when ports stay closed.
- **Configure without a text editor** — `server.properties` with readable names, grouped and searchable; logs, crash reports and config files in one tab.
- **Worlds and backups** — create, import and switch worlds; one-click and scheduled backups, checked after creation, with safe restore.
- **Runs in the background** — keeps running in the notification area, starts with Windows if you like, notifies you when a server crashes and updates itself.
- **Feels at home** — English and Ukrainian, light and dark theme that follows Windows.

<img src="docs/images/create-server.png" width="860" alt="Creating a server: name, server download, template, memory slider and EULA">

## Requirements

- Windows 10 or 11 (64-bit)
- Java — not included; MCServer finds the Java on your PC. Minecraft 1.20.5 and newer need Java 21 or newer
  ([Eclipse Temurin](https://adoptium.net) works well).

## Get started

Download the installer from [Releases](https://github.com/theloomik/MCServer/releases), run it, and
open MCServer from the Start menu. No administrator rights needed. The
**[User guide](docs/user-guide.md)** walks through everything else.

## Links

- [User guide](docs/user-guide.md) — install, create, run, back up, troubleshoot
- [What's new](CHANGELOG.md) — changes in each release
- [Building from source](docs/building.md) — development setup, tests, app and installer builds
- [Translations](docs/translations.md) — help translate MCServer
- [Report a bug or suggest a feature](https://github.com/theloomik/MCServer/issues/new/choose)
- [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) · [MIT License](LICENSE)
