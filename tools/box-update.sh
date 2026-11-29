#!/bin/sh
# Update Bouquet to M3U on the receiver, straight from GitHub.
#
# Run on the box (SSH/telnet):
#   wget -qO- https://raw.githubusercontent.com/stumarti/Enigma2-Bouquet-to-M3U/main/tools/box-update.sh | sh
#   ... | sh -s -- --branch main        # latest code on a branch (development)
#   ... | sh -s -- --no-restart         # don't restart enigma2 afterwards
#
# Or from a desktop clone:  make box-update BOX=<ip> [BRANCH=<branch>]
#
# Without --branch it installs the latest GitHub release with opkg.
# With --branch it copies that branch's plugin sources over the installed
# plugin and stamps the version as <version>+git.<commit>. The release
# package must be installed first so opkg knows about the plugin.
set -eu

# Everything runs from main(), called on the last line: when this script is
# piped into sh, the shell has read all of it before anything runs, so no
# command can swallow the rest of the script from stdin.

REPO=stumarti/Enigma2-Bouquet-to-M3U
PKG=enigma2-plugin-extensions-bouquettom3u
# Overridable for testing.
GITHUB=${BTM_GITHUB:-https://github.com}
PLUGIN_DIR=${BTM_PLUGIN_DIR:-/usr/lib/enigma2/python/Plugins/Extensions/BouquetToM3U}

fetch() {  # fetch URL FILE
    if command -v curl >/dev/null 2>&1; then
        curl -fsSL -o "$2" "$1"
    else
        wget -q -O "$2" "$1"
    fi || {
        echo "Download failed: $1" >&2
        echo "(No HTTPS in this image's wget? Install curl, or use the manual install in the README.)" >&2
        exit 1
    }
}

install_release() {
    echo "Downloading the latest release..."
    fetch "$GITHUB/$REPO/releases/latest/download/$PKG.ipk" "$tmp/$PKG.ipk"
    opkg install "$tmp/$PKG.ipk" </dev/null
}

install_branch() {  # install_branch BRANCH
    if ! opkg status "$PKG" </dev/null 2>/dev/null | grep -q "install ok installed"; then
        echo "Install the release first (run this without --branch), then update to a branch." >&2
        exit 1
    fi
    echo "Downloading branch '$1'..."
    fetch "$GITHUB/$REPO/archive/refs/heads/$1.tar.gz" "$tmp/src.tar.gz"
    tar -xzf "$tmp/src.tar.gz" -C "$tmp"
    src=$(ls -d "$tmp"/*/src/BouquetToM3U 2>/dev/null | head -n 1)
    [ -n "$src" ] || { echo "No plugin sources in that branch." >&2; exit 1; }
    top=${src%/src/BouquetToM3U}

    # GitHub's tarballs record the commit in their first header.
    commit=$(gzip -dc "$tmp/src.tar.gz" | head -c 1024 \
             | grep -a -o 'comment=[0-9a-f]\{40\}' | head -n 1 | cut -c9-15) || commit=""
    base=$(awk '/^Version:/ {print $2}' "$top/CONTROL/control")
    version="$base+git.${commit:-$(date +%Y%m%d%H%M)}"

    cp "$src"/*.py "$src"/plugin.png "$PLUGIN_DIR"/
    sed -i "s/^__version__ = .*/__version__ = \"$version\"/" "$PLUGIN_DIR/__init__.py"
    rm -rf "$PLUGIN_DIR/__pycache__"
    python3 -m compileall -q "$PLUGIN_DIR" </dev/null >/dev/null 2>&1 || true
    echo "Installed $1 ($version)."
}

main() {
    branch=""
    restart=1
    while [ $# -gt 0 ]; do
        case "$1" in
            --branch) [ $# -ge 2 ] || { echo "--branch needs a name" >&2; exit 2; }
                      branch=$2; shift 2 ;;
            --no-restart) restart=0; shift ;;
            -h|--help) echo "usage: box-update.sh [--branch NAME] [--no-restart]"; exit 0 ;;
            *) echo "unknown option: $1" >&2; exit 2 ;;
        esac
    done

    tmp=$(mktemp -d /tmp/bouquettom3u.XXXXXX)
    trap 'rm -rf "$tmp"' EXIT

    if [ -z "$branch" ]; then
        install_release
    else
        install_branch "$branch"
    fi

    if [ "$restart" = 1 ]; then
        echo "Restarting enigma2..."
        init 4 </dev/null && sleep 3 && init 3 </dev/null
    else
        echo "Restart enigma2 to load it: init 4 && sleep 3 && init 3"
    fi
}

main "$@"
