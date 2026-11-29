"""
Spotify MP3 Downloader - Détection des doublons dans la bibliothèque du serveur.

Compare l'artiste (et l'album) d'un résultat de recherche avec les dossiers déjà présents
dans le dossier de téléchargement : 1er niveau = artiste, 2e niveau = album.
La comparaison ignore la casse, les accents, la ponctuation, l'article « The » et les
mentions entre parenthèses (« Remastered », « Deluxe Edition »...).
"""
import os
import re
import unicodedata
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from .file_manager import sanitize_component

_PARENTHESES = re.compile(r"[\(\[][^\)\]]*[\)\]]")
_NON_ALNUM = re.compile(r"[^0-9a-z]+")


def normalize_name(text: str) -> str:
    """Forme canonique d'un nom d'artiste ou d'album pour la comparaison."""
    if not text:
        return ""
    # Même assainissement que lors de la création des dossiers (caractères interdits remplacés)
    value = sanitize_component(text)
    value = unicodedata.normalize("NFKD", value)
    value = "".join(c for c in value if not unicodedata.combining(c)).lower()
    value = value.replace("&", " and ")
    stripped = _PARENTHESES.sub(" ", value)
    if _NON_ALNUM.sub("", stripped):
        value = stripped
    value = _NON_ALNUM.sub(" ", value).strip()
    if value.startswith("the "):
        value = value[4:]
    return value.replace(" ", "")


def _count_mp3(folder: Path) -> int:
    count = 0
    for _root, _dirs, files in os.walk(folder):
        count += sum(1 for f in files if f.lower().endswith(".mp3"))
    return count


def _list_dirs(folder: Path) -> List[os.DirEntry]:
    try:
        return [e for e in os.scandir(folder) if e.is_dir() and not e.name.startswith(".")]
    except OSError:
        return []


def empty_result() -> Dict[str, Optional[object]]:
    return {"artist_folder": None, "artist_album_count": 0, "album_folder": None, "album_track_count": 0}


class LibraryIndex:
    """Index des dossiers artistes (1er niveau) du dossier de téléchargement."""

    def __init__(self, download_dir: Path):
        self.download_dir = download_dir
        self.artists: Dict[str, List[os.DirEntry]] = {}
        for entry in _list_dirs(download_dir):
            key = normalize_name(entry.name)
            if key:
                self.artists.setdefault(key, []).append(entry)
        self._albums_cache: Dict[str, List[Tuple[str, os.DirEntry]]] = {}

    def _albums_of(self, artist_key: str) -> List[Tuple[str, os.DirEntry]]:
        if artist_key not in self._albums_cache:
            albums = []
            for artist_dir in self.artists.get(artist_key, []):
                for entry in _list_dirs(Path(artist_dir.path)):
                    albums.append((normalize_name(entry.name), entry))
            self._albums_cache[artist_key] = albums
        return self._albums_cache[artist_key]

    def check(self, artist: str, album: str = "") -> Dict[str, Optional[object]]:
        """
        Retourne la présence de l'artiste et de l'album dans la bibliothèque :
        {"artist_folder", "artist_album_count", "album_folder", "album_track_count"}.
        """
        result = empty_result()
        artist_key = normalize_name(artist)
        if not artist_key or artist_key not in self.artists:
            return result

        result["artist_folder"] = self.artists[artist_key][0].name
        albums = self._albums_of(artist_key)
        result["artist_album_count"] = len(albums)

        album_key = normalize_name(album)
        if album_key:
            for key, entry in albums:
                if key and (key == album_key or (min(len(key), len(album_key)) >= 4
                                                 and (key in album_key or album_key in key))):
                    rel = Path(entry.path).relative_to(self.download_dir).as_posix()
                    result["album_folder"] = rel
                    result["album_track_count"] = _count_mp3(Path(entry.path))
                    break
        return result


def check_library(download_dir: Path, items: List[Tuple[str, str]]) -> List[Dict[str, Optional[object]]]:
    """Vérifie une liste de couples (artiste, album) en un seul parcours du dossier."""
    if not download_dir.is_dir():
        return [empty_result() for _ in items]
    index = LibraryIndex(download_dir)
    return [index.check(artist, album) for artist, album in items]
