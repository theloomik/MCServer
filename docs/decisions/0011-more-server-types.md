# ADR 0011: Purpur, Fabric and NeoForge Servers

**Status:** Accepted

## Context

MCServer 2.0 downloads Paper and Vanilla (ADR 0010). People who want more settings than Paper offers use Purpur, and people who play with mods need Fabric or NeoForge. All three publish their files through official APIs, but they differ in what they publish and in how their server starts.

## Decision

- **Sources.** Each source goes over HTTPS to an official host, which is added to the allowlist from ADR 0010:
  - **Purpur:** `api.purpurmc.org`. MCServer takes the latest successful build and checks its MD5.
  - **Fabric:** `meta.fabricmc.net`. It provides a small server launcher for the chosen Minecraft version with the newest stable loader and installer. The launcher downloads Minecraft and Fabric itself on the first start.
  - **NeoForge:** `maven.neoforged.net`. MCServer takes the newest installer for each Minecraft version (stable builds are preferred over betas) and checks its SHA-256.
- **When there is no checksum.** Fabric publishes no checksum for the launcher. Such a download (`checksum_algorithm = "none"`) is kept only if it is a complete ZIP/JAR, and the download dialog says so. HTTPS to the official host is the remaining protection.
- **Installers.** NeoForge's download is an installer. After the server folder is provisioned, MCServer runs it in that folder with Java and no console window:

  ```
  java -jar neoforge-<v>-installer.jar --installServer
  ```

  The installer's output goes to `.mcserver/install.log`. If the install fails, the configuration record is removed, just as when provisioning fails, and the files stay in the folder.
- **Starting through an arguments file.** The NeoForge installer writes `libraries/net/neoforged/neoforge/<v>/win_args.txt`. The configuration keeps this path in a new optional field, `launch_arguments_file`: a relative `.txt` path inside the server folder, with no `..` and no absolute or drive path. MCServer then starts the server with `java <memory and JVM options> @<file> nogui` instead of `-jar <jar>`, which matches NeoForge's own `run.bat`.
- **Compatibility.** The field is written only when it is set. Configuration files without NeoForge servers therefore stay readable by MCServer 2.0, which rejects fields it does not know. The format version stays 2.
- **Java.** When the JAR does not say which Minecraft version it is (the Fabric launcher, the NeoForge installer), the stored `minecraft_version` decides which Java is needed. Downloads now record `server_type` and `minecraft_version` for every server type.

## Consequences

- **Mods.** Fabric and NeoForge servers need the user's mods in the `mods` folder. MCServer does not manage mods.
- **Downgrading.** A configuration with a NeoForge server cannot be opened by MCServer 2.0. Downgrading needs the NeoForge entry to be removed first.
- **What the installer downloads.** NeoForge's installer downloads libraries from NeoForge's and Mojang's servers itself. MCServer does not check what it downloads; that is left to the official installer, as with running `run.bat` by hand.
