"""
Tests unitaires pour le moteur de recherche d'albums (réseau simulé : aucun appel Deezer/iTunes réel).
"""
import pytest

from spotify_mp3_downloader import album_search
from spotify_mp3_downloader.album_search import (
    search_albums, fetch_album_tracks, popularity_to_rating, find_preview_url,
)


class FakeResponse:
    def __init__(self, payload, status_code=200):
        self._payload = payload
        self.status_code = status_code

    def json(self):
        return self._payload


DEEZER_SEARCH = {
    "data": [
        {
            "id": 302127,
            "title": "Discovery",
            "artist": {"name": "Daft Punk"},
            "cover_xl": "https://e-cdns-images.dzcdn.net/images/cover/discovery/1000x1000.jpg",
            "nb_tracks": 2,
        }
    ]
}

DEEZER_ALBUM = {
    "title": "Discovery",
    "fans": 250000,
    "release_date": "2001-03-07",
    "cover_xl": "https://e-cdns-images.dzcdn.net/images/cover/discovery/1000x1000.jpg",
    "artist": {"name": "Daft Punk"},
    "genres": {"data": [{"name": "Electro"}]},
    "tracks": {
        "data": [
            {"id": 1, "title": "One More Time", "duration": 320, "track_position": 1,
             "disk_number": 1, "artist": {"name": "Daft Punk"}, "isrc": "GBDUW0000053",
             "preview": "https://cdnt-preview.dzcdn.net/one-more-time.mp3"},
            {"id": 2, "title": "Aerodynamic", "duration": 212, "track_position": 2,
             "disk_number": 1, "artist": {"name": "Daft Punk"}, "isrc": "GBDUW0000054"},
        ]
    },
}


@pytest.fixture
def fake_network(monkeypatch):
    def fake_get(url, params=None, headers=None, timeout=None):
        if url == "https://api.deezer.com/search/album":
            return FakeResponse(DEEZER_SEARCH)
        if url.startswith("https://api.deezer.com/album/"):
            return FakeResponse(DEEZER_ALBUM)
        if url.startswith("https://itunes.apple.com/"):
            return FakeResponse({"results": []})
        raise AssertionError(f"URL inattendue : {url}")

    monkeypatch.setattr(album_search.requests, "get", fake_get)


def test_search_albums_returns_results(fake_network):
    results = search_albums("Discovery Daft Punk", limit=5)
    assert len(results) > 0
    first = results[0]
    assert first.id == "deezer_302127"
    assert "discovery" in first.name.lower()
    assert "daft punk" in first.owner.lower()
    assert first.total_tracks > 0
    assert first.cover_url is not None


def test_search_albums_empty_query_does_not_hit_network(monkeypatch):
    monkeypatch.setattr(album_search.requests, "get", lambda *a, **k: pytest.fail("appel réseau inattendu"))
    assert search_albums("   ") == []


def test_search_albums_survives_network_errors(monkeypatch):
    def boom(*args, **kwargs):
        raise ConnectionError("réseau indisponible")

    monkeypatch.setattr(album_search.requests, "get", boom)
    assert search_albums("Discovery") == []


def test_fetch_album_tracks(fake_network):
    full_album = fetch_album_tracks("deezer_302127", "Discovery", "Daft Punk", None)
    assert len(full_album.tracks) == 2
    assert full_album.total_tracks == len(full_album.tracks)

    t1 = full_album.tracks[0]
    assert t1.title == "One More Time"
    assert t1.artist == "Daft Punk"
    assert t1.album == full_album.name
    assert t1.duration_ms == 320000
    assert t1.duration_str == "5:20"
    assert t1.track_number == 1
    assert t1.track_number_padded == "01"
    assert t1.genre == "Electro"
    assert t1.isrc == "GBDUW0000053"
    assert t1.preview_url == "https://cdnt-preview.dzcdn.net/one-more-time.mp3"
    assert full_album.tracks[1].preview_url is None


def test_search_albums_adds_star_rating_from_deezer_fans(fake_network):
    first = search_albums("Discovery Daft Punk", limit=5)[0]
    assert first.popularity == 250000
    assert first.rating == 5.0


@pytest.mark.parametrize("fans, expected", [
    (None, None),
    ("abc", None),
    (0, 0.0),
    (9, 1.0),
    (99, 2.0),
    (999, 3.0),
    (3000, 3.5),
    (9999, 4.0),
    (100000, 5.0),
    (50_000_000, 5.0),
])
def test_popularity_to_rating(fans, expected):
    assert popularity_to_rating(fans) == expected


def test_rating_missing_when_album_lookup_fails(monkeypatch):
    def fake_get(url, params=None, headers=None, timeout=None):
        if url == "https://api.deezer.com/search/album":
            return FakeResponse(DEEZER_SEARCH)
        if url.startswith("https://api.deezer.com/album/"):
            raise ConnectionError("timeout")
        return FakeResponse({"results": []})

    monkeypatch.setattr(album_search.requests, "get", fake_get)
    first = search_albums("Discovery", limit=5)[0]
    assert first.popularity is None
    assert first.rating is None


def test_find_preview_url_by_isrc_then_by_search(monkeypatch):
    calls = []

    def fake_get(url, params=None, headers=None, timeout=None):
        calls.append(url)
        if url == "https://api.deezer.com/track/isrc:GOOD":
            return FakeResponse({"preview": "https://cdn/isrc.mp3"})
        if url.startswith("https://api.deezer.com/track/isrc:"):
            return FakeResponse({"error": {"code": 800}})
        if url == "https://api.deezer.com/search/track":
            assert params["q"] == 'artist:"Daft Punk" track:"Aerodynamic"'
            return FakeResponse({"data": [{"preview": ""}, {"preview": "https://cdn/search.mp3"}]})
        raise AssertionError(url)

    monkeypatch.setattr(album_search.requests, "get", fake_get)
    assert find_preview_url("Daft Punk", "One More Time", "GOOD") == "https://cdn/isrc.mp3"
    assert find_preview_url("Daft Punk", "Aerodynamic", "BAD") == "https://cdn/search.mp3"
    assert find_preview_url("", "", "") is None
