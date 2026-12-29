import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
import requests_mock as requests_mock_module

from epiframe.photos.model import Photo
from epiframe.plugins.base import ListAgain
from epiframe.plugins.testing import MakePlugin, check_plugin
from nextcloud_ePiframe import _plugin
from nextcloud_ePiframe._plugin import UNKNOWN_TIME, Plugin, check_url
from nextcloud_ePiframe.tests.test_webdav import (
    PHOTO_PROPS,
    ROOT,
    SERVER,
    multistatus,
    response,
)

PNG = "<d:getcontenttype>image/png</d:getcontenttype>"


@pytest.fixture
def plugin(make_plugin: MakePlugin) -> Plugin:
    made = make_plugin(url=f"{SERVER}/", username="ann b", password="secret")  # noqa: S106
    assert isinstance(made, Plugin)
    return made


@pytest.fixture
def library(requests_mock: requests_mock_module.Mocker) -> None:
    """Photos/ with a photo, a video, a hidden file and Photos/2024/ with one."""
    requests_mock.register_uri(
        "PROPFIND",
        f"{ROOT}Photos",
        [
            multistatus(response("Photos/", folder=True, tag="root-1")),  # depth 0
            multistatus(
                response("Photos/", folder=True, tag="root-1"),
                response("Photos/a.jpg", PHOTO_PROPS),
                response(
                    "Photos/v.mp4", "<d:getcontenttype>video/mp4</d:getcontenttype>"
                ),
                response("Photos/.hidden.png", PNG),
                response("Photos/2024/", folder=True),
            ),
        ],
    )
    requests_mock.register_uri(
        "PROPFIND",
        f"{ROOT}Photos/2024",
        **multistatus(
            response("Photos/2024/", folder=True), response("Photos/2024/b.png", PNG)
        ),
    )


def test_plugin(plugin: Plugin) -> None:
    check_plugin(plugin)
    assert plugin.implements("source_changes")
    assert plugin.implements("fetch_photo")


def test_check_url() -> None:
    check_url("https://cloud.example.com/nextcloud")
    with pytest.raises(ValueError, match="http"):
        check_url("cloud.example.com")


def test_addresses(make_plugin: MakePlugin) -> None:
    nextcloud = make_plugin(url=f"{SERVER}/", username="ann b")
    webdav = make_plugin(url="https://nas/dav/photos", server="webdav")
    assert isinstance(nextcloud, Plugin)
    assert isinstance(webdav, Plugin)

    assert nextcloud.webdav().root == ROOT
    assert webdav.webdav().root == "https://nas/dav/photos/"
    assert not webdav.nextcloud


@pytest.mark.parametrize(
    ("value", "folders"),
    [
        ("Photos", ["Photos"]),
        (" /Photos/ , Family/2024,", ["Photos", "Family/2024"]),
        ("", [""]),
    ],
)
def test_folders(make_plugin: MakePlugin, value: str, folders: list[str]) -> None:
    plugin = make_plugin(folders=value)
    assert isinstance(plugin, Plugin)

    assert plugin.folders() == folders


def test_the_whole_listing(plugin: Plugin, library: None) -> None:
    listed = plugin.source_changes(None)

    assert [photo.id for photo in listed.photos] == [
        "Photos/a.jpg",
        "Photos/2024/b.png",
    ]
    assert listed.photos[0].source == plugin.source
    assert listed.photos[0].details is not None
    assert listed.photos[0].created == local(
        datetime(2026, 12, 26, 10, 38, 54, tzinfo=UTC)
    )
    assert not listed.more
    assert json.loads(listed.token) == {
        "signature": json.loads(listed.token)["signature"]
    }


def test_without_subfolders(make_plugin: MakePlugin, library: None) -> None:
    plugin = make_plugin(url=SERVER, username="ann b", subfolders="0")

    listed = plugin.source_changes(None)

    assert [photo.id for photo in listed.photos] == ["Photos/a.jpg"]


def test_pages(plugin: Plugin, library: None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_plugin, "PAGE", 1)

    first = plugin.source_changes(None)
    last = plugin.source_changes(first.token)

    assert [photo.id for photo in first.photos] == ["Photos/a.jpg"]
    assert first.more
    assert json.loads(first.token)["folders"] == ["Photos/2024"]
    assert [photo.id for photo in last.photos] == ["Photos/2024/b.png"]
    assert not last.more
    assert json.loads(last.token)["signature"] == json.loads(first.token)["signature"]


def test_changes(plugin: Plugin, requests_mock: requests_mock_module.Mocker) -> None:
    requests_mock.register_uri(
        "PROPFIND",
        f"{ROOT}Photos",
        [
            multistatus(response("Photos/", folder=True, tag="1")),
            multistatus(response("Photos/", folder=True, tag="1")),
            multistatus(response("Photos/", folder=True, tag="2")),
        ],
    )
    token = json.dumps({"signature": plugin.webdav().signature(["Photos"])})

    unchanged = plugin.source_changes(token)

    assert unchanged.token == token
    assert list(unchanged.photos) == []
    with pytest.raises(ListAgain):
        plugin.source_changes(token)


def test_photo_without_a_time(
    plugin: Plugin, requests_mock: requests_mock_module.Mocker
) -> None:
    body = multistatus(response("Photos/", folder=True), response("Photos/c.png", PNG))
    body["text"] = (
        body["text"]
        .replace("<d:getlastmodified>", "<d:x>")
        .replace("</d:getlastmodified>", "</d:x>")
    )
    requests_mock.register_uri("PROPFIND", f"{ROOT}Photos", **body)

    listed = plugin._listing(plugin.webdav(), {"folders": ["Photos"], "signature": "s"})

    assert listed.photos[0].created == local(UNKNOWN_TIME)


def local(moment: datetime) -> datetime:
    """``moment`` as ePiframe keeps the times of the photos."""
    return Photo("", "", moment).created


def photo(path: str, plugin: Plugin) -> Photo:
    return Photo(path, plugin.source, datetime(2024, 7, 14))


def test_fetch_the_original(
    plugin: Plugin, requests_mock: requests_mock_module.Mocker, tmp_path: Path
) -> None:
    requests_mock.get(f"{ROOT}Photos/a%201.JPG", content=b"original")

    path = plugin.fetch_photo(photo("Photos/a 1.JPG", plugin), tmp_path, "origphoto")

    assert path == tmp_path / "origphoto.jpg"
    assert path.read_bytes() == b"original"


def test_fetch_the_preview(
    plugin: Plugin, requests_mock: requests_mock_module.Mocker, tmp_path: Path
) -> None:
    requests_mock.register_uri(
        "PROPFIND",
        f"{ROOT}Photos/b.heic",
        **multistatus(response("Photos/b.heic", PHOTO_PROPS)),
    )
    requests_mock.get(
        f"{SERVER}/index.php/core/preview?fileId=96&x=4096&y=4096&a=1", content=b"jpeg"
    )

    path = plugin.fetch_photo(photo("Photos/b.heic", plugin), tmp_path, "origphoto")

    assert path == tmp_path / "origphoto.jpg"
    assert path.read_bytes() == b"jpeg"


def test_no_preview(
    plugin: Plugin,
    requests_mock: requests_mock_module.Mocker,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    requests_mock.register_uri("PROPFIND", f"{ROOT}Photos/c.avif", status_code=404)
    requests_mock.get(f"{ROOT}Photos/c.avif", content=b"avif")

    path = plugin.fetch_photo(photo("Photos/c.avif", plugin), tmp_path, "origphoto")

    assert path == tmp_path / "origphoto.avif"
    assert "No preview of Photos/c.avif" in caplog.text


def test_webdav_server_gets_the_original(
    make_plugin: MakePlugin, requests_mock: requests_mock_module.Mocker, tmp_path: Path
) -> None:
    plugin = make_plugin(url="https://nas/dav", server="webdav")
    assert isinstance(plugin, Plugin)
    requests_mock.get("https://nas/dav/b.heic", content=b"heic")

    path = plugin.fetch_photo(photo("b.heic", plugin), tmp_path, "origphoto")

    assert path == tmp_path / "origphoto.heic"
