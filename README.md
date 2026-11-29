# Bouquet to M3U

An Enigma 2 plugin that exports a bouquet as an **M3U playlist** plus an **XMLTV EPG**, served over HTTP on the LAN. Point any IPTV player — TiviMate, IPTV Smarters, OTT Navigator, Jellyfin Live TV, Kodi PVR IPTV Simple Client — at one URL and you get your live channels with a full programme guide.

Tested on Zgemma H7 running PurE2; should work on any modern Enigma 2 image (OpenPLi, OpenATV, OpenViX, OpenSPA, etc.) with OpenWebif and Python 3.

**Requirements:** a Python 3 based image with OpenWebif installed (`enigma2-plugin-extensions-openwebif`). The plugin reads channel lists and EPG from OpenWebif's API, and opkg pulls it in automatically if it's missing.

## Features

- One M3U URL on your LAN that any IPTV app can read.
- Full per-channel XMLTV EPG (the same data your box's own EPG shows), gzipped.
- Picons (channel logos) served from the same URL.
- Auto-discovers your LAN IP, so the URLs work from any device on your network.
- M3U embeds the EPG URL via the `url-tvg` header — most players auto-load the guide.
- Bundled background HTTP server, tied to enigma2's lifecycle. No external services to configure.
- Scheduled refresh (15 min to once a day, or manual only).
- Drops `placeholder` and `Unknown` channels and skips bouquet markers automatically.

## Install

Every tagged release on the [Releases page](https://github.com/stumarti/Enigma2-Bouquet-to-M3U/releases) has a ready-built IPK, compiled by GitHub Actions. It's a pure-Python package (`Architecture: all`), so the same file works on every receiver.

### Quick install

SSH (or telnet) into your receiver and paste this one line:

```sh
wget -O /tmp/bouquettom3u.ipk https://github.com/stumarti/Enigma2-Bouquet-to-M3U/releases/latest/download/enigma2-plugin-extensions-bouquettom3u.ipk && opkg install /tmp/bouquettom3u.ipk && init 4 && sleep 3 && init 3
```

It downloads the newest release, installs it and restarts enigma2. Run the same line again to **upgrade**: your settings are kept. The installed version appears in the plugin's title bar.

If it doesn't work:

- **SSL / HTTPS error from `wget`:** your image's `wget` can't do HTTPS. Swap `wget -O` for `curl -L -o` if you have curl, or use the manual install below.
- **opkg reports a missing dependency:** run `opkg update` first, then paste the line again.

### Manual install

1. Download `enigma2-plugin-extensions-bouquettom3u_<version>_all.ipk` from the [latest release](https://github.com/stumarti/Enigma2-Bouquet-to-M3U/releases/latest).
2. Copy it to `/tmp` on the box with `scp`, FileZilla or WinSCP.
3. On the box, run:

   ```sh
   opkg install /tmp/enigma2-plugin-extensions-bouquettom3u_*_all.ipk && init 4 && sleep 3 && init 3
   ```

   Some images can also install it from **Menu → Setup → Software management → Install local extension**.

### After installing

When enigma2 is back up, you'll find the plugin under:

- **Menu → Plugins → Bouquet to M3U**
- **Extensions menu** (blue button on most images)

## Configuration

Open the plugin and you'll see these options:

| Setting | Default | Description |
|---|---|---|
| Bouquet | `userbouquet.favourites.tv` | The bouquet to export. The dropdown shows every TV bouquet on the box by its display name. |
| Refresh interval | Every hour | How often to regenerate the M3U/EPG. Choose between 15 min and once a day, or "Manual only". |
| HTTP server port | 8888 | Port the bundled web server binds to. Must be ≥1024 and not already in use. |
| Picon directory | `/usr/share/enigma2/picon` | Where your channel logos live. Change this if you store picons on a USB stick or HDD. |
| LAN access only | No | When set to Yes, only answer requests from the networks listed below (plus the box itself). Anyone else gets `403 Forbidden`. |
| Allowed networks | `192.168.0.0/16, 10.0.0.0/8, 172.16.0.0/12` | Comma-separated list of subnets in CIDR notation, used when LAN access only is on. A bare address such as `192.168.1.50` allows a single device. |

Buttons:

- **Green** — Save (port and access changes apply immediately, no enigma2 restart needed).
- **Yellow** — Refresh now (shows a progress screen while it runs).
- **Blue** — Show URLs (handy when setting up an IPTV app — read them off your TV instead of having to SSH in).

Below the settings, the screen shows the server status, the M3U URL and when the playlist and EPG were **last updated** (with channel and event counts). If a refresh has failed since, it also shows when, and the details are in the enigma2 log.
- **Red** — Cancel.

## URLs

After installation and one successful refresh, the following URLs are available on your LAN:

- **M3U playlist** → `http://<box-ip>:8888/m3u/channels.m3u`
- **EPG (gzipped XMLTV)** → `http://<box-ip>:8888/m3u/epg.xml.gz`
- **EPG (uncompressed)** → `http://<box-ip>:8888/m3u/epg.xml`
- **Picons** → `http://<box-ip>:8888/m3u/picon/<service_id>.png`

The M3U references the EPG URL in its header, so most IPTV players load the EPG automatically when you add just the M3U URL.

## Notes

### EPG depth

The EPG output is only as good as the EPG cached in your box. If you only see "now and next" data, your box isn't downloading the full week's EPG in the background. Fix that first with one of:

- **CrossEPG** plugin (recommended — fastest, pulls a week in one short tune)
- **EPGRefresh** plugin (tunes every channel briefly to collect EPG)
- Whatever EPG plugin ships with your image

Once your box has a full week's EPG cached, run "Refresh now" from this plugin and the XMLTV output will jump from ~1,200 events to tens of thousands.

### Streams

Generated stream URLs target port 8001 (raw TS, no transcoding). Most IPTV players play these directly. If you have a transcoding-capable box and want lower-bitrate streams, change `STREAM_PORT` in `src/BouquetToM3U/plugin.py` to `8002` and rebuild.

### LAN only

The bundled HTTP server has **no authentication**, and by default it answers any client that can reach it.

Turn on **LAN access only** to restrict it. Out of the box the allow-list covers the private address ranges (`192.168.x.x`, `10.x.x.x`, `172.16–31.x.x`), so it keeps working across your whole home network but won't serve anyone else, even if a port gets forwarded by mistake.

To lock it down further or open it to more networks, edit **Allowed networks**. You can list as many subnets as you like, e.g.:

```
192.168.1.0/24, 192.168.20.0/24, 100.64.0.0/10
```

That allows your main LAN, a separate IoT/TV VLAN and Tailscale devices. Only IPv4 is supported.

Even with LAN access only on, don't port-forward the server to the internet. Put a VPN or an authenticating reverse proxy in front of it if you need remote access.

## Building from source

You need a Linux/macOS environment with `make`, `tar`, `ar`, and `python3`:

```sh
git clone https://github.com/stumarti/Enigma2-Bouquet-to-M3U.git
cd Enigma2-Bouquet-to-M3U
make ipk                     # version taken from CONTROL/control
make ipk VERSION=1.2.0-test  # or override it
```

The IPK will be in `dist/`. The version is written into the package metadata and into the plugin (`__version__`, shown in its title bar).

### Running the tests

The unit tests use only the Python standard library, so no box or extra packages are needed:

```sh
make test
```

They cover the M3U/XMLTV generator (with OpenWebif responses faked), the HTTP server (URL paths, the access allow-list) and the plugin's settings screen. enigma2's own modules don't exist off-box, so `tests/__init__.py` installs small stand-ins for the parts the plugin uses. CI runs the tests before every build.

## Developing against a real receiver

`tools/boxview.py` lets you (or Claude Code) see and drive the receiver from your desktop while you work on the plugin. It uses OpenWebif's screen grab and remote-control API and the box's stream port, so nothing extra is installed on the receiver. It needs only Python 3, plus ffmpeg if you want MP4 videos.

```sh
export BOXVIEW_HOST=192.168.11.244      # Windows PowerShell: $env:BOXVIEW_HOST="192.168.11.244"

python3 tools/boxview.py shot                     # screenshot (video + menus) -> debug/
python3 tools/boxview.py shot --mode osd          # menus only, no TV picture
python3 tools/boxview.py key menu down ok --shot  # press remote keys, then screenshot
python3 tools/boxview.py record -s 15 --fps 2     # screen grabs over time -> MP4 (and the frames)
python3 tools/boxview.py clip -s 10               # 10 s of the live channel -> .ts
python3 tools/boxview.py info                     # current channel, standby, image details
python3 tools/boxview.py serve                    # live view + remote at http://127.0.0.1:8765/
```

- Every command prints the path of the file it saved, under `debug/` (git-ignored).
- Keys: `power ok exit menu up down left right red green yellow blue info epg chup chdown volup voldown 0`–`9` and more (see `KEYS` in the script), or a raw key code. Add `--long` for a long press.
- `serve` also exposes endpoints: `/screen.jpg`, `/osd.jpg`, `/video.jpg`, `/info`, and `POST /key/<name>`. It only listens on this PC unless you pass `--bind 0.0.0.0`.
- If OpenWebif asks for a login, set `BOXVIEW_USER` and `BOXVIEW_PASSWORD`.

### Getting your changes onto the box

There are two ways:

- **Push, then let the box pull from GitHub.** `make box-update BOX=192.168.11.244 BRANCH=my-branch` has the receiver download that branch's latest code from GitHub, copy it over the installed plugin and restart enigma2. The version shows as e.g. `1.3.0+git.abc1234`, so you can see which commit is running. Leave out `BRANCH` to go back to the latest release.
- **Send your working copy directly.** `make deploy BOX=192.168.11.244` builds the IPK locally, copies it over SSH, reinstalls it and restarts enigma2. Use this for changes you haven't pushed.

Both need root SSH access to the box. The update script also works on the box by itself, without a desktop clone:

```sh
wget -qO- https://raw.githubusercontent.com/stumarti/Enigma2-Bouquet-to-M3U/main/tools/box-update.sh | sh                    # latest release
wget -qO- https://raw.githubusercontent.com/stumarti/Enigma2-Bouquet-to-M3U/main/tools/box-update.sh | sh -s -- --branch main # latest code on main
```

`--branch` needs the release package installed first, and `--no-restart` skips restarting enigma2.

## Continuous integration and releases

`.github/workflows/build.yml` builds the IPK on every push to `main`, every pull request and every `v*` (or `V*`) tag:

- **Pushes and PRs** produce a development build versioned `<control version>+git<run>.<sha>`, e.g. `1.1.0+git12.abc1234`. Download it from the run's **Artifacts** section on the Actions tab.
- **Tags** (`v1.2.0`) build using the tag's version and publish a GitHub Release with generated notes. The release carries two copies of the IPK: the versioned file and `enigma2-plugin-extensions-bouquettom3u.ipk`, a copy with a fixed name that the `releases/latest/download` link above uses.

To cut a release:

1. Bump `Version:` in `CONTROL/control` (e.g. `1.2.0`) and commit it.
2. Tag and push:

   ```sh
   git tag v1.2.0
   git push origin main v1.2.0
   ```

The workflow warns if the tag and `CONTROL/control` disagree. The tag version wins.

**Test releases:** a tag with a suffix, such as `v1.2.0-rc1`, publishes a GitHub *pre-release*. It's packaged as version `1.2.0~rc1`, so opkg treats it as older than the final `1.2.0` and upgrades cleanly. Pre-releases don't count as "latest", so the install link above keeps pointing at the newest stable version. To install one on a box:

```sh
wget -O /tmp/bouquettom3u.ipk https://github.com/stumarti/Enigma2-Bouquet-to-M3U/releases/download/v1.2.0-rc1/enigma2-plugin-extensions-bouquettom3u.ipk && opkg install /tmp/bouquettom3u.ipk && init 4 && sleep 3 && init 3
```

Tags must start with `v` or `V`, e.g. `v1.3.0`.

## For feed and image maintainers

Bouquet to M3U is ready to package in an image or plugin feed:

- **Prebuilt IPK:** every GitHub release has an `Architecture: all` IPK with full metadata (Homepage, Source, License, Depends). You can add it to a feed as it is.
- **Build from source:** [`contrib/openembedded/enigma2-plugin-extensions-bouquettom3u.bb`](contrib/openembedded/enigma2-plugin-extensions-bouquettom3u.bb) is a BitBake recipe (`allarch`, `gitpkgv`) that installs the plugin into `${libdir}/enigma2/python/Plugins/Extensions/BouquetToM3U` and stamps the version. Drop it into your enigma2-plugins layer. Pin `SRCREV` to a release tag's commit if you prefer reproducible builds.
- **Runtime dependencies:** OpenWebif, plus the Python 3 core, json, html, compression, netclient and netserver modules.
- **Maintainer scripts:** they skip on-box steps when `$D` is set, so offline rootfs installs are safe.
- **Changelog:** see [CHANGELOG.md](CHANGELOG.md).

## Uninstall

```sh
opkg remove enigma2-plugin-extensions-bouquettom3u && init 4 && sleep 3 && init 3
```

The output directory `/var/www/m3u` is left in place so any IPTV apps referencing it don't break immediately. Remove it manually if you want a clean state:

```sh
rm -rf /var/www/m3u
```

## Project layout

```
.
├── CONTROL/              opkg package metadata
│   ├── control           name, version, deps
│   ├── postinst          post-install hook
│   ├── prerm             pre-uninstall hook
│   └── postrm            post-uninstall cleanup
├── src/BouquetToM3U/     Enigma 2 plugin sources
│   ├── __init__.py
│   ├── plugin.py         UI, lifecycle, config, scheduling
│   ├── generator.py      M3U + XMLTV generation
│   ├── httpserver.py     bundled background HTTP server
│   └── plugin.png        icon shown in Plugin Browser
├── .github/workflows/    CI build + release workflow
├── contrib/openembedded/ BitBake recipe for feeds / images
├── dist/                 locally built IPKs (not committed)
├── tests/                unit tests (`make test`)
├── tools/boxview.py      screenshots / remote control for development
├── tools/box-update.sh   update the box from GitHub (release or branch)
├── Makefile              `make ipk` to build
├── CHANGELOG.md          release notes
├── README.md             this file
└── LICENSE
```

## License

MIT. See [LICENSE](LICENSE).

## Acknowledgements

Built for and tested on PurE2 / Zgemma H7. Uses OpenWebif's `/api/getservices` and `/api/epgservice` endpoints for service enumeration and EPG retrieval — thanks to the OpenWebif team for making them stable and well-documented.
