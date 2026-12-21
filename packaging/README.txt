Mod Check for Linux (64-bit Intel/AMD)

Install
  1. Unpack the file you were given.
  2. In a terminal, inside the unpacked folder:  ./install.sh
  3. Open "Mod Check" from your application menu.
Updates: when "Update available" appears in the sidebar, press it. You can also
install a newer file the same way. Your settings and backups stay.

This computer's mods
  Mod Check lists your Prism Launcher instances (normal or Flatpak) that use
  Fabric. Close the game before installing updates. "Undo last install" puts
  the old files back.

A private server (optional)
  Press "Servers" in the sidebar. You need:
  - a Linux server running Crafty Controller,
  - SSH access to it with a key, without a password prompt
    (run "ssh yourserver" in a terminal once first),
  - an account on it that may read the Crafty folder and write the mods folders,
  - a Crafty API key with the Commands permission, to stop and start servers.
  Without a server, leave it empty.

Where things are
  Settings:  ~/.config/modcheck/
  Backups:   ~/.local/share/modcheck/backups/
  Remove:    delete ~/.local/opt/modcheck and
             ~/.local/share/applications/modcheck.desktop

NixOS: add steam-run to your system packages (it is unfree), then install as above.
The menu entry starts Mod Check through steam-run.
