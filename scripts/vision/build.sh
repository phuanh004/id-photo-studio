#!/bin/sh
# Compile the two Apple Vision helpers into scripts/vision/bin/ (gitignored).
# Needs Xcode command line tools on Apple silicon, macOS 15 or later.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
mkdir -p "$here/bin"
for tool in fgmask landmarks; do
    swiftc -O -target arm64-apple-macosx15.0 "$here/$tool.swift" -o "$here/bin/$tool"
    echo "built $here/bin/$tool"
done
