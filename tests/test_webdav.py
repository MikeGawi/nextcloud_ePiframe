from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
import requests
import requests_mock as requests_mock_module

from epiframe.photos.model import Details
from nextcloud_ePiframe.webdav import Entry, WebDav, WebDavError

SERVER = "http://cloud.local:8080"
ROOT = f"{SERVER}/remote.php/dav/files/ann%20b/"
PREFIX = "/remote.php/dav/files/ann%20b/"
MODIFIED = "Sat, 26 Dec 2026 10:38:54 GMT"

PHOTO_PROPS = (
    "<d:getcontenttype>image/jpeg</d:getcontenttype><oc:fileid>96</oc:fileid>"
    "<nc:metadata-photos-size><width>400</width><height>600</height>"
    "</nc:metadata-photos-size>"
    "<nc:metadata-photos-original_date_time>1720960200"
    "</nc:metadata-photos-original_date_time>"
    "<nc:metadata-photos-gps><latitude>52.2</latitude><longitude>21</longitude>"
    "</nc:metadata-photos-gps>"
)


def response(
    path: str, props: str = "", *, folder: bool = False, tag: str = "abc"
) -> str:
    kind = "<d:collection/>" if folder else ""
    etag = f"<d:getetag>&quot;{tag}&quot;</d:getetag>" if tag else ""
    return (
        f"<d:response><d:href>{PREFIX}{path}</d:href><d:propstat><d:prop>"
        f"<d:resourcetype>{kind}</d:resourcetype>{etag}"
        f"<d:getlastmodified>{MODIFIED}</d:getlastmodified>{props}"
        "</d:prop><d:status>HTTP/1.1 200 OK</d:status></d:propstat>"
        "<d:propstat><d:prop><nc:metadata-photos-gps/></d:prop>"
        "<d:status>HTTP/1.1 404 Not Found</d:status></d:propstat></d:response>"
    )


def multistatus(*responses: str) -> dict[str, Any]:
    body = (
        '<?xml version="1.0"?><d:multistatus xmlns:d="DAV:"'
        ' xmlns:oc="http://owncloud.org/ns" xmlns:nc="http://nextcloud.org/ns">'
        f"{''.join(responses)}</d:multistatus>"
    )
    return {"status_code": 207, "text": body}


@pytest.fixture
def webdav() -> WebDav:
    return WebDav(ROOT.rstrip("/"), ("ann b", "app-password"))


def test_entries(webdav: WebDav, requests_mock: requests_mock_module.Mocker) -> None:
    requests_mock.register_uri(
        "PROPFIND",
        f"{ROOT}Photos/Na%20pla%C5%BCy",
        **multistatus(
            response("Photos/Na%20pla%C5%BCy/", folder=True),
            response("Photos/Na%20pla%C5%BCy/a%201.jpg", PHOTO_PROPS),
            response("Photos/Na%20pla%C5%BCy/Sub/", folder=True, tag=""),
        ),
    )

    folder, photo, sub = webdav.entries("/Photos/Na plaży/")

    assert folder.path == "Photos/Na plaży"
    assert folder.folder
    assert folder.details is None
    assert photo == Entry(
        "Photos/Na plaży/a 1.jpg",
        False,
        "abc",
        datetime(2026, 12, 26, 10, 38, 54, tzinfo=UTC),
        "image/jpeg",
        "96",
        Details(datetime(2024, 7, 14, 12, 30), 400, 600, 52.2, 21.0),
    )
    assert photo.name == "a 1.jpg"
    assert sub.tag == MODIFIED  # no ETag: the time of the change
    request = requests_mock.last_request
    assert request is not None
    assert request.headers["Depth"] == "1"
    assert request.headers["Authorization"].startswith("Basic ")


@pytest.mark.parametrize(
    ("props", "details"),
    [
        ("", None),
        ("<d:getlastmodified>never</d:getlastmodified>", None),
        (
            "<nc:metadata-photos-size><width>x</width></nc:metadata-photos-size>"
            "<nc:metadata-photos-original_date_time>0"
            "</nc:metadata-photos-original_date_time>",
            Details(datetime(1970, 1, 1)),
        ),
        (
            "<nc:metadata-photos-gps><latitude>1.5</latitude></nc:metadata-photos-gps>",
            Details(latitude=1.5),
        ),
    ],
)
def test_details(
    webdav: WebDav,
    requests_mock: requests_mock_module.Mocker,
    props: str,
    details: Details | None,
) -> None:
    body = multistatus(response("a.png", props)).copy()
    body["text"] = body["text"].replace(
        f"<d:getlastmodified>{MODIFIED}</d:getlastmodified>", ""
    )
    requests_mock.register_uri("PROPFIND", f"{ROOT}a.png", **body)

    (entry,) = webdav.entries("a.png", "0")

    assert entry.details == details
    assert entry.modified is None
    assert entry.tag == "abc"


def test_full_address_in_href(
    webdav: WebDav, requests_mock: requests_mock_module.Mocker
) -> None:
    body = multistatus(response("x.jpg"))
    body["text"] = body["text"].replace(PREFIX, SERVER + PREFIX)
    requests_mock.register_uri("PROPFIND", ROOT, **body)

    assert webdav.entries("")[0].path == "x.jpg"


@pytest.mark.parametrize(
    ("answer", "message"),
    [
        ({"status_code": 404}, "answered 404"),
        ({"status_code": 200, "text": "<html>"}, "No WebDAV folder at /"),
        ({"status_code": 207, "text": "<html"}, "Not a WebDAV answer"),
        ({"exc": requests.ConnectionError("refused")}, "can't be reached: refused"),
    ],
)
def test_errors(
    webdav: WebDav,
    requests_mock: requests_mock_module.Mocker,
    answer: dict[str, Any],
    message: str,
) -> None:
    requests_mock.register_uri("PROPFIND", ROOT, **answer)

    with pytest.raises(WebDavError, match=message):
        webdav.entries("")


def test_signature(webdav: WebDav, requests_mock: requests_mock_module.Mocker) -> None:
    requests_mock.register_uri(
        "PROPFIND", f"{ROOT}A", **multistatus(response("A/", folder=True, tag="1"))
    )
    requests_mock.register_uri(
        "PROPFIND", f"{ROOT}B", **multistatus(response("B/", folder=True, tag="2"))
    )

    first = webdav.signature(["A", "B"])

    assert len(first) == 16
    assert first == webdav.signature(["A", "B"])
    assert first != webdav.signature(["B", "A"])


def test_download(
    webdav: WebDav, requests_mock: requests_mock_module.Mocker, tmp_path: Path
) -> None:
    requests_mock.get(f"{ROOT}a.jpg", content=b"photo")

    path = webdav.download(webdav.url("a.jpg"), tmp_path / "origphoto.jpg")

    assert path.read_bytes() == b"photo"


def test_own_session() -> None:
    session = requests.Session()

    assert WebDav(ROOT, ("a", "b"), session).session is session
    assert session.auth == ("a", "b")


@pytest.mark.parametrize(
    ("answer", "message"),
    [
        ({"status_code": 401}, "answered 401 for"),
        ({"exc": requests.ConnectionError("cut")}, "can't be reached: cut"),
    ],
)
def test_download_errors(
    webdav: WebDav,
    requests_mock: requests_mock_module.Mocker,
    tmp_path: Path,
    answer: dict[str, Any],
    message: str,
) -> None:
    requests_mock.get(f"{ROOT}a.jpg", **answer)

    with pytest.raises(WebDavError, match=message):
        webdav.download(webdav.url("a.jpg"), tmp_path / "origphoto.jpg")
    assert list(tmp_path.iterdir()) == []  # nothing half-written left
