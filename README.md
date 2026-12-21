# ModCheck

A Linux app that checks your Minecraft mods for updates and installs the ones you tick.
It can also look after the mods on your own Minecraft and Hytale servers.

![ModCheck showing two mod updates for a Prism Launcher instance](docs/screenshot.png)

## What it does

**On this computer**
- Finds your Prism Launcher instances (normal or Flatpak) that use Fabric.
- Shows which mods have updates, checked against [Modrinth](https://modrinth.com).
- Installs only the mods you tick. **Undo last install** puts the old files back.

**On your own server (optional)**
- Manages mods on Minecraft and Hytale servers run by [Crafty Controller](https://craftycontrol.com).
- Stops and starts the server from the app.
- Can update a Homestead modpack server while keeping the mods you added.

## Install

Needs 64-bit Linux (Intel or AMD).

1. Download [ModCheck-linux-x86_64.tar.gz](https://github.com/babylinux/ModCheck/releases/latest/download/ModCheck-linux-x86_64.tar.gz).
2. Unpack it.
3. In a terminal, inside the unpacked `ModCheck` folder, run `./install.sh`.
4. Open **Mod Check** from your application menu.

**NixOS:** add `steam-run` to your system packages first (it is unfree). The menu entry starts Mod Check through it.

When **Update available** appears in the sidebar, press it. Your settings and backups stay.

## Using it

1. Close Minecraft.
2. Pick your instance in the sidebar and press **Check**.
3. Tick the updates you want and press **Install**.

## Setting up a server

Skip this if you only want to check the mods on your computer. Press **Servers** in the sidebar. You need:

- a Linux server running Crafty Controller,
- SSH access to it with a key, without a password prompt (run `ssh yourserver` in a terminal once first),
- an account on it that may read the Crafty folder and write the mods folders,
- a Crafty API key with the **Commands** permission, to stop and start servers.

## Where things are

| What | Where |
|---|---|
| Settings | `~/.config/modcheck/` |
| Backups | `~/.local/share/modcheck/backups/` |
| Remove the app | delete `~/.local/opt/modcheck` and `~/.local/share/applications/modcheck.desktop` |

---

Not affiliated with Mojang, Microsoft, Hypixel Studios, Modrinth or CurseForge.

## License

Copyright (C) 2026 babylinux

The code is free software under the [GNU General Public License, version 3](LICENSE) or later. It comes with no warranty.

The artwork (`assets/`, the icons and the screenshot) is not covered by that license. Game names, characters and trademarks shown in it belong to their owners.
