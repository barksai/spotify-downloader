"""
Tests unitaires de la détection des doublons (dossiers artiste / album de la bibliothèque).
"""
import pytest

from spotify_mp3_downloader.library_index import check_library, normalize_name


@pytest.mark.parametrize("a, b", [
    ("Daft Punk", "daft punk"),
    ("Beyoncé", "Beyonce"),
    ("The Beatles", "Beatles"),
    ("AC/DC", "AC-DC"),
    ("Simon & Garfunkel", "Simon and Garfunkel"),
    ("Discovery (Remastered)", "Discovery"),
    ("Abbey Road [Deluxe Edition]", "Abbey Road"),
])
def test_normalize_name_matches_equivalent_names(a, b):
    assert normalize_name(a) == normalize_name(b)


def test_normalize_name_keeps_names_made_only_of_parentheses():
    assert normalize_name("(What's the Story)") != ""


def test_check_library(tmp_path):
    (tmp_path / "The Beatles" / "Abbey Road (2019 Mix)").mkdir(parents=True)
    (tmp_path / "The Beatles" / "Abbey Road (2019 Mix)" / "01 - Come Together.mp3").write_bytes(b"ID3")
    (tmp_path / "The Beatles" / "Help!").mkdir()
    (tmp_path / "Beyoncé").mkdir()

    abbey, revolver, beyonce, unknown = check_library(tmp_path, [
        ("Beatles", "Abbey Road"),
        ("The Beatles", "Revolver"),
        ("Beyonce", "Lemonade"),
        ("Nirvana", "Nevermind"),
    ])
    assert abbey["album_folder"] == "The Beatles/Abbey Road (2019 Mix)"
    assert abbey["album_track_count"] == 1
    assert revolver["artist_folder"] == "The Beatles"
    assert revolver["album_folder"] is None
    assert revolver["artist_album_count"] == 2
    assert beyonce["artist_folder"] == "Beyoncé"
    assert beyonce["artist_album_count"] == 0
    assert unknown["artist_folder"] is None


def test_check_library_missing_dir(tmp_path):
    assert check_library(tmp_path / "absent", [("A", "B")])[0]["artist_folder"] is None
