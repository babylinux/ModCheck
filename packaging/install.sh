#!/bin/sh
# Installs Mod Check for this user only and adds it to the application menu.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
target="$HOME/.local/opt/modcheck"
menu="$HOME/.local/share/applications"
[ -x "$here/app/ModCheck" ] || { echo "Run this from the unpacked ModCheck folder."; exit 1; }
rm -rf "$target.new"
mkdir -p "$HOME/.local/opt" "$menu"
cp -r "$here/app" "$target.new"
rm -rf "$target"
mv "$target.new" "$target"
# NixOS cannot start programs built for other systems by itself. (This file is visible inside steam-run too.)
run=""
if [ -e /run/current-system/nixos-version ]; then run="steam-run "; fi
cat > "$menu/modcheck.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Mod Check
Comment=Check and update game mods
Exec=$run"$target/ModCheck"
Icon=$target/_internal/icon-book.png
Categories=Game;
Terminal=false
StartupWMClass=modcheck
EOF
echo "Installed. Open Mod Check from your application menu, or run $run$target/ModCheck"
if [ -n "$run" ] && ! command -v steam-run >/dev/null; then
    echo "NixOS: add steam-run to your system packages first, or Mod Check will not open."
fi
