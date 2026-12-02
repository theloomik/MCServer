# Security

## Reporting a problem

Please report security problems **privately** through
[GitHub's security advisories](https://github.com/theloomik/MCServer/security/advisories/new),
not as a public issue. You'll get an answer as soon as possible; please give us a reasonable time
to fix the problem before telling others about it.

Only the latest release gets security fixes.

## What MCServer does on your PC

- **Runs the server JAR you choose** with your user's rights (no administrator rights). Only use
  JAR files from sources you trust. Server files MCServer downloads come only from the official APIs of PaperMC, Mojang, Purpur,
  Fabric and NeoForge, and are checked against the checksum the publisher states (Fabric publishes
  none: its launcher is checked to be a complete JAR). A NeoForge installer downloads its libraries
  itself, as it does when run by hand. For Paper and Purpur servers MCServer asks the same APIs once
  per session whether a newer build exists.
- **Network:** besides those downloads, MCServer contacts nothing on the internet unless you ask it
  to on the **Network** tab. It sends no analytics or telemetry. The "Players connect to" address is
  read from this PC; nothing is sent to find it.
- **Discord (Network tab, opt-in per server):** event messages, including player names, are posted
  only to the Discord webhook address you enter (`https://discord.com/api/webhooks/…`, checked
  before use), with mentions disabled. The address is stored in `.mcserver/discord.json` in the server
  folder; anyone who has it can post to that channel, so treat it like a password.
- **Updates:** once a day (unless turned off in Settings › Updates) MCServer asks api.github.com for
  the latest MCServer release. An installer is downloaded only when you choose *Download and
  install*, from GitHub's release hosts, and is run only if its size and SHA-256 match what GitHub
  lists for the file.
- **Start with Windows:** a per-user entry in `HKCU\Software\Microsoft\Windows\CurrentVersion\Run`,
  written only when you turn the setting on and removed when you turn it off.
- **Players tab:** when you add a player to a list of a *stopped* online-mode server, MCServer asks
  api.mojang.com for that player's account ID; the request carries only the name you typed. Join
  and leave times are kept for the statistics in `.mcserver/sessions.jsonl` inside the server folder,
  on this PC only.
- **Opening a port (Network tab):** **Open port** asks your router, over UPnP on the local network
  only, to forward the server's TCP port to this PC. From then on anyone on the internet who knows
  your address can reach that port and try to join, so keep online mode on and consider a whitelist.
  MCServer closes the port again with **Close port** and when it exits; if MCServer or Windows
  crashes, the forward can stay on the router until MCServer opens and closes it again or you remove
  it in the router's settings. MCServer talks only to routers at private network addresses.
- **Check from the internet (Network tab):** only when you press it, MCServer asks api.ipify.org for
  your public address and asks api.mcsrvstat.us to connect to that address and port like a player
  would. Both services see your public address and the port; nothing else is sent.
- **Files:** everything stays in `%LOCALAPPDATA%\MCServer`. MCServer never deletes server files
  permanently; deleted servers, worlds and backups go to the Recycle Bin.
  If you choose another folder for a server's backups, MCServer writes them there too.
- **Server processes** are tied to MCServer (a Windows Job Object), so a server does not keep
  running hidden if MCServer itself crashes.
