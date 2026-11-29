"""
Spotify MP3 Downloader - Album Search Engine
Recherche d'albums complète (via Deezer et iTunes APIs publiques, gratuites et sans clé)
permettant d'explorer et de télécharger un album complet en MP3 320 kbps.
"""
import math
from concurrent.futures import ThreadPoolExecutor
from typing import List, Optional
import requests

from .spotify_client import SpotifyPlaylist, SpotifyTrack

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
}


# Nombre de fans Deezer correspondant à la note maximale (5 étoiles).
# L'échelle est logarithmique : 10 fans = 1★, 100 = 2★, 1 000 = 3★, 10 000 = 4★, 100 000+ = 5★.
FANS_FOR_FIVE_STARS = 100_000


def popularity_to_rating(fans: Optional[int]) -> Optional[float]:
    """Convertit un nombre de fans en note sur 5 étoiles, arrondie à la demi-étoile."""
    if fans is None:
        return None
    try:
        fans = int(fans)
    except (TypeError, ValueError):
        return None
    if fans <= 0:
        return 0.0
    score = 5 * math.log10(fans + 1) / math.log10(FANS_FOR_FIVE_STARS)
    return min(5.0, round(score * 2) / 2)


def _fetch_deezer_fans(deezer_id) -> Optional[int]:
    """Récupère le nombre de fans d'un album Deezer (la recherche ne le fournit pas)."""
    try:
        resp = requests.get(f"https://api.deezer.com/album/{deezer_id}", headers=HEADERS, timeout=5)
        if resp.status_code == 200:
            fans = resp.json().get("fans")
            return int(fans) if fans is not None else None
    except Exception as e:
        print(f"[AlbumSearch] Popularité indisponible pour l'album Deezer {deezer_id}: {e}")
    return None


def _apply_deezer_ratings(albums: List[SpotifyPlaylist]) -> None:
    """Complète en parallèle la popularité et la note des albums issus de Deezer."""
    deezer_albums = [a for a in albums if a.id.startswith("deezer_")]
    if not deezer_albums:
        return
    with ThreadPoolExecutor(max_workers=min(8, len(deezer_albums))) as pool:
        fans_list = list(pool.map(lambda a: _fetch_deezer_fans(a.id[len("deezer_"):]), deezer_albums))
    for album, fans in zip(deezer_albums, fans_list):
        album.popularity = fans
        album.rating = popularity_to_rating(fans)


def search_albums(query: str, limit: int = 15) -> List[SpotifyPlaylist]:
    """
    Recherche des albums correspondant à la requête texte (artiste ou nom d'album).
    Utilise les API publiques de Deezer et iTunes pour un résultat exhaustif et rapide sans clé API.
    """
    q = query.strip()
    if not q:
        return []

    albums: List[SpotifyPlaylist] = []
    seen_keys = set()

    # 1. Recherche principale via Deezer API (très bon classement par pertinence et pochettes 1000x1000)
    try:
        resp = requests.get(
            "https://api.deezer.com/search/album",
            params={"q": q, "limit": limit},
            headers=HEADERS,
            timeout=8
        )
        if resp.status_code == 200:
            data = resp.json().get("data", [])
            for item in data:
                title = item.get("title") or "Album inconnu"
                artist = item.get("artist", {}).get("name") or "Artiste inconnu"
                dedup_key = f"{title.lower()}___{artist.lower()}"
                
                if dedup_key not in seen_keys:
                    seen_keys.add(dedup_key)
                    cover = item.get("cover_xl") or item.get("cover_big") or item.get("cover_medium")
                    nb_tracks = item.get("nb_tracks", 0)
                    album_id = f"deezer_{item.get('id')}"
                    
                    albums.append(SpotifyPlaylist(
                        id=album_id,
                        name=title,
                        description=f"Album de {artist}",
                        owner=artist,
                        total_tracks=nb_tracks,
                        cover_url=cover,
                        is_public=True,
                        tracks=[]
                    ))
    except Exception as e:
        print(f"[AlbumSearch] Erreur recherche Deezer: {e}")

    # Notation sur 5 étoiles selon la popularité (nombre de fans Deezer)
    _apply_deezer_ratings(albums)

    # 2. Complément via iTunes Search API si peu de résultats
    if len(albums) < 5:
        try:
            resp = requests.get(
                "https://itunes.apple.com/search",
                params={"term": q, "entity": "album", "limit": limit},
                headers=HEADERS,
                timeout=8
            )
            if resp.status_code == 200:
                data = resp.json().get("results", [])
                for item in data:
                    title = item.get("collectionName") or "Album inconnu"
                    artist = item.get("artistName") or "Artiste inconnu"
                    dedup_key = f"{title.lower()}___{artist.lower()}"
                    
                    if dedup_key not in seen_keys:
                        seen_keys.add(dedup_key)
                        art = item.get("artworkUrl100", "")
                        if art:
                            art = art.replace("100x100bb.jpg", "600x600bb.jpg")
                        nb_tracks = item.get("trackCount", 0)
                        album_id = f"itunes_{item.get('collectionId')}"
                        year = item.get("releaseDate", "")[:4]
                        
                        albums.append(SpotifyPlaylist(
                            id=album_id,
                            name=title,
                            description=f"Album de {artist} ({year})" if year else f"Album de {artist}",
                            owner=artist,
                            total_tracks=nb_tracks,
                            cover_url=art,
                            is_public=True,
                            tracks=[]
                        ))
        except Exception as e:
            print(f"[AlbumSearch] Erreur recherche iTunes: {e}")

    return albums


def fetch_album_tracks(album_id: str, album_name: str, artist_name: str, cover_url: Optional[str] = None) -> SpotifyPlaylist:
    """
    Récupère la liste complète des morceaux d'un album recherché et les convertit
    en objets SpotifyTrack directement compatibles avec le moteur de téléchargement.
    """
    tracks: List[SpotifyTrack] = []
    final_cover = cover_url
    owner = artist_name
    title_album = album_name

    # Source Deezer
    if album_id.startswith("deezer_"):
        clean_id = album_id.replace("deezer_", "")
        resp = requests.get(f"https://api.deezer.com/album/{clean_id}", headers=HEADERS, timeout=10)
        if resp.status_code == 200:
            data = resp.json()
            rel_date = data.get("release_date", "")
            year = rel_date[:4] if rel_date else ""
            final_cover = data.get("cover_xl") or data.get("cover_big") or final_cover
            owner = data.get("artist", {}).get("name") or owner
            title_album = data.get("title") or title_album
            
            raw_tracks = data.get("tracks", {}).get("data", [])
            total = len(raw_tracks)
            
            # Genre musical
            genres_data = data.get("genres", {}).get("data", [])
            genre = genres_data[0].get("name") if genres_data else ""
            max_discs = max([t.get("disk_number", 1) or 1 for t in raw_tracks]) if raw_tracks else 1
            
            for idx, t in enumerate(raw_tracks, start=1):
                dur_sec = t.get("duration", 0)
                dur_ms = dur_sec * 1000
                m = dur_sec // 60
                s = dur_sec % 60
                dur_str = f"{m}:{s:02d}"
                pos = t.get("track_position") or idx
                t_artist = t.get("artist", {}).get("name") or owner
                t_title = t.get("title") or f"Piste {pos}"
                t_disc = t.get("disk_number", 1) or 1
                t_isrc = t.get("isrc")
                
                tracks.append(SpotifyTrack(
                    id=f"dz_{t.get('id')}",
                    title=t_title,
                    artist=t_artist,
                    artists=[t_artist],
                    album=title_album,
                    album_artist=owner,
                    year=year,
                    release_date=rel_date,
                    track_number=pos,
                    track_number_padded=f"{pos:02d}",
                    disc_number=t_disc,
                    disc_total=max_discs,
                    total_tracks=total,
                    duration_ms=dur_ms,
                    duration_str=dur_str,
                    genre=genre,
                    isrc=t_isrc,
                    cover_url=final_cover,
                    spotify_url="",
                    playlist_name=title_album,
                    preview_url=t.get("preview") or None,
                ))

    # Source iTunes
    elif album_id.startswith("itunes_"):
        clean_id = album_id.replace("itunes_", "")
        resp = requests.get("https://itunes.apple.com/lookup", params={"id": clean_id, "entity": "song"}, headers=HEADERS, timeout=10)
        if resp.status_code == 200:
            items = resp.json().get("results", [])
            if items:
                alb_meta = items[0]
                rel_date = alb_meta.get("releaseDate", "")
                year = rel_date[:4] if rel_date else ""
                art = alb_meta.get("artworkUrl100", "")
                if art:
                    final_cover = art.replace("100x100bb.jpg", "600x600bb.jpg")
                owner = alb_meta.get("artistName") or owner
                title_album = alb_meta.get("collectionName") or title_album
                genre = alb_meta.get("primaryGenreName") or ""
                disc_total = alb_meta.get("discCount", 1) or 1
                
                song_items = [it for it in items[1:] if it.get("wrapperType") == "track"]
                total = len(song_items)
                
                for it in song_items:
                    dur_ms = it.get("trackTimeMillis", 0)
                    dur_sec = dur_ms // 1000
                    m = dur_sec // 60
                    s = dur_sec % 60
                    dur_str = f"{m}:{s:02d}"
                    pos = it.get("trackNumber", 1)
                    disc_num = it.get("discNumber", 1) or 1
                    t_artist = it.get("artistName") or owner
                    t_title = it.get("trackName") or f"Piste {pos}"
                    t_isrc = it.get("isrc")
                    
                    tracks.append(SpotifyTrack(
                        id=f"it_{it.get('trackId')}",
                        title=t_title,
                        artist=t_artist,
                        artists=[t_artist],
                        album=title_album,
                        album_artist=owner,
                        year=year,
                        release_date=rel_date,
                        track_number=pos,
                        track_number_padded=f"{pos:02d}",
                        disc_number=disc_num,
                        disc_total=disc_total,
                        total_tracks=total,
                        duration_ms=dur_ms,
                        duration_str=dur_str,
                        genre=genre,
                        isrc=t_isrc,
                        cover_url=final_cover,
                        spotify_url="",
                        playlist_name=title_album,
                        preview_url=it.get("previewUrl") or None,
                    ))

    return SpotifyPlaylist(
        id=album_id,
        name=title_album,
        description=f"Album de {owner} ({len(tracks)} titres)",
        owner=owner,
        total_tracks=len(tracks),
        cover_url=final_cover,
        is_public=True,
        tracks=tracks
    )


def find_preview_url(artist: str = "", title: str = "", isrc: str = "") -> Optional[str]:
    """
    Retrouve un extrait audio de 30 s via Deezer (par ISRC, sinon par artiste + titre).
    Les liens d'extraits Deezer expirent : on les redemande au moment de la lecture.
    """
    if isrc:
        try:
            resp = requests.get(f"https://api.deezer.com/track/isrc:{isrc}", headers=HEADERS, timeout=6)
            if resp.status_code == 200 and resp.json().get("preview"):
                return resp.json()["preview"]
        except Exception as e:
            print(f"[AlbumSearch] Extrait introuvable par ISRC {isrc}: {e}")

    if not (artist or title):
        return None
    try:
        query = f'artist:"{artist}" track:"{title}"' if artist and title else f"{artist} {title}".strip()
        resp = requests.get("https://api.deezer.com/search/track", params={"q": query, "limit": 5},
                            headers=HEADERS, timeout=6)
        if resp.status_code == 200:
            for item in resp.json().get("data", []):
                if item.get("preview"):
                    return item["preview"]
    except Exception as e:
        print(f"[AlbumSearch] Extrait introuvable pour {artist} - {title}: {e}")
    return None
