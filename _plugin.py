"""Nextcloud_ePiframe: the photos of Nextcloud or a WebDAV server (ePiframe 2.6+).

The photos of the chosen ``folders`` (with their subfolders) are an ePiframe
photo source like Google Drive: the background indexing lists them a few
folders at a time; at every photo change one cheap request per folder checks
its ETag, which Nextcloud changes with every file below it, and a change lists
them again in the background. The frame downloads only the photo it is about to
show: the original, or for HEIC and RAW files the JPEG preview of Nextcloud.
"""

import json
import re
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import quote

from epiframe.config.property import ConfigProperty, PropertyType
from epiframe.photos.model import Photo
from epiframe.plugins.base import ListAgain, SourceChanges
from epiframe.plugins.base import Plugin as PluginBase

from .webdav import Entry, WebDav, WebDavError

URL = re.compile(r"^https?://\S+$")
NEXTCLOUD, WEBDAV = "nextcloud", "webdav"
FOLDERS, SIGNATURE = "folders", "signature"  # the parts of the token
PAGE = 500  # photos of a page of the whole listing (at least)
# the files ImageMagick of a Raspberry Pi reads; others: the preview of Nextcloud
ORIGINAL_SUFFIXES = frozenset(
    {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".tif", ".tiff"}
)
PREVIEW = "index.php/core/preview?fileId={}&x=4096&y=4096&a=1"
UNKNOWN_TIME = datetime(1970, 1, 1, tzinfo=UTC)  # a server without the times
Token = dict[str, list[str] | str]


def check_url(value: str) -> None:
    if not URL.match(value):
        raise ValueError("the address of the server: http://... or https://...")


class Plugin(PluginBase):
    name = "Nextcloud"
    author = "MikeGawi"
    description = "The photos of folders of Nextcloud or of another WebDAV server"
    site = "https://github.com/MikeGawi/nextcloud_ePiframe"
    info = "WebDAV with an app password, LGPL-2.1"
    requires = "2.6"

    def settings(self) -> list[ConfigProperty]:
        enabled = "is_enabled"
        return [
            *super().settings(),  # is_enabled
            ConfigProperty("url", check=check_url, dependency=enabled),
            ConfigProperty("server", possible=[NEXTCLOUD, WEBDAV]),
            ConfigProperty("username", dependency=enabled),
            ConfigProperty("password", PropertyType.PASSWORD, dependency=enabled),
            ConfigProperty(
                "folders", PropertyType.STRING_LIST, not_empty=False, delimiter=","
            ),
            ConfigProperty("subfolders", PropertyType.BOOLEAN),
        ]

    @property
    def nextcloud(self) -> bool:
        return self.config.get("server") == NEXTCLOUD

    def webdav(self) -> WebDav:
        url = self.config.get("url").rstrip("/")
        user = self.config.get("username")
        if self.nextcloud:
            url = f"{url}/remote.php/dav/files/{quote(user)}"
        return WebDav(url, (user, self.config.get("password")))

    def folders(self) -> list[str]:
        """The chosen folders (``[""]``: the whole root)."""
        names = [name.strip(" /") for name in self.config.get("folders").split(",")]
        return [name for name in names if name] or [""]

    # -------------------------------------------------------------- the source

    def source_changes(self, token: str | None) -> SourceChanges:
        webdav = self.webdav()
        folders = self.folders()
        state: Token = json.loads(token) if token else {}
        if token is None:
            state = {FOLDERS: folders, SIGNATURE: webdav.signature(folders)}
        if FOLDERS in state:
            return self._listing(webdav, state)
        if webdav.signature(folders) != state[SIGNATURE]:
            raise ListAgain  # something changed below the folders: list them again
        return SourceChanges(token=json.dumps(state))

    def _listing(self, webdav: WebDav, state: Token) -> SourceChanges:
        """The photos of the next folders of the whole listing."""
        waiting = list(state[FOLDERS])
        photos: list[Photo] = []
        while waiting and len(photos) < PAGE:
            folder = waiting.pop(0)
            entries = [one for one in webdav.entries(folder) if one.path != folder]
            if self.config.getint("subfolders"):
                waiting += [one.path for one in entries if one.folder]
            photos += [self._photo(one) for one in entries if _is_photo(one)]
        if waiting:
            following = {FOLDERS: waiting, SIGNATURE: state[SIGNATURE]}
            return SourceChanges(photos, token=json.dumps(following), more=True)
        return SourceChanges(photos, token=json.dumps({SIGNATURE: state[SIGNATURE]}))

    def _photo(self, entry: Entry) -> Photo:
        modified = entry.modified or UNKNOWN_TIME
        return Photo(entry.path, self.source, modified, entry.details)

    def fetch_photo(self, photo: Photo, directory: Path, name: str) -> Path:
        webdav = self.webdav()
        suffix = Path(photo.id).suffix.lower()
        if suffix in ORIGINAL_SUFFIXES or not self.nextcloud:
            return webdav.download(webdav.url(photo.id), directory / f"{name}{suffix}")
        try:
            return self._preview(webdav, photo, directory / f"{name}.jpg")
        except WebDavError as error:  # no preview of the format: the original
            self.logger.warning(f"No preview of {photo.id}: {error}")
            return webdav.download(webdav.url(photo.id), directory / f"{name}{suffix}")

    def _preview(self, webdav: WebDav, photo: Photo, target: Path) -> Path:
        file_id = webdav.entries(photo.id, "0")[0].file_id
        server = self.config.get("url").rstrip("/")
        return webdav.download(f"{server}/{PREVIEW.format(quote(file_id))}", target)


def _is_photo(entry: Entry) -> bool:
    """An image file, not a hidden one."""
    return (
        not entry.folder
        and entry.mime.startswith("image/")
        and not entry.name.startswith(".")
    )
