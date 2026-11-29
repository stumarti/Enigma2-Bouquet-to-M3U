# Bouquet to M3U

Enigma 2 plugin (Python 3) that exports a bouquet as an M3U playlist and XMLTV EPG over HTTP. Sources are in `src/BouquetToM3U/`, packaging in `CONTROL/` and the `Makefile`.

## Checks

- `make test` runs the unit tests (stdlib `unittest`; enigma2 modules are faked in `tests/__init__.py`). Run it before every commit.
- `make ipk` builds the package into `dist/`.

## The development receiver

A receiver is on the LAN at `192.168.11.244` (OpenWebif on port 80). Use `tools/boxview.py` to see what's on screen and to drive it:

```sh
export BOXVIEW_HOST=192.168.11.244
python3 tools/boxview.py shot                     # prints the PNG path; Read it to see the screen
python3 tools/boxview.py key menu down ok --shot  # press keys, then screenshot
python3 tools/boxview.py record -s 10 --fps 2     # frames + MP4 under debug/record-*/
python3 tools/boxview.py info                     # current channel / standby as JSON
```

- To look at a video, Read some of the JPEG frames in the `debug/record-*` folder: you can't view the MP4.
- To get code onto the box (both restart enigma2 and interrupt whatever is being watched, so ask first):
  - `make box-update BOX=192.168.11.244 BRANCH=<branch>`: the box pulls that branch's latest pushed code from GitHub. Push first. Leave out `BRANCH` to go back to the latest release.
  - `make deploy BOX=192.168.11.244`: copies the local working copy (unpushed changes) over SSH.
- After either, check the version in the plugin's title bar, or use `info`. A branch install shows as `<version>+git.<commit>`.
- Opening the plugin: `key menu`, then navigate to Plugins → Bouquet to M3U, or use the blue Extensions button on most images. Take a screenshot after each step rather than pressing keys blind.
- Never press `power` or change channels without asking: someone may be watching.
