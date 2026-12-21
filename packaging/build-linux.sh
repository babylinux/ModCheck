#!/bin/sh
# Builds dist/ModCheck-linux-x86_64.tar.gz in an Ubuntu 22.04 container, so it runs on most distributions,
# then starts the result on newer systems to check it.
# To publish: raise VERSION in update.py, build, and attach the file to a GitHub release tagged v<VERSION>.
set -eu
src=$(cd "$(dirname "$0")/.." && pwd)
work=$(mktemp -d)
mkdir -p "$work/root" "$work/run" "$work/out" "$src/dist"
printf '{"default":[{"type":"insecureAcceptAnything"}]}' > "$work/policy.json"
run() {
    if command -v podman >/dev/null; then podman=podman; else podman="nix shell nixpkgs#podman -c podman"; fi
    $podman --root "$work/root" --runroot "$work/run" run --rm --signature-policy "$work/policy.json" "$@"
}
libs="libgl1 libegl1 libxkbcommon0 libxkbcommon-x11-0 libxcb-cursor0 libxcb-icccm4 libxcb-image0 libxcb-keysyms1 \
libxcb-randr0 libxcb-render-util0 libxcb-shape0 libxcb-xinerama0 libxcb-xkb1 libfontconfig1 libdbus-1-3 \
libwayland-client0 libwayland-cursor0 libwayland-egl1"

# Only what the app is made of goes in: no backups, keys or server settings.
run -v "$src:/src:ro" -v "$work/out:/out" docker.io/library/ubuntu:22.04 sh -euc "
    apt-get update -qq && apt-get install -y -qq python3-pip libpython3.10 binutils libglib2.0-0 libx11-xcb1 $libs >/dev/null
    python3 -m pip install -q pyside6 pyinstaller certifi
    mkdir /build && cd /src && cp -r *.py assets icon.png icon-book.png mods.json /build/ && cd /build
    python3 -m PyInstaller --log-level WARN --windowed --name ModCheck --add-data assets:assets \
        --add-data icon.png:. --add-data icon-book.png:. --add-data mods.json:. app.py
    mkdir /out/ModCheck && cp -r dist/ModCheck /out/ModCheck/app
    sh /src/packaging/collect-licenses.sh /out/ModCheck/app
    cp /src/LICENSE /out/ModCheck/
    cp /src/packaging/install.sh /src/packaging/README.txt /out/ModCheck/
    chmod +x /out/ModCheck/install.sh"
tar czf "$src/dist/ModCheck-linux-x86_64.tar.gz" -C "$work/out" ModCheck

for image in docker.io/library/ubuntu:24.04 docker.io/library/fedora:latest; do
    case $image in
        *ubuntu*) setup="apt-get update -qq && apt-get install -y -qq xvfb xauth libgl1 libegl1 libfontconfig1 libdbus-1-3 libx11-xcb1 libglib2.0-0 >/dev/null" ;;
        *) setup="dnf install -y -q xorg-x11-server-Xvfb xauth mesa-libGL mesa-libEGL fontconfig dbus-libs glib2 libX11-xcb >/dev/null" ;;
    esac
    echo "== $image"
    run -v "$work/out:/app:ro" "$image" sh -euc "$setup; xvfb-run -a /app/ModCheck/app/ModCheck --selftest"
done
echo "Built $src/dist/ModCheck-linux-x86_64.tar.gz"
echo "Temporary files are in $work (remove with: podman unshare rm -rf $work)"
