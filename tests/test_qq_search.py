"""Verify QQ search handles slimmed upstream responses and error codes."""

import pytest
from qqmusic_api import Client
from qqmusic_api.core.exceptions import CredentialExpiredError, RatelimitedError

from music_tui.models import Artist
from music_tui.sources.qqmusic import QQMusic


async def test_qq_search_accepts_slimmed_upstream_payload(monkeypatch, tmp_path):
    """Parse raw search payloads when upstream omits empty SongSearch and selector fields."""
    calls = []
    raw_payload = {
        "meta": {
            "ret": 0,
            "curpage": 2,
            "nextpage": 3,
            "perpage": 30,
            "sum": 998,
            "searchid": "s1",
        },
        "body": {
            "item_song": [
                {
                    "mid": "song-1",
                    "title": "发如雪",
                    "name": "发如雪 (ignored)",
                    "singer": [
                        {"mid": "singer-1", "name": "周杰伦"},
                        {"mid": "", "name": "合唱嘉宾"},
                    ],
                    "album": {"mid": "album-1", "pmid": "album-1_5"},
                    "file": {"media_mid": "media-1"},
                    "interval": 299,
                    "type": 1,
                    "vs": ["a", "", None, "master-mid"],
                },
                {
                    "mid": "song-2",
                    "name": "七里香",
                    "singer": [{"mid": "singer-2", "name": "周杰伦"}],
                    "file": None,
                },
            ],
            "multi_extern_info": {
                "selectors": [
                    [{"id": 4558, "name": "默认"}],
                    [{"name": "翻唱", "type": 16}],
                ]
            },
        },
    }

    async def execute(client, request):
        """Return a raw CGI payload through the real response parser without networking."""
        calls.append(request)
        return request._parse_response({"code": 0, "data": raw_payload})

    monkeypatch.setattr(Client, "execute", execute)
    music = QQMusic(tmp_path)
    try:
        page = await music.search("周杰伦", page=2)
    finally:
        await music.close()

    assert len(calls) == 1
    request = calls[0]
    assert request.disable_parse is True
    assert request.module == "music.search.SearchCgiService"
    assert request.method == "DoSearchForQQMusicMobile"
    assert request.param["query"] == "周杰伦"
    assert request.param["num_per_page"] == 30
    assert request.param["page_num"] == 2
    assert request.param["highlight"] is False

    assert page.has_more is True
    assert page.total == 998
    assert page.page_size == 30
    assert len(page.tracks) == 2

    first, second = page.tracks
    assert first.mid == "song-1"
    assert first.title == "发如雪"
    assert first.artist == "周杰伦 / 合唱嘉宾"
    assert first.artists == (Artist("singer-1", "周杰伦"),)
    assert first.seconds == 299
    assert first.media_mid == "media-1"
    assert first.song_type == 1
    assert first.variants == ("a", "", "", "master-mid")
    assert first.cover_url.startswith("https://y.gtimg.cn/music/photo_new/T002R300x300M000album-1")

    assert second.mid == "song-2"
    assert second.title == "七里香"
    assert second.artist == "周杰伦"
    assert second.artists == (Artist("singer-2", "周杰伦"),)
    assert second.seconds == 0
    assert second.media_mid == ""
    assert second.song_type == 0
    assert second.variants == ()
    assert second.cover_url.startswith(
        "https://y.gtimg.cn/music/photo_new/T001R300x300M000singer-2"
    )


@pytest.mark.parametrize("body", [{}, {"item_song": None}])
async def test_qq_search_handles_empty_results_and_missing_item_song(monkeypatch, tmp_path, body):
    """Return an empty page when QQ omits item_song or sets it to null."""

    async def execute(client, request):
        """Return an empty search body through the real CGI response parser."""
        return request._parse_response(
            {
                "code": 0,
                "data": {
                    "meta": {"ret": 0, "curpage": 1, "nextpage": -1, "perpage": 30, "sum": 0},
                    "body": body,
                },
            }
        )

    monkeypatch.setattr(Client, "execute", execute)
    music = QQMusic(tmp_path)
    try:
        page = await music.search("不存在的歌曲", page=1)
    finally:
        await music.close()

    assert page.tracks == []
    assert page.has_more is False
    assert page.total == 0
    assert page.page_size == 30


async def test_qq_search_treats_missing_or_null_nextpage_as_no_more(monkeypatch, tmp_path):
    """Do not treat null or missing nextpage as having another page."""

    async def execute(client, request):
        """Return one track with null nextpage and omitted sum."""
        return request._parse_response(
            {
                "code": 0,
                "data": {
                    "meta": {"nextpage": None},
                    "body": {"item_song": [{"mid": "song-1", "name": "晴天"}]},
                },
            }
        )

    monkeypatch.setattr(Client, "execute", execute)
    music = QQMusic(tmp_path)
    try:
        page = await music.search("晴天", page=1)
    finally:
        await music.close()

    assert len(page.tracks) == 1
    assert page.has_more is False
    assert page.total == len(page.tracks)


@pytest.mark.parametrize(
    "code,expected_error",
    [(1000, CredentialExpiredError), (2001, RatelimitedError)],
)
async def test_qq_search_preserves_cgi_error_codes(monkeypatch, tmp_path, code, expected_error):
    """Keep SDK auth and rate-limit error checks active when model parsing is bypassed."""

    async def execute(client, request):
        """Run the real CGI error code check without making a network request."""
        return request._parse_response({"code": code, "data": {}})

    monkeypatch.setattr(Client, "execute", execute)
    music = QQMusic(tmp_path)
    try:
        with pytest.raises(expected_error):
            await music.search("周杰伦", page=1)
    finally:
        await music.close()


async def test_qq_search_rejects_non_mapping_payload(monkeypatch, tmp_path):
    """Raise a user-facing ValueError when the upstream search payload is not a mapping."""

    async def execute(client, request):
        """Return a non-mapping response directly from the CGI boundary."""
        return []

    monkeypatch.setattr(Client, "execute", execute)
    music = QQMusic(tmp_path)
    try:
        with pytest.raises(ValueError, match="无效响应"):
            await music.search("周杰伦", page=1)
    finally:
        await music.close()
