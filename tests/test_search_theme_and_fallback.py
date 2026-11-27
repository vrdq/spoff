"""Tests for search overhaul, signed-in format fallback, and dotfiles theme adaptation."""
import asyncio
import http.cookiejar
import json
from unittest.mock import Mock, patch

from spoff import search, storage, streamer, theme, ytmusic


def _cookie(domain, name, value="v"):
    return http.cookiejar.Cookie(
        0, name, value, None, False, domain, True, domain.startswith("."), "/",
        True, True, 2000000000, False, None, None, {},
    )


def test_signed_in_requested_format_not_available_falls_back_to_signed_out():
    calls = []

    class FakeYDL:
        def __init__(self, opts):
            self.signed_in = "cookiefile" in opts

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def extract_info(self, url, download=False):
            calls.append((self.signed_in, url))
            if self.signed_in:
                raise Exception(
                    "ERROR: [youtube] 28jp-30w8Lg: Requested format is not available. "
                    "Use --list-formats for a list of available formats"
                )
            return {"url": "https://audio.example/paparazzi.webm", "title": "Paparazzi", "duration": 208, "ext": "webm"}

    streamer.invalidate_stream_cache("Paparazzi", "Lady Gaga", direct_url="https://www.youtube.com/watch?v=28jp-30w8Lg")
    streamer.set_youtube_login(("brave", "/p", None))
    try:
        with patch("yt_dlp.cookies.extract_cookies_from_browser", return_value=[_cookie(".youtube.com", "SAPISID")]), \
             patch.object(streamer, "_js_runtimes", return_value={"node": {}}), \
             patch.object(streamer.yt_dlp, "YoutubeDL", FakeYDL):
            res = streamer.search_and_resolve_stream(
                "Paparazzi", "Lady Gaga", direct_url="https://www.youtube.com/watch?v=28jp-30w8Lg"
            )
    finally:
        streamer.set_youtube_login(None)

    assert res is not None
    assert res["stream_url"] == "https://audio.example/paparazzi.webm"
    assert res["signed_out_fallback"] is True
    assert calls[0][0] is True
    assert calls[1][0] is False
    assert calls[1][1] == "https://www.youtube.com/watch?v=28jp-30w8Lg"


def test_ytmusic_search_combines_top_result_songs_and_videos_with_dedupe():
    class FakeYTM:
        def search(self, q, filter=None, limit=25):
            if filter is None:
                return [
                    {"category": "Top result", "resultType": "song", "videoId": "top11111111",
                     "title": "Paparazzi", "artists": [{"name": "Lady Gaga"}], "duration": "3:28"},
                ]
            if filter == "songs":
                return [
                    {"videoId": "top11111111", "title": "Paparazzi", "artists": [{"name": "Lady Gaga"}], "duration": "3:28"},
                    {"videoId": "dup22222222", "title": "Paparazzi (Official Audio)", "artists": [{"name": "Lady Gaga"}], "duration": "3:28"},
                    {"videoId": "pok33333333", "title": "Poker Face", "artists": [{"name": "Lady Gaga"}], "duration": "3:57"},
                ]
            if filter == "videos":
                return [
                    {"videoId": "rem44444444", "title": "Paparazzi (Slowed + Reverb)", "artists": [{"name": "Lady Gaga"}], "duration": "4:10"},
                ]
            return []

    with patch.object(ytmusic, "get_ytmusic_client", return_value=FakeYTM()):
        results = ytmusic.search_ytmusic_tracks("paparazzi lady gaga", limit=10)

    ids = [r["id"] for r in results]
    assert ids == ["top11111111", "pok33333333", "rem44444444"]


def test_resolve_collection_url_handles_spotify_album():
    fake_album = {
        "id": "alb123",
        "name": "The Fame",
        "tracks": [{"id": "t1", "title": "Paparazzi", "artist": "Lady Gaga", "duration_ms": 208000}],
    }
    with patch("spoff.spotify.fetch_spotify_album", return_value=fake_album):
        res = search.resolve_collection_url("https://open.spotify.com/album/1qwlxZTNLe1jq3b0iidlue")
    assert res is not None
    assert res["kind"] == "Spotify album"
    assert res["name"] == "The Fame"
    assert len(res["tracks"]) == 1


def test_theme_detection_matugen_kitty_pywal_and_ansi_fallback(tmp_path):
    # 1. ANSI fallback when no dotfiles exist
    ansi = theme.detect_dotfiles_palette(home=tmp_path)
    assert ansi.source == "Terminal ANSI"
    assert ansi.bg == "ansi_default"

    # 2. Pywal
    wal_dir = tmp_path / ".cache" / "wal"
    wal_dir.mkdir(parents=True)
    (wal_dir / "colors.json").write_text(json.dumps({
        "special": {"background": "#101018", "foreground": "#ecebf5"},
        "colors": {"color1": "#ff6666", "color2": "#66dd88", "color3": "#eedd77", "color4": "#88aaff", "color8": "#555566"},
    }))
    wal = theme.detect_dotfiles_palette(home=tmp_path)
    assert wal.source == "Pywal"
    assert wal.accent == "#88aaff"

    # 3. Kitty overrides Pywal
    kitty_dir = tmp_path / ".config" / "kitty"
    kitty_dir.mkdir(parents=True)
    (kitty_dir / "kitty-colors.conf").write_text(
        "background #131318\nforeground #e5e1e9\ncolor4 #c4c0ff\ncolor2 #a6e3a1\n"
    )
    kitty = theme.detect_dotfiles_palette(home=tmp_path)
    assert kitty.source == "Kitty"
    assert kitty.accent == "#c4c0ff"

    # 4. Matugen overrides Kitty
    mat_dir = tmp_path / ".config" / "matugen" / "generated"
    mat_dir.mkdir(parents=True)
    (mat_dir / "dusky_tui.json").write_text(json.dumps({
        "bg": "#131318", "fg": "#e5e1e9", "accent": "#b4b0ff", "error": "#ffb4ab", "muted": "#47464f"
    }))
    mat = theme.detect_dotfiles_palette(home=tmp_path)
    assert mat.source == "Matugen"
    assert mat.accent == "#b4b0ff"
    t_obj = theme.to_textual_theme(mat, "spoff-dotfiles")
    assert t_obj.variables["spoff-accent"] == "#b4b0ff"


def test_storage_theme_mode_and_search_history_round_trip(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DATA_DIR", tmp_path)
    monkeypatch.setattr(storage, "CONFIG_FILE", tmp_path / "config.json")

    assert storage.get_saved_theme_mode() == "default"
    storage.save_theme_mode("dotfiles")
    assert storage.get_saved_theme_mode() == "dotfiles"

    storage.add_search_history("Lady Gaga")
    storage.add_search_history("Daft Punk")
    storage.add_search_history("lady gaga")
    storage.add_search_history("https://open.spotify.com/track/123")  # URLs skipped
    assert storage.get_search_history() == ["lady gaga", "Daft Punk"]


def test_filter_tracks_modal_multi_token_matching():
    from spoff.app import FilterTracksModal
    from textual.app import App

    tracks = [
        {"title": "Paparazzi", "artist": "Lady Gaga", "album": "The Fame"},
        {"title": "Dracula", "artist": "Tame Impala", "album": "Currents"},
        {"title": "Poker Face", "artist": "Lady Gaga", "album": "The Fame"},
    ]

    async def run():
        modal = FilterTracksModal(tracks, "Search")
        class Host(App):
            def on_mount(self):
                self.push_screen(modal)
        app = Host()
        async with app.run_test() as pilot:
            await pilot.pause(0.1)
            modal._populate_table("gaga papa")
            assert modal.matching_indices == [0]
            modal._populate_table("impala drac")
            assert modal.matching_indices == [1]

    asyncio.run(run())
