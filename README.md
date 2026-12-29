# Nextcloud_ePiframe

<img src="https://raw.githubusercontent.com/MikeGawi/nextcloud_ePiframe/badges/tests.svg" alt="tests"> <img src="https://raw.githubusercontent.com/MikeGawi/nextcloud_ePiframe/badges/coverage.svg" alt="coverage"> <img src="https://raw.githubusercontent.com/MikeGawi/nextcloud_ePiframe/badges/ruff.svg" alt="ruff"> <img src="https://raw.githubusercontent.com/MikeGawi/nextcloud_ePiframe/badges/mypy.svg" alt="mypy"> <img src="https://raw.githubusercontent.com/MikeGawi/nextcloud_ePiframe/badges/epiframe.svg" alt="ePiframe">

Shows the photos of folders of [Nextcloud](https://nextcloud.com/) (or of another WebDAV server: ownCloud, a NAS,
Apache, `rclone serve webdav`) on [ePiframe](https://github.com/MikeGawi/ePiframe).

This plugin has been created with the [ePiframe_plugin](https://github.com/MikeGawi/ePiframe_plugin) template.

## Requirements

* [ePiframe](https://github.com/MikeGawi/ePiframe) 2.6 or newer (photo sources listed in the background). An older
  ePiframe doesn't load the plugin and says so in the log and on the *Plugins* page.
* A Nextcloud (the time taken, the size and the place of the photos from Nextcloud 28) or a WebDAV server that the
  frame can reach. Nothing else to install.

## How it works

* The photos are a photo source of ePiframe, next to the local folder and Google Drive: the
  [filters, the order and the cadence](https://github.com/MikeGawi/ePiframe/blob/master/INSTALL.md#configuration)
  of ePiframe apply to them.
* The image files of `folders` (default `Photos`) and their subfolders (`subfolders=1`) are shown; videos and hidden
  files (`.name`) are left out.
* The folders are listed in the background, a few at a time (a big library doesn't slow the photo changes). At every
  photo change one small request per folder checks its ETag, which Nextcloud changes with every file below it: after
  a change (a photo added, removed or edited) the folders are listed again in the background. A WebDAV server that
  doesn't change the ETag of a folder with its subfolders shows the changes of the subfolders at the weekly listing
  (or at once after a change of the plugin settings).
* Only the photo about to be shown is downloaded: the original (downloadable in the WebUI and the bot, the blurred
  background of the whole photo), or for HEIC, RAW and other formats the frame can't read the JPEG preview of
  Nextcloud. Nextcloud makes previews of HEIC only with the HEIC preview provider on (`enabledPreviewProviders` with
  `OC\Preview\HEIC` in its `config.php`, ImageMagick with HEIC on the server); without a preview, and on another WebDAV
  server, the original is downloaded.
* With Nextcloud the time taken, the size and the place come from the server: the photo info stamp shows them and
  two portrait photos can stand side by side (`photo_pairs`).
* Without the connection to the server the frame keeps the photos it knows (an unreachable server is not "all
  photos removed") and shows the photos it has offline; the problem is on the *Diagnostics* page of the WebUI.

## Nextcloud setup

In Nextcloud: *Personal settings → Security → Devices & sessions → Create new app password* (e.g. "ePiframe"):
`username` is the login name shown there, `password` the app password (not the password of your account; it can be
revoked there at any time). With two-factor authentication an app password is the only way.

Another WebDAV server: `server=webdav`, `url` the WebDAV address of the folder with the photos (e.g.
`https://nas.local:5006/photo`), `username` and `password` of the server, `folders` below that address (empty: all).

## Installation

On ePiframe 2.6 or newer: *Plugins - Install* in the WebUI, then restart the service (*Tools - Restart Service*).

By hand, on working ePiframe:

* Clone to ePiframe plugins path:
	```
	cd <ePiframe path>/plugins
	git clone https://github.com/MikeGawi/nextcloud_ePiframe nextcloud_ePiframe
	```

OR

* Download and extract:
	```
	cd <ePiframe path>/plugins
	wget -q https://github.com/MikeGawi/nextcloud_ePiframe/archive/master.zip -O nextcloud_ePiframe.zip
	unzip nextcloud_ePiframe.zip
	mv nextcloud_ePiframe-master nextcloud_ePiframe
	rm nextcloud_ePiframe.zip
	```

With the ePiframe DEB package the plugins folder is */var/lib/epiframe/plugins* (owned by the `epiframe` user:
`cd /var/lib/epiframe/plugins` and `sudo -u epiframe git clone ...`).

The plugin folder name must stay a valid Python name (letters, digits, `_`), e.g. `nextcloud_ePiframe`: ePiframe
skips plugins in folders with dashes or dots.

## Configuration

* Configure with the file [*config.cfg*](https://github.com/MikeGawi/nextcloud_ePiframe/blob/master/config.cfg) inside
  *ePiframe_path/plugins/nextcloud_ePiframe*

OR

* In ePiframe WebUI (if enabled) under *Plugins - Nextcloud*

| Entry | Default | |
|-------|---------|---|
| `is_enabled` | `0` | Turn the plugin on |
| `url` | | Nextcloud: its address, as in the browser (`http://192.168.1.10:8080`, `https://cloud.example.com/nextcloud`); `webdav`: the WebDAV address of the folder |
| `server` | `nextcloud` | `nextcloud`, or `webdav` for another WebDAV server |
| `username` | | The user of the server |
| `password` | | Nextcloud: an app password (see Nextcloud setup); hidden in the WebUI, the API and the support bundle |
| `folders` | `Photos` | The folders with the photos, separated with commas (e.g. `Photos,Family/2024`); empty: all files |
| `subfolders` | `1` | Also the photos of the subfolders |

Check the configuration with `epiframe check-config` and restart the ePiframe service (*Tools - Restart Service* in
the WebUI or `sudo systemctl restart ePiframe`). The first listing runs in the background: `epiframe index` runs it
at once and says how many photos were listed.

## Development

The tests run in the ePiframe environment (a checkout of ePiframe 2.6 or newer, set up with `uv sync`; the test
fixtures are in `epiframe.plugins.testing`):

```
cd <ePiframe checkout>/plugins
git clone https://github.com/MikeGawi/nextcloud_ePiframe nextcloud_ePiframe
cd nextcloud_ePiframe
uv run --project ../.. ruff check . && uv run --project ../.. ruff format --check .
uv run --project ../.. pytest --cov
(cd .. && uv run --project .. mypy --config-file nextcloud_ePiframe/pyproject.toml -p nextcloud_ePiframe)
```

The [workflow](.github/workflows/plugin.yml) runs the same on every push and pull request (the shared workflow of
[ePiframe_plugin](https://github.com/MikeGawi/ePiframe_plugin/blob/master/docs/SETUP.md#ci-and-badges)) and keeps
the badges up to date.

## License

[LGPL-2.1](LICENSE). Nextcloud is a trademark of Nextcloud GmbH; this plugin is not made by them.
