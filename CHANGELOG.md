# Changelog

## 2.1.3 — 2026-12-13

### Fixed

- MCServer could run twice, and both copies could start servers and write the same files. Starting
  MCServer again now brings up the window that is already open (or in the tray).
- When the installer finds MCServer still running, it now says where to end it: the tray icon, or
  Task Manager. MCServer 2.1.0 and 2.1.1 could keep running with no window.
- Downloaded updates (about 20 MB each) were kept for good; they are removed when MCServer starts.
- In Edit server, "Optimized Java settings" sat under the collapsed Advanced heading; it is now
  next to the memory.

### Removed

- The MCServer 0.9.1 code, its build script and installer (the tag `legacy-0.9.1-audit` keeps
  them). Servers made with 0.9.1 can still be imported.

## 2.1.2 — 2026-12-12

### Fixed

- Updating from inside MCServer stopped at "MCServer is already running": closing MCServer (or Exit
  in the tray) only hid the window while the program kept running unseen. MCServer now really exits,
  and starts the downloaded installer only after it has. If you update from 2.1.0 or 2.1.1 and see
  that message, end MCServer in Task Manager and press OK.

## 2.1.1 — 2026-12-12

### Fixed

- The round handle of the memory slider (Create and Edit server) was cut off at the top and
  bottom.
- In Settings, a long choice in a drop-down list (for example the Ukrainian "Automatic" theme) was
  cut off; the list now grows to fit it.
- The Network tab could show a 6to4 or Teredo tunnel address as the PC's public IPv6 address,
  although friends cannot connect to it.

## 2.1.0 — 2026-12-04

MCServer 2.1 adds players, a scheduler, logs and configs, more server types, play over the internet,
running in the background and notifications.

### New

- **Play with friends over the internet (Network tab)** — open the server port on your router in
  one click (UPnP), or every time a server starts; see the address friends type; check from the
  internet whether the server can be reached; see the PC's public IPv6 address for friends with
  IPv6; and get pointed to a free tunnel (playit.gg) when ports stay closed, for example behind a
  provider's shared address. MCServer closes the port again when it exits.
- **Players tab** — see who is online and kick, ban or make them operator; manage the whitelist,
  operators and bans (as commands while the server runs, in its files while it is stopped); play
  time, visits and daily peaks per player.
- **Schedule tab** — a daily restart (players are warned in the chat 10, 5 and 1 minutes before)
  and console commands at a time of day or every few minutes.
- **Backups** — every new backup is read back and checked before it counts; **Check** repeats that
  for any backup; backups can go to a folder of your choice (another drive); automatic backups can
  be limited by total size.
- **Files tab** — read logs (also older `.log.gz`) and crash reports, with the recognised cause of a
  crash; edit config files (`bukkit.yml`, `spigot.yml`, `config/`, plugin configs) with a `.bak` copy
  of the previous version, saved only while the server is stopped.
- **Console** — find with Ctrl+F (every match highlighted), command suggestions with online players'
  names, and player names highlighted in the output.
- **More server types** — download Purpur, Fabric and NeoForge besides Paper and Vanilla. NeoForge's
  installer runs by itself in the new server folder.
- **Templates** when creating a server (*Survival with friends*, *Creative building*, *Weak PC*).
- **Optimised Java settings** (Aikar's flags) with one tick in **Edit…**, and explanations for the
  settings that cost the most performance.
- **Newer Paper and Purpur builds** are offered on the dashboard and installed after a backup.
- **Runs in the background** — closing the window while a server runs keeps MCServer in the
  notification area; optional start with Windows and a server that starts with MCServer.
- **Notifications** — Windows notifications while MCServer is in the background (start, stop,
  crash, players, lag).
- **Updates for MCServer itself** — a daily check on GitHub (can be turned off in Settings) and
  *Download and install* with a verified installer.

### Changed

- In a narrow window the server header keeps the address players connect to whole: the Start, Stop
  and Restart buttons share the row with the server name. The Worlds tab tells the current world
  below its buttons.

### Fixed

- Button icons in the light theme are drawn in the light theme's colours (some were nearly
  invisible).
- A few texts were cut off in a narrow window (Network and Schedule tabs).

### Known limitations

- The installer and app are not code-signed yet, so Windows SmartScreen warns on first run
  (**More info → Run anyway**).
- One server runs at a time (several at once are planned for 2.2).

## 2.0.0 — 2026-11-28

MCServer 2.0 is a complete rewrite: a new interface, a new core and a proper Windows installer.

### New

- **Create a server in a minute** — download Paper or Vanilla straight from PaperMC or Mojang
  (checked against the published checksums), or use your own server JAR. Memory is picked with a
  slider sized for your PC.
- **Import a server folder** you already have; folders from elsewhere are copied, never changed.
- **Safe start, stop and restart** — Stop waits for the world to be saved; Kill only when needed;
  optional automatic restart after a crash; a server never keeps running hidden after MCServer
  closes.
- **Live console** with command history, a warnings filter and saving the output to a file.
- **Overview** of players, memory, CPU and uptime, with charts of the last minutes.
- **server.properties editor** with readable names, groups and search.
- **Worlds** — create, import (folder or ZIP), export, switch and delete worlds.
- **Backups** — one click or scheduled, with restore that first saves the current state.
- **Setup guide** on the first start, **light and dark theme** (following Windows), **English and
  Ukrainian**.
- **Installer** for the current user, without administrator rights; **About** dialog; MCServer's own
  log file for bug reports.

### Changed from 0.9.1

- The playit.gg tunnel is gone: MCServer shows the address for your local network; playing over the
  internet needs port forwarding on your router.
- The server download covers Paper and Vanilla; other server types work with **Use a JAR file…**.
- The installer no longer installs Java. MCServer finds the Java on your PC and explains what to do
  if there is none (Minecraft 1.20.5+ needs Java 21).
- MCServer 2.0 installs next to 0.9.1 instead of replacing it. Your 0.9.1 servers stay in
  `%LOCALAPPDATA%\MCServer\servers`; add them with **Import server folder…**. Uninstall 0.9.1
  whenever you like; your servers are kept.

### Known limitations

- The installer and app are not code-signed yet, so Windows SmartScreen warns on first run
  (**More info → Run anyway**).
- One server runs at a time.
