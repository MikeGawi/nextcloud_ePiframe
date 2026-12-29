"""A small WebDAV client: the entries of a folder (``PROPFIND``) and the files.

Nextcloud gives more of a photo with its own properties: the upright size, the
time taken and the place (``nc:metadata-photos-*``, Nextcloud 28 and newer), and
the file id for its previews. Other servers give the plain WebDAV properties.
"""

import hashlib
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote, urlsplit

import requests

from epiframe.core.network import download_file
from epiframe.photos.model import Details
from epiframe.plugins.network import TIMEOUT, new_session

DAV, NC, OC = "DAV:", "http://nextcloud.org/ns", "http://owncloud.org/ns"
PROPFIND = f"""<?xml version="1.0"?>
<d:propfind xmlns:d="{DAV}" xmlns:oc="{OC}" xmlns:nc="{NC}"><d:prop>
<d:resourcetype/><d:getetag/><d:getlastmodified/><d:getcontenttype/><oc:fileid/>
<nc:metadata-photos-size/><nc:metadata-photos-original_date_time/>
<nc:metadata-photos-gps/></d:prop></d:propfind>"""
MULTI_STATUS = 207


class WebDavError(Exception):
    """The server can't be reached, answered an error or something else than
    WebDAV."""


@dataclass(frozen=True)
class Entry:
    """A file or a folder: ``path`` below the root of the server (no slash at
    either end)."""

    path: str
    folder: bool
    tag: str  # the ETag, else the time of the last change: changes with it
    modified: datetime | None
    mime: str
    file_id: str
    details: Details | None

    @property
    def name(self) -> str:
        return self.path.rsplit("/", 1)[-1]


def _tag(name: str, space: str = DAV) -> str:
    """The tag ``name`` of the XML name ``space`` (none: ``""``)."""
    return f"{{{space}}}{name}" if space else name


def _text(prop: ET.Element, name: str, space: str = DAV) -> str:
    found = prop.find(_tag(name, space))
    return (found.text or "").strip() if found is not None else ""


def _modified(value: str) -> datetime | None:
    try:
        return parsedate_to_datetime(value) if value else None
    except (TypeError, ValueError):
        return None


def _number(text: str) -> float | None:
    try:
        return float(text)
    except ValueError:
        return None


def details_of(prop: ET.Element) -> Details | None:
    """What Nextcloud knows of the photo (``None``: nothing)."""
    size = prop.find(_tag("metadata-photos-size", NC))
    gps = prop.find(_tag("metadata-photos-gps", NC))
    stamp = _number(_text(prop, "metadata-photos-original_date_time", NC))
    width = _number(_text(size, "width", "")) if size is not None else None
    height = _number(_text(size, "height", "")) if size is not None else None
    latitude = _number(_text(gps, "latitude", "")) if gps is not None else None
    longitude = _number(_text(gps, "longitude", "")) if gps is not None else None
    if stamp is None and width is None and latitude is None:
        return None
    return Details(
        # the EXIF time is kept as if it were UTC: the time of the camera
        taken=_naive(stamp),
        width=int(width) if width else None,
        height=int(height) if height else None,
        latitude=latitude,
        longitude=longitude,
    )


def _naive(stamp: float | None) -> datetime | None:
    if stamp is None:
        return None
    return datetime.fromtimestamp(stamp, UTC).replace(tzinfo=None)


class WebDav:
    """The WebDAV server with the folder ``root`` (an address ending with ``/``)
    as the user ``auth``."""

    def __init__(
        self,
        root: str,
        auth: tuple[str, str],
        session: requests.Session | None = None,
    ) -> None:
        self.root = root if root.endswith("/") else f"{root}/"
        self.prefix = unquote(urlsplit(self.root).path)
        self.session = session or new_session()
        self.session.auth = auth

    def url(self, path: str) -> str:
        return self.root + quote(path.strip("/"))

    def entries(self, path: str, depth: str = "1") -> list[Entry]:
        """The folder ``path`` and its entries (``depth="0"``: only it)."""
        response = self._send(
            "PROPFIND",
            self.url(path),
            data=PROPFIND.encode(),
            headers={"Depth": depth, "Content-Type": "application/xml"},
        )
        if response.status_code != MULTI_STATUS:
            raise WebDavError(f"No WebDAV folder at {path or '/'} of the server")
        try:
            tree = ET.fromstring(response.content)  # noqa: S314 (the user's server)
        except ET.ParseError as error:
            raise WebDavError(f"Not a WebDAV answer: {error}") from error
        return [self._entry(item) for item in tree.iter(_tag("response"))]

    def _entry(self, item: ET.Element) -> Entry:
        href = unquote(urlsplit(_text(item, "href")).path)
        path = href.removeprefix(self.prefix).strip("/")
        prop = _found_props(item)
        kind = prop.find(_tag("resourcetype"))
        folder = kind is not None and kind.find(_tag("collection")) is not None
        modified = _text(prop, "getlastmodified")
        return Entry(
            path,
            folder,
            _text(prop, "getetag").strip('"') or modified,
            _modified(modified),
            _text(prop, "getcontenttype").split(";")[0].strip().lower(),
            _text(prop, "fileid", OC),
            None if folder else details_of(prop),
        )

    def signature(self, folders: list[str]) -> str:
        """A short fingerprint of ``folders`` that changes with their content
        (Nextcloud changes the ETag of a folder with every file below it)."""
        tags = [self.entries(folder, "0")[0].tag for folder in folders]
        return hashlib.sha256("\n".join(tags).encode()).hexdigest()[:16]

    def download(self, url: str, target: Path) -> Path:
        """Save the file at ``url`` as ``target`` (a temporary file first: no
        broken photo after a network error)."""
        try:
            return download_file(url, target, TIMEOUT, self.session)
        except requests.HTTPError as error:
            status = error.response.status_code if error.response is not None else 0
            raise WebDavError(f"The server answered {status} for {url}") from error
        except requests.RequestException as error:
            raise WebDavError(f"The server can't be reached: {error}") from error

    def _send(self, method: str, url: str, **arguments: Any) -> requests.Response:
        try:
            response = self.session.request(method, url, **arguments)
        except requests.RequestException as error:
            raise WebDavError(f"The server can't be reached: {error}") from error
        if response.status_code >= 400:
            response.close()
            raise WebDavError(f"The server answered {response.status_code} for {url}")
        return response


def _found_props(item: ET.Element) -> ET.Element:
    """The properties of ``item`` the server has (status 200), together."""
    props = ET.Element(_tag("prop"))
    for stat in item.iter(_tag("propstat")):
        if " 200 " in f"{_text(stat, 'status')} ":
            found = stat.find(_tag("prop"))
            props.extend(list(found) if found is not None else [])
    return props
