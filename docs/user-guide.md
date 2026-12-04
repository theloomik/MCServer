# MCServer user guide

MCServer runs Minecraft Java servers on your Windows PC. This guide covers everything in the app,
from installing it to fixing common problems.

**Contents:** [Install](#install) · [First launch](#first-launch) · [Java](#java) ·
[Create a server](#create-a-server) · [Import a server](#import-an-existing-server) ·
[Start, stop, restart](#start-stop-and-restart) · [Console](#console) ·
[Players](#players) · [Server settings](#server-settings) · [Worlds](#worlds) · [Backups](#backups) · [Schedule](#schedule) · [Files](#files) ·
[Play with friends](#play-with-friends-over-the-internet) ·
[App settings](#app-settings) · [Where files are](#where-your-files-are) ·
[Troubleshooting](#troubleshooting)

## Install

1. Download `MCServer-<version>-setup.exe` from
   [Releases](https://github.com/theloomik/MCServer/releases).
2. Run it. MCServer installs for your Windows account, so no administrator rights are needed.
   ("Install for all users" is also offered; that one asks for administrator rights.)
3. Open **MCServer** from the Start menu.

Windows may show "Windows protected your PC" the first time, because the installer is not
code-signed yet. Choose **More info → Run anyway**.

**Updating:** run the newer installer; your servers stay as they are.
**Uninstalling:** Windows Settings → Apps → MCServer → Uninstall. Your servers, worlds and
backups are kept (see [Where your files are](#where-your-files-are)).

## First launch

A short setup guide opens on the first start:

1. **Java** — shows whether Java was found (see [Java](#java)).
2. **Servers folder** — where MCServer keeps your servers.
3. **Your first server** — create a new one or import one you already have.

You can skip it and open it again any time from **Settings → Help → Setup guide**.

## Java

Minecraft servers run on Java. MCServer does not include Java; it finds the Java installed on
your PC by itself.

- Minecraft **1.20.5 and newer need Java 21** or newer. Older versions run on older Java.
- No Java yet? Install a Java runtime such as [Eclipse Temurin](https://adoptium.net), then press
  **Check again** in **Settings → Java**.
- To use a specific Java, press **Choose java.exe…**. **Detect automatically** goes back to
  automatic detection.
- One server can use its own Java: **Edit… → Java for this server**.

If a server needs a newer Java than the one found, MCServer tells you before starting it.

## Create a server

Press **New server** (or Ctrl+N).

<img src="images/create-server.png" width="760" alt="The Create a server dialog">

1. **Name** — shown in the server list.
2. **Server software** — either:
   - **Download a server…** — pick the type (Paper, Purpur, Vanilla, Fabric or NeoForge, see
     below) and Minecraft version. Paper is faster and runs plugins; Vanilla is the unmodified game.
     Files come only from each project's official site and are checked against their published
     checksums where the project publishes one. **Show test versions** lists snapshots and
     pre-releases.
   - **Use a JAR file…** — a server JAR you already have. Only run JAR files from sources you trust.
3. **Memory** — how much RAM the server gets, in whole gigabytes. The slider only goes as high as
   your PC can spare; the rest stays free for Windows. 2 GB is plenty for a few friends.
4. **I accept the Minecraft EULA** — required by Mojang to run a server
   ([read it](https://aka.ms/MinecraftEULA)).
5. **Advanced** (optional) — the folder name, if you want it different from the name.

Press **Create server**. MCServer creates the folder and copies the JAR; then press **Start**.

**Server types.** *Download…* offers:

- **Paper** — fast, runs Bukkit/Spigot/Paper plugins (the usual choice).
- **Vanilla** — Mojang's own server.
- **Purpur** — Paper with more settings; same plugins.
- **Fabric** — for Fabric mods (put them into `mods`). The small launcher downloads Minecraft and
  Fabric on the first start.
- **NeoForge** — for NeoForge mods. The download is an installer: after you press *Create*, MCServer
  runs it in the new folder (it downloads libraries; a few minutes). Its output is kept in
  `.mcserver/install.log`.

**Start from** — *Survival with friends* (whitelist on, up to 10 players), *Creative building* or
*Weak PC* (short view and simulation distance) set useful `server.properties` values and a memory
suggestion; *Minecraft's defaults* changes nothing.

## Import an existing server

Already have a server folder? Press **Import server folder…**, choose the folder, then pick its
server JAR, a name and the memory.

- A folder **outside** MCServer's servers folder is **copied** in; the original is not changed.
- A folder already **inside** the servers folder is used where it is.

**Coming from MCServer 0.9.1?** Your servers are still in `%LOCALAPPDATA%\MCServer\servers`, but
MCServer 2.0 doesn't list them until you import them: use **Import server folder…** for each one.
Nothing in them is moved or changed.

## Start, stop and restart

Select a server in the list on the left. The buttons at the top right:

<img src="images/dashboard.png" width="760" alt="A running server: status, address, players, memory, CPU, uptime and console">

- **Start** (Ctrl+R) — the status changes to *Starting*, then *Running* once players can join.
- **Stop** — sends the `stop` command and waits for the server to save the world.
- **Restart** — stops and starts again.
- **Kill** appears only if a server does not stop in time. It ends the server immediately, so
  changes since its last autosave can be lost. Use it only when Stop doesn't work.

MCServer runs **one server at a time**. If you close MCServer while a server is running, it asks
to stop the server first, so the world is saved.

**Players connect to** shows the address for players on your network; **Copy** puts it on the
clipboard. Friends outside your home network need port forwarding on your router (MCServer does
not set that up).

The cards show players online, memory used, CPU use and uptime. The small charts show the last
minutes of memory and CPU.

The icons next to the tabs open the server folder, open its logs, **Edit…** the server (name,
memory, JAR, extra Java arguments, Java) and **Delete…** it. Deleting removes the server from
MCServer; its folder stays where it is unless you tick **Also move its folder to the Recycle Bin**.

## Console

The console on the **Overview** tab shows the server's output live.

- Type a command (without `/`) and press Enter or **Send**, for example `say hello` or
  `op YourName`. ↑ and ↓ go through earlier commands. Ctrl+K jumps to the command line.
- **All lines / Warnings and errors** filters the output.
- **Save…** saves the output to a file; **Clear** empties the view (not the server's log files).
- **Find** (the magnifier, or Ctrl+F) — highlights every match; Enter and Shift+Enter move between
  them.
- While you type a command, MCServer suggests common commands, with the names of online players
  filled in (for example `kick Steve`). Online players' names are highlighted in new lines.

## Players

The **Players** tab shows who is online, who may join, and who played how long.

<img src="images/players.png" width="760" alt="The Players tab: online now, whitelist, operators and bans">

- **Online now** — while the server runs: select a player to **Kick…**, **Ban…** (with an optional
  reason) or **Make operator**.
- **Who may join** — **Only players on the whitelist can join** turns the whitelist on or off. The
  **Whitelist**, **Operators** and **Banned** lists can be changed at any time: while the server runs,
  changes are sent to it as commands and apply at once; while it is stopped, MCServer edits its
  `whitelist.json`, `ops.json` and `banned-players.json`. For an online-mode server, adding a player
  while it is stopped asks Mojang (api.mojang.com) for the player's account ID; in offline mode the
  ID is worked out on your PC.
- **Statistics** — play time, visits and last seen per player, and the most players online at once
  on each of the last 14 days. MCServer counts from the join and leave lines in the console, starting
  with version 2.1; a plugin that changes those lines hides the players it changes.

## Server settings

The **Properties** tab edits the server's `server.properties`: game mode, difficulty, players,
port, world options and more, with readable names. Type in the search box to find a setting by
its name or its technical key. Rare settings are under **Show more**.

<img src="images/properties.png" width="760" alt="The Properties tab with grouped settings">

Press **Save**. Changes apply the next time the server starts; MCServer reminds you to restart
a running server. Values that are not valid are marked and nothing is saved until you fix them.

**Performance.** In **Edit… → Advanced**, *Use optimised Java settings* adds Aikar's widely used
garbage-collector options (fewer lag spikes, best with 4 GB or more). On the **Properties** tab, view
distance, simulation distance and max players explain what they cost; lower the simulation distance
first when the server lags.

**Newer builds.** For Paper and Purpur servers MCServer looks for a newer build of the same Minecraft
version once per session (it asks PaperMC's or Purpur's API). If there is one, the dashboard offers
*Update…*: with the server stopped, MCServer makes a backup, downloads and checks the new build and
switches to it. The previous JAR stays in the folder, so you can switch back in **Edit…**.

## Worlds

The **Worlds** tab lists the server's worlds. Stop the server to change them.

- **New world…** — a name and, optionally, a seed. It is generated on the next start.
- **Import folder…** / **Import ZIP…** — a world folder (with `level.dat`) or a ZIP of one.
- **Use this world** — the server loads it on the next start.
- **Export ZIP…** — save a world as a ZIP file, for example to share it.
- **Delete…** — moves the world (with its Nether and End) to the Recycle Bin.

## Backups

The **Backups** tab keeps copies of the server: the world and settings, without logs and caches.

<img src="images/backups.png" width="760" alt="The Backups tab">

- **Back up now** — works while the server runs too. Add a note if you like.
- **Back up automatically while the server runs** — every few hours, keeping the last few. Only
  these scheduled backups are cleaned up; older ones go to the Recycle Bin. Manual backups are
  never removed automatically.
- **Restore…** — stop the server first. Before restoring, MCServer saves the current state as a
  *Before restore* backup, so a restore can be undone.
- **Delete…** — moves a backup to the Recycle Bin.
- **Check** — reads the whole backup back and checks every file, so you know it can be restored.
  Every new backup is checked like this before it is listed.
- **Change folder…** — puts this server's new backups into another folder, for example on another
  drive (MCServer adds a folder named after the server). Backups already made stay where they are and
  stay listed; **Use the default** goes back to MCServer's servers folder.
- **up to … GB** — with automatic backups, the oldest automatic backups are removed (to the Recycle
  Bin) while they take more space than this; the newest is always kept.

If MCServer or Windows was closed while a server was running, MCServer tells you on the next start
and offers to open the backups.

## Schedule

The **Schedule** tab runs things by themselves while MCServer is open and the server is running.

<img src="images/schedule.png" width="760" alt="The Schedule tab with a daily restart and commands">

- **Daily restart…** — the server stops gracefully and starts again at the time you choose (this
  PC's time). Players can be warned in the chat 10, 5 and 1 minutes before.
- **Command…** — a console command (without the `/`), every day at a time or every few minutes, for
  example `save-all` or `say Welcome!`.
- **Turn off** / **Turn on** and **Delete** change the selected task.

A time missed while the PC slept or MCServer was closed is skipped, not run late.

## Files

The **Files** tab shows the server's own files.

- **Logs and crash reports** — read the server's logs (`logs/`, older `.log.gz` files included) and
  crash reports. A crash report shows its description and, when MCServer recognises the cause (for
  example too little memory), what to do. Ctrl+F finds text.
- **Config files** — edit `bukkit.yml`, `spigot.yml`, the files in `config/` (Paper) and plugin
  configs in `plugins/`. Saving (Ctrl+S) works while the server is stopped; the previous version is
  kept as `<file>.bak`, and changes apply on the next start. If another program changed the file
  after you opened it, MCServer does not overwrite it. `server.properties` has its own
  **Properties** tab.

## Play with friends over the internet

The **Network** tab shows where players connect and helps friends outside your home join.

<img src="images/network.png" width="760" alt="The Network tab: LAN address, opening the port, IPv6 and the tunnel advice">

- **On your network** — players on the same Wi-Fi or network use the LAN address shown here.
- **Open port** — MCServer asks your router (UPnP) to forward the server's port to this PC and shows
  the address friends type, for example `93.184.216.34:25565`. **Close port** undoes it, and MCServer
  closes the port by itself when it exits. Windows may ask whether Java may use the network: choose
  **Allow**. Tick **Open the port every time this server starts** to have it opened by itself as
  soon as the server is running (also after a scheduled restart or when MCServer starts the server
  for you).
- **Check from the internet** — with the server running, MCServer asks two outside services whether
  the server can be reached: api.ipify.org (your public address) and api.mcsrvstat.us (connects like
  a player). They see your public address and port; nothing else is sent. Answers may be up to a
  minute old.
- **IPv6** — shown only when this PC has a public IPv6 address. Friends whose internet also has IPv6
  connect straight to the address in brackets, for example `[2a02:2378::5]:25565`, with no port
  forwarding, even behind carrier-grade NAT. It works only when your router lets incoming IPv6
  connections through (many block them by default; look for an IPv6 firewall setting), and the
  address can change when the router restarts.
- **Ports closed? Use a tunnel** — when no router answers, the router refuses, or your provider
  shares one public address among many customers (carrier-grade NAT), a port cannot be opened from
  your PC. A tunnel works anyway: [playit.gg](https://playit.gg/download) is free — install it, add
  a *Minecraft Java* tunnel for the server's local port and share the address it shows. You can
  also forward the port by hand in your router's settings (TCP, to the LAN address shown).

Anyone who knows the address can try to join. Keep **online-mode** on and consider a whitelist on
the **Properties** tab.

## App settings

Open **Settings** at the bottom left (Ctrl+,).

- **Appearance** — theme (Automatic follows Windows, Dark, Light) and language (English,
  Українська, or the Windows language).
- **Java** — which Java MCServer uses (see [Java](#java)).
- **Servers** — open the servers folder; **Stop timeout** (how long Stop waits before Kill is
  offered); **Startup timeout** (how long a start may take); **Restart a server automatically
  after a crash** (at most 3 times in 10 minutes; a server you stopped yourself is never restarted).
- **Background** — *Keep running when the window is closed*: while a server runs, closing the window
  leaves MCServer in the notification area (by the clock); right-click its icon to open MCServer,
  stop the server or exit. *Start with Windows* (installed MCServer only) starts it there when you
  sign in, and *Start a server when MCServer opens* starts the server you choose, so it is up whenever
  the PC is on.
- **Notifications** — Windows notifications while MCServer is in the background: when a server
  starts, stops or crashes, when players join or leave (off by default) and when a server lags
  (it reports that it can't keep up; at most every 10 minutes).
- **Updates** — once a day MCServer asks GitHub for the latest release (turn it off here). *Check now*
  asks at once; when a newer version exists, *Download and install* downloads the installer, checks
  it against the SHA-256 GitHub lists, and runs it after you agree (MCServer closes; a running server
  is stopped first). Your servers and settings stay.
- **Help** — the setup guide, **MCServer log** (opens the folder with MCServer's own log) and
  **About MCServer** (version and project page).

Keyboard shortcuts: Ctrl+N new server · Ctrl+R start · Ctrl+, settings · F5 refresh the list ·
Ctrl+1…8 tabs · Ctrl+L server list · Ctrl+K console.
## Where your files are

Everything you create lives in your user profile, never in the program folder:

| What | Where |
|------|-------|
| Servers (each in its own folder, with its worlds) | `%LOCALAPPDATA%\MCServer\servers\<server folder>` |
| MCServer's settings and server list | `%LOCALAPPDATA%\MCServer\servers\` |
| Backups | `%LOCALAPPDATA%\MCServer\servers\.backups\<server>` |
| MCServer's log (for bug reports) | `%LOCALAPPDATA%\MCServer\logs\mcserver.log` |

**Settings → Servers folder → Open** opens it. Paste `%LOCALAPPDATA%\MCServer` into the Explorer
address bar to get there directly. Updating or uninstalling MCServer never touches this folder.
MCServer never deletes server files permanently: deleted servers, worlds and backups go to the
Recycle Bin.

## Troubleshooting

**"Java was not found"** — install Java 21 or newer (for example
[Eclipse Temurin](https://adoptium.net)), then **Settings → Java → Check again**. If Java is
installed somewhere unusual, use **Choose java.exe…**.

**"This server needs a newer Java version"** — the Minecraft version needs a newer Java than the
one MCServer uses. Install it, or pick it with **Choose java.exe…** (or per server in **Edit…**).

**"Another program is already using the server's port"** — another server or program uses the
port (25565 by default). Close it, or change **Server port** on the **Properties** tab.

**"The server ran out of memory"** — give it less memory in **Edit…** (yes, less: the PC may not
have that much free), or close other programs.

**"The server JAR looks damaged"** — download it again, or choose another JAR in **Edit…**.

**"The Minecraft EULA wasn't accepted"** — MCServer asks you to accept it on the next start.

**The server doesn't finish starting** — large modpacks may need longer: raise **Startup timeout**
in Settings. Check the console for errors.

**Stop takes a long time** — the server is saving. Wait; if it never finishes, **Kill** ends it
(unsaved changes since the last autosave are lost).

**Friends can't join** — check that they use the address shown under **Players connect to** and
that the server is *Running*. Over the internet, use the **Network** tab: **Open port**, then
**Check from the internet**; if ports stay closed, use a tunnel such as playit.gg. Windows Firewall
must allow Java (Windows asks the first time a server starts).

**Something else** — press **Details…** on an error to see the technical details and copy them,
then [report the problem](https://github.com/theloomik/MCServer/issues/new/choose). Attaching
`mcserver.log` (**Settings → Help → MCServer log**) helps a lot.
