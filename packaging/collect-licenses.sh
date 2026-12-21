#!/bin/sh
# Runs inside the build container: $1 is the built app folder.
set -eu
out="$1/licenses"
mkdir -p "$out"
cp /src/LICENSE /src/packaging/LGPL-3.0.txt /src/packaging/THIRD-PARTY.txt "$out/"
# every bundled library that came from an Ubuntu package
find "$1" -name '*.so*' -printf '%f\n' | while read -r lib; do
    dpkg -S "*/$lib" 2>/dev/null | cut -d: -f1
done | sort -u | while read -r pkg; do
    cp "/usr/share/doc/$pkg/copyright" "$out/ubuntu-$pkg.txt" 2>/dev/null || echo "no copyright file: $pkg"
done
cp /usr/share/doc/libpython3.10/copyright "$out/python.txt"
for name in certifi pyinstaller pyside6 shiboken6; do
    python3 -m pip show -f "$name" | awk '/^Location:/{d=$2} /(LICEN[CS]E|COPYING)/{print d"/"$1}' | while read -r f; do
        cp "$f" "$out/$name-$(basename "$f")"
    done
done
