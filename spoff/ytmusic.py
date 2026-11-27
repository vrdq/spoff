import re
import math
import logging
import urllib.parse
import urllib.request
import json
from pathlib import Path
from typing import List, Dict, Optional, Any, Tuple, cast

try:
    from ytmusicapi import YTMusic
except ImportError:
    YTMusic = None

try:
    from .storage import DATA_DIR
except ImportError:
    try:
        from storage import DATA_DIR
    except ImportError:
        DATA_DIR = Path.home() / ".local" / "share" / "spoff"

logger = logging.getLogger("ytmusic")

_ytmusic_client: Optional[Any] = None

def get_ytmusic_client() -> Optional[Any]:
    """Returns a cached YTMusic instance, authenticated if ytmusic_auth.json exists."""
    global _ytmusic_client
    if _ytmusic_client is not None:
        return _ytmusic_client

    if YTMusic is None:
        logger.warning("ytmusicapi is not installed.")
        return None

    auth_file = DATA_DIR / "ytmusic_auth.json"
    try:
        if auth_file.exists():
            _ytmusic_client = YTMusic(auth=str(auth_file))
            logger.info(f"Initialized authenticated YTMusic client from {auth_file}")
        else:
            _ytmusic_client = YTMusic()
            logger.info("Initialized unauthenticated YTMusic client")
    except Exception as e:
        logger.warning(f"Failed to initialize YTMusic with auth ({e}), falling back to unauthenticated.")
        try:
            _ytmusic_client = YTMusic()
        except Exception as e2:
            logger.error(f"Failed to initialize YTMusic client: {e2}")
            _ytmusic_client = None

    return _ytmusic_client


def parse_ytmusic_url(url_or_id: str) -> Optional[Tuple[str, str]]:
    """
    Extracts type ('playlist', 'album', 'track') and ID from a YouTube / YouTube Music URL.
    Returns (item_type, item_id) or None.
    """
    u = url_or_id.strip()
    if not u:
        return None

    # Plain playlist ID
    if u.startswith("PL") and len(u) >= 16 and re.match(r'^[a-zA-Z0-9_-]+$', u):
        return ("playlist", u)

    # Plain album browse ID
    if u.startswith("MPREb_") and re.match(r'^[a-zA-Z0-9_-]+$', u):
        return ("album", u)

    # Plain video ID
    if len(u) == 11 and re.match(r'^[a-zA-Z0-9_-]{11}$', u):
        return ("track", u)

    if not (u.startswith("http://") or u.startswith("https://")):
        if any(d in u.lower() for d in ("youtube.com", "youtu.be")):
            u = f"https://{u}"

    try:
        parsed = urllib.parse.urlparse(u)
    except Exception:
        return None

    netloc = parsed.netloc.lower()
    if not any(d in netloc for d in ("youtube.com", "youtu.be")):
        return None

    qs = urllib.parse.parse_qs(parsed.query)
    list_id = qs.get("list", [None])[0]
    v_id = qs.get("v", [None])[0]

    if list_id and not (v_id and list_id.startswith(("RD", "UL", "WL", "LL"))):
        if list_id.startswith("OLAK5uy_"):
            return ("album", list_id)
        if not list_id.startswith(("RD", "UL", "WL", "LL")):
            return ("playlist", list_id)

    m_browse = re.search(r'browse/(MPREb_[a-zA-Z0-9_-]+)', parsed.path)
    if m_browse:
        return ("album", m_browse.group(1))

    if v_id:
        return ("track", v_id)

    if "youtu.be" in netloc:
        path = parsed.path.strip("/")
        if path and len(path) == 11:
            return ("track", path)

    m_watch = re.search(r'(?:embed|v|shorts|live)/([a-zA-Z0-9_-]{11})', parsed.path)
    if m_watch:
        return ("track", m_watch.group(1))

    return None


def parse_duration_str(dur_str: str) -> int:
    """Converts 'MM:SS' or 'HH:MM:SS' to milliseconds."""
    if not dur_str:
        return 0
    try:
        parts = [int(p) for p in str(dur_str).strip().split(":")]
        if len(parts) == 1:
            return parts[0] * 1000
        elif len(parts) == 2:
            return (parts[0] * 60 + parts[1]) * 1000
        elif len(parts) == 3:
            return (parts[0] * 3600 + parts[1] * 60 + parts[2]) * 1000
    except Exception:
        pass
    return 0


def _safe_duration_ms(val: Any) -> int:
    """Safely parses duration value from diverse backend formats (int, float, string, or MM:SS)."""
    if val is None or val == "":
        return 0
    if isinstance(val, (int, float)):
        try:
            return max(0, int(val * 1000))
        except (ValueError, OverflowError):
            return 0
    try:
        f = float(str(val).strip())
        if not math.isfinite(f):
            return 0
        return max(0, int(f * 1000))
    except OverflowError:
        return 0
    except (ValueError, TypeError):
        return parse_duration_str(str(val))


def _extract_best_thumbnail(item: Dict[str, Any], default_vid: Optional[str] = None) -> Optional[str]:
    thumbs = item.get("thumbnails")
    if isinstance(thumbs, dict):
        thumbs = thumbs.get("thumbnails")
    if thumbs and isinstance(thumbs, list):
        sorted_thumbs = sorted(thumbs, key=lambda x: int(x.get("width") or x.get("height") or 0))
        raw_url = sorted_thumbs[-1].get("url")
        if raw_url:
            if "=w" in raw_url:
                raw_url = re.sub(r'=w\d+-h\d+.*$', '=w800-h800-l90-rj', raw_url)
            elif "=s" in raw_url:
                raw_url = re.sub(r'=s\d+.*$', '=s800', raw_url)
            return raw_url
    if default_vid and len(default_vid) == 11:
        return f"https://img.youtube.com/vi/{default_vid}/hqdefault.jpg"
    return None


def fetch_ytmusic_playlist(playlist_id_or_url: str) -> Optional[Dict[str, Any]]:
    """
    Fetches full playlist metadata and tracks from YouTube Music / YouTube.
    """
    parsed = parse_ytmusic_url(playlist_id_or_url)
    if parsed and parsed[0] == "playlist":
        p_id = parsed[1]
    else:
        p_id = playlist_id_or_url.strip()

    ytm = get_ytmusic_client()
    if ytm:
        try:
            data = ytm.get_playlist(p_id, limit=None)
            if data:
                tracks: List[Dict[str, Any]] = []
                for item in data.get("tracks", []):
                    if not item or not item.get("videoId"):
                        continue
                    v_id = item["videoId"]
                    artists = ", ".join(a.get("name", "") for a in item.get("artists", []) if a.get("name"))
                    if not artists:
                        author_info = item.get("author") or {}
                        if isinstance(author_info, dict):
                            artists = author_info.get("name", "")
                        elif isinstance(author_info, str):
                            artists = author_info
                    if not artists:
                        artists = "Unknown Artist"

                    dur_ms = parse_duration_str(item.get("duration", ""))
                    if not dur_ms and item.get("duration_seconds"):
                        dur_ms = _safe_duration_ms(item["duration_seconds"])

                    thumb_url = _extract_best_thumbnail(item, default_vid=v_id)

                    tracks.append({
                        "id": v_id,
                        "title": item.get("title") or "Unknown Title",
                        "artist": artists,
                        "duration_ms": dur_ms,
                        "url": f"https://www.youtube.com/watch?v={v_id}",
                        "source": "ytmusic",
                        "art_url": thumb_url,
                        "thumbnail": thumb_url,
                    })

                name = data.get("title") or "YouTube Music Playlist"
                author_data = data.get("author")
                author_name = author_data.get("name") if isinstance(author_data, dict) else (author_data or "")

                return {
                    "id": p_id,
                    "name": name,
                    "author": author_name,
                    "description": data.get("description") or "",
                    "tracks": tracks
                }
        except Exception as e:
            logger.warning(f"ytmusicapi failed to fetch playlist {p_id}: {e}. Trying yt-dlp fallback.")

    # Fallback to yt-dlp flat extraction
    try:
        import yt_dlp
        ydl_opts = {
            "extract_flat": True,
            "quiet": True,
            "no_warnings": True,
            "socket_timeout": 10,
            "retries": 2,
            "fragment_retries": 2,
            "extractor_retries": 1,
        }
        with yt_dlp.YoutubeDL(cast(Any, ydl_opts)) as ydl:
            full_url = f"https://www.youtube.com/playlist?list={p_id}"
            res = ydl.extract_info(full_url, download=False)
            if res:
                tracks = []
                entries: Any = res.get("entries")
                entry_list = list(entries) if entries else []
                for e in entry_list:
                    if not e or not isinstance(e, dict) or not e.get("id"):
                        continue
                    v_id = e["id"]
                    uploader = e.get("uploader") or e.get("channel") or "Unknown Artist"
                    uploader = re.sub(r'(?i)\s*-\s*topic$', '', uploader).strip()
                    raw_title = e.get("title") or "Unknown Track"
                    cleaned_title = re.sub(r'(?i)\s*[\(\[](official\s*(video|audio|lyric|music\s*video)|lyrics|audio|hd|4k)[\)\]]', '', raw_title).strip()
                    thumb_url = e.get("thumbnail") or (f"https://img.youtube.com/vi/{v_id}/hqdefault.jpg" if v_id else None)
                    tracks.append({
                        "id": v_id,
                        "title": cleaned_title if cleaned_title else raw_title,
                        "artist": uploader,
                        "duration_ms": _safe_duration_ms(e.get("duration")),
                        "url": f"https://www.youtube.com/watch?v={v_id}",
                        "source": "ytmusic",
                        "art_url": thumb_url,
                        "thumbnail": thumb_url,
                    })
                return {
                    "id": p_id,
                    "name": res.get("title") or "YouTube Playlist",
                    "description": res.get("description") or "",
                    "tracks": tracks
                }
    except Exception as e2:
        logger.error(f"yt-dlp playlist fallback failed for {p_id}: {e2}")

    return None


def fetch_ytmusic_album(album_id_or_url: str) -> Optional[Dict[str, Any]]:
    """
    Fetches full album metadata and tracks from YouTube Music.
    Supports both browseId ('MPREb_...') and album playlistId ('OLAK5uy_...').
    """
    parsed = parse_ytmusic_url(album_id_or_url)
    if parsed and parsed[0] == "album":
        a_id = parsed[1]
    else:
        a_id = album_id_or_url.strip()

    ytm = get_ytmusic_client()
    if not ytm:
        return None

    browse_id = a_id
    if a_id.startswith("OLAK5uy_"):
        try:
            resolved = ytm.get_album_browse_id(a_id)
            if resolved:
                browse_id = resolved
        except Exception as e:
            logger.debug(f"Failed to resolve OLAK5uy browseId: {e}")

    if not browse_id.startswith("MPRE"):
        return fetch_ytmusic_playlist(a_id)

    try:
        data = ytm.get_album(browse_id)
        if data:
            tracks: List[Dict[str, Any]] = []
            album_artist = ", ".join(a.get("name", "") for a in data.get("artists", []) if a.get("name")) or "Unknown Artist"
            album_thumb = _extract_best_thumbnail(data)

            for item in data.get("tracks", []):
                if not item or not item.get("videoId"):
                    continue
                v_id = item["videoId"]
                track_artists = ", ".join(a.get("name", "") for a in item.get("artists", []) if a.get("name")) or album_artist
                dur_ms = parse_duration_str(item.get("duration", ""))
                if not dur_ms and item.get("duration_seconds"):
                    dur_ms = _safe_duration_ms(item["duration_seconds"])

                track_thumb = _extract_best_thumbnail(item, default_vid=v_id) or album_thumb

                tracks.append({
                    "id": v_id,
                    "title": item.get("title") or "Unknown Title",
                    "artist": track_artists,
                    "duration_ms": dur_ms,
                    "url": f"https://www.youtube.com/watch?v={v_id}",
                    "source": "ytmusic",
                    "art_url": track_thumb,
                    "thumbnail": track_thumb,
                })

            return {
                "id": browse_id,
                "name": data.get("title") or "YouTube Music Album",
                "artist": album_artist,
                "year": data.get("year"),
                "tracks": tracks,
                "art_url": album_thumb,
            }
    except Exception as e:
        logger.error(f"Failed to fetch YouTube Music album {browse_id}: {e}")

    return None


def fetch_ytmusic_track(video_id_or_url: str) -> Optional[Dict[str, Any]]:
    """
    Fetches details for a single YouTube / YouTube Music track.
    """
    parsed = parse_ytmusic_url(video_id_or_url)
    if parsed and parsed[0] == "track":
        v_id = parsed[1]
    else:
        v_id = video_id_or_url.strip()

    ytm = get_ytmusic_client()
    if ytm:
        try:
            data = ytm.get_song(v_id)
            if data and data.get("videoDetails"):
                vd = data["videoDetails"]
                dur_s = int(vd.get("lengthSeconds") or 0)
                thumb = _extract_best_thumbnail(vd, default_vid=v_id)
                return {
                    "id": v_id,
                    "title": vd.get("title") or "Unknown Title",
                    "artist": vd.get("author") or "Unknown Artist",
                    "duration_ms": dur_s * 1000,
                    "url": f"https://www.youtube.com/watch?v={v_id}",
                    "source": "ytmusic",
                    "art_url": thumb,
                    "thumbnail": thumb,
                }
        except Exception as e:
            logger.debug(f"ytmusicapi get_song failed for {v_id}: {e}")

    # Fallback to yt-dlp
    try:
        import yt_dlp
        ydl_opts = {
            "extract_flat": True,
            "quiet": True,
            "no_warnings": True,
            "socket_timeout": 10,
            "retries": 2,
            "fragment_retries": 2,
            "extractor_retries": 1,
        }
        with yt_dlp.YoutubeDL(cast(Any, ydl_opts)) as ydl:
            res = ydl.extract_info(f"https://www.youtube.com/watch?v={v_id}", download=False)
            if res:
                thumb = res.get("thumbnail") or f"https://img.youtube.com/vi/{v_id}/hqdefault.jpg"
                return {
                    "id": v_id,
                    "title": res.get("title") or "Unknown Title",
                    "artist": res.get("uploader") or res.get("channel") or "Unknown Artist",
                    "duration_ms": _safe_duration_ms(res.get("duration")),
                    "url": f"https://www.youtube.com/watch?v={v_id}",
                    "source": "ytmusic",
                    "art_url": thumb,
                    "thumbnail": thumb,
                }
    except Exception as e2:
        logger.error(f"yt-dlp track fallback failed for {v_id}: {e2}")

    return None


def _parse_ytm_search_item(r: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Normalizes a ytmusicapi search hit (song or video) into a Spoff track dict."""
    if not isinstance(r, dict) or not r.get("videoId"):
        return None
    v_id = r["videoId"]
    artists = ", ".join(a.get("name", "") for a in (r.get("artists") or []) if isinstance(a, dict) and a.get("name"))
    if not artists:
        artists = "Unknown Artist"

    dur_str = r.get("duration") or ""
    dur_ms = parse_duration_str(dur_str)
    if not dur_ms and r.get("duration_seconds"):
        dur_ms = _safe_duration_ms(r["duration_seconds"])

    thumb_url = _extract_best_thumbnail(r, default_vid=v_id)
    album_obj = r.get("album")
    album_name = album_obj.get("name") if isinstance(album_obj, dict) else None

    return {
        "id": v_id,
        "title": r.get("title") or "Unknown Title",
        "artist": artists,
        "duration_ms": dur_ms,
        "url": f"https://www.youtube.com/watch?v={v_id}",
        "source": "ytmusic",
        "album": album_name,
        "art_url": thumb_url,
        "thumbnail": thumb_url,
    }


def _dedupe_key(track: Dict[str, Any]) -> Tuple[str, str]:
    title = re.sub(
        r"(?i)\s*[\(\[](?:official\s*(?:music\s*)?(?:video|audio|lyric(?:s|\s*video)?)|lyrics?|audio|hd|4k|explicit|clean)[\)\]]",
        "",
        str(track.get("title") or ""),
    )
    title_norm = " ".join(re.findall(r"[^\W_]+", title.casefold()))
    primary_artist = str(track.get("artist") or "").split(",")[0]
    artist_norm = " ".join(re.findall(r"[^\W_]+", primary_artist.casefold()))
    return title_norm, artist_norm


def search_ytmusic_tracks(query: str, limit: int = 25) -> List[Dict[str, Any]]:
    """
    Searches YouTube Music for tracks with studio-accurate metadata.
    Combines Top Result, official Songs, and Videos (for remixes, covers, live
    sessions, and YouTube-only uploads), deduplicated in relevance order.
    Falls back gracefully to yt-dlp if needed.
    """
    q = query.strip()
    if not q:
        return []

    tracks: List[Dict[str, Any]] = []
    ytm = get_ytmusic_client()

    if ytm:
        from concurrent.futures import ThreadPoolExecutor

        def _fetch(flt: Optional[str], lim: int) -> List[Dict[str, Any]]:
            try:
                if flt is None:
                    return list(ytm.search(q, limit=lim) or [])
                return list(ytm.search(q, filter=flt, limit=lim) or [])
            except Exception as e:
                logger.debug(f"ytmusicapi search (filter={flt}) failed for '{q}': {e}")
                return []

        try:
            with ThreadPoolExecutor(max_workers=3, thread_name_prefix="spoff-ytm-search") as pool:
                f_top = pool.submit(_fetch, None, 5)
                f_songs = pool.submit(_fetch, "songs", limit)
                f_videos = pool.submit(_fetch, "videos", min(10, limit))
                top_raw = f_top.result()
                songs_raw = f_songs.result()
                videos_raw = f_videos.result()

            seen_ids: set[str] = set()
            seen_keys: set[Tuple[str, str]] = set()

            def _add(item: Dict[str, Any], allow_dup_key: bool = False) -> None:
                parsed = _parse_ytm_search_item(item)
                if not parsed:
                    return
                vid = parsed["id"]
                if vid in seen_ids:
                    return
                key = _dedupe_key(parsed)
                if not allow_dup_key and key[0] and key in seen_keys:
                    return
                seen_ids.add(vid)
                if key[0]:
                    seen_keys.add(key)
                tracks.append(parsed)

            # 1. Top result (when it is a playable song or video)
            for r in top_raw:
                if isinstance(r, dict) and r.get("category") == "Top result" and r.get("resultType") in ("song", "video"):
                    _add(r)

            # 2. Official songs (primary results)
            for r in songs_raw:
                _add(r)

            # 3. Videos (remixes, covers, live versions, unofficial uploads not indexed as songs)
            for r in videos_raw:
                _add(r)

            if tracks:
                return tracks[:limit]
        except Exception as e:
            logger.warning(f"ytmusicapi song search failed for '{q}': {e}. Using fallback.")

    # Fallback search
    try:
        import yt_dlp
        ydl_opts = {
            "extract_flat": True,
            "quiet": True,
            "no_warnings": True,
            "noplaylist": True,
            "socket_timeout": 10,
            "retries": 2,
            "fragment_retries": 2,
            "extractor_retries": 1,
        }
        with yt_dlp.YoutubeDL(cast(Any, ydl_opts)) as ydl:
            res = ydl.extract_info(f"ytsearch{limit}:{q}", download=False)
            if not res:
                return tracks
            entries: Any = res.get("entries")
            entry_list = list(entries) if entries else []
            for e in entry_list:
                if not e or not isinstance(e, dict) or not e.get("id"):
                    continue
                t_id = e["id"]
                title = e.get("title") or "Unknown Track"
                uploader = e.get("uploader") or e.get("channel") or "Unknown Artist"
                uploader = re.sub(r'(?i)\s*-\s*topic$', '', uploader).strip()
                cleaned_title = re.sub(r'(?i)\s*[\(\[](official\s*(video|audio|lyric|music\s*video)|lyrics|audio|hd|4k)[\)\]]', '', title).strip()
                if " - " in cleaned_title:
                    parts = cleaned_title.split(" - ", 1)
                    artist_part = parts[0].strip()
                    title_part = parts[1].strip()
                    if uploader.lower() in ("unknown artist", "unknown", "") or artist_part.lower() in uploader.lower() or uploader.lower() in artist_part.lower():
                        cleaned_title = title_part
                        if uploader.lower() in ("unknown artist", "unknown", ""):
                            uploader = artist_part

                thumb = e.get("thumbnail") or f"https://img.youtube.com/vi/{t_id}/hqdefault.jpg"
                tracks.append({
                    "id": t_id,
                    "title": cleaned_title if cleaned_title else title,
                    "artist": uploader,
                    "duration_ms": _safe_duration_ms(e.get("duration")),
                    "url": f"https://www.youtube.com/watch?v={t_id}",
                    "source": "ytmusic",
                    "art_url": thumb,
                    "thumbnail": thumb,
                })
    except Exception as e2:
        logger.error(f"Fallback search failed for '{q}': {e2}")

    return tracks[:limit]


def get_ytmusic_search_suggestions(query: str) -> List[str]:
    """Real-time autocomplete query suggestions for YouTube Music."""
    q = query.strip()
    if not q:
        return []
    ytm = get_ytmusic_client()
    if ytm and hasattr(ytm, "get_search_suggestions"):
        try:
            raw = ytm.get_search_suggestions(q) or []
            cleaned = [s.strip() for s in raw if isinstance(s, str) and s.strip()]
            if cleaned:
                return cleaned[:6]
        except Exception as e:
            logger.debug(f"ytmusicapi suggestions failed: {e}")
    try:
        encoded = urllib.parse.quote(q)
        url = f"https://suggestqueries.google.com/complete/search?client=youtube&ds=yt&q={encoded}"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (X11; Linux x86_64)"})
        with urllib.request.urlopen(req, timeout=3) as resp:
            content = resp.read().decode("utf-8")
        match = re.search(r'\((\[.*\])\)', content)
        if match:
            data = json.loads(match.group(1))
            return [item[0] for item in data[1][:6]]
    except Exception as e:
        logger.debug(f"YTM suggestions failed: {e}")
    return []


def fetch_ytmusic_radio(video_id: str, limit: int = 25) -> List[Dict[str, Any]]:
    """Fetches a radio / recommendations playlist based on a video ID using ytmusicapi."""
    v_id = str(video_id or "").strip()
    if not v_id:
        return []
    ytm = get_ytmusic_client()
    if not ytm:
        return []
    try:
        data = ytm.get_watch_playlist(videoId=v_id, limit=limit)
        items = data.get("tracks", []) if isinstance(data, dict) else []
        results: List[Dict[str, Any]] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            item_vid = item.get("videoId")
            if not item_vid:
                continue
            title = item.get("title") or "Unknown Track"
            artists_list = item.get("artists", [])
            artists_str = ", ".join(a.get("name", "") if isinstance(a, dict) else str(a) for a in artists_list) if artists_list else "Unknown Artist"
            dur_raw = item.get("length")
            dur_ms = 0
            if dur_raw and isinstance(dur_raw, str) and ":" in dur_raw:
                try:
                    parts = [int(p) for p in dur_raw.split(":")]
                    if len(parts) == 2:
                        dur_ms = (parts[0] * 60 + parts[1]) * 1000
                    elif len(parts) == 3:
                        dur_ms = (parts[0] * 3600 + parts[1] * 60 + parts[2]) * 1000
                except Exception:
                    pass
            thumbs = item.get("thumbnail", [])
            thumb_url = thumbs[-1].get("url") if thumbs and isinstance(thumbs[-1], dict) else f"https://img.youtube.com/vi/{item_vid}/hqdefault.jpg"
            results.append({
                "id": item_vid,
                "title": title,
                "artist": artists_str,
                "duration_ms": dur_ms,
                "url": f"https://www.youtube.com/watch?v={item_vid}",
                "art_url": thumb_url,
                "thumbnail": thumb_url,
                "source": "ytmusic",
            })
            if len(results) >= limit:
                break
        return results
    except Exception as e:
        logger.debug(f"ytmusic get_watch_playlist failed for {v_id}: {e}")
        return []

