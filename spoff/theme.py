"""Theme system for Spoff: Default monochrome dark + adaptive Dotfiles / Terminal theme.

Reads colors from common Linux dotfiles generators (Matugen / Dusky, Kitty,
Pywal, Wallust, Foot, Alacritty) and falls back cleanly to terminal ANSI 16
colors when no config file is found.
"""
from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Optional, Tuple

from textual.theme import Theme

logger = logging.getLogger("theme")

_HEX_RE = re.compile(r"^#?[0-9a-fA-F]{6}$")


@dataclass(frozen=True)
class ThemePalette:
    bg: str
    surface: str
    surface_alt: str
    border: str
    border_focus: str
    fg: str
    fg_bright: str
    fg_muted: str
    fg_dim: str
    accent: str
    accent_dim: str
    success: str
    warning: str
    error: str
    source: str = "Default"


DEFAULT_PALETTE = ThemePalette(
    bg="#121212",
    surface="#181818",
    surface_alt="#262626",
    border="#2a2a2a",
    border_focus="#767676",
    fg="#e2e2e2",
    fg_bright="#ffffff",
    fg_muted="#888888",
    fg_dim="#555555",
    accent="#ffffff",
    accent_dim="#767676",
    success="#6cc483",
    warning="#c4a768",
    error="#e06c75",
    source="Default",
)


def _norm_hex(value: Optional[str]) -> Optional[str]:
    if not value or not isinstance(value, str):
        return None
    v = value.strip().strip("\"'")
    if not _HEX_RE.match(v):
        return None
    return v if v.startswith("#") else f"#{v}"


def _hex_to_rgb(hex_color: str) -> Tuple[int, int, int]:
    h = hex_color.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _rgb_to_hex(r: int, g: int, b: int) -> str:
    return f"#{max(0, min(255, r)):02x}{max(0, min(255, g)):02x}{max(0, min(255, b)):02x}"


def _blend(c1: str, c2: str, t: float) -> str:
    """Blends hex color c1 toward c2 by factor t in [0, 1]."""
    r1, g1, b1 = _hex_to_rgb(c1)
    r2, g2, b2 = _hex_to_rgb(c2)
    return _rgb_to_hex(
        round(r1 + (r2 - r1) * t),
        round(g1 + (g2 - g1) * t),
        round(b1 + (b2 - b1) * t),
    )


def _luminance(hex_color: str) -> float:
    r, g, b = _hex_to_rgb(hex_color)
    return (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255.0


def _build_palette(
    *,
    bg: str,
    fg: str,
    accent: str,
    success: Optional[str] = None,
    warning: Optional[str] = None,
    error: Optional[str] = None,
    muted: Optional[str] = None,
    source: str = "Dotfiles",
) -> ThemePalette:
    """Builds a cohesive high-contrast palette from core dotfiles colors."""
    is_dark = _luminance(bg) < 0.5
    lift = "#ffffff" if is_dark else "#000000"
    surface = _blend(bg, fg, 0.05)
    surface_alt = _blend(bg, accent, 0.14) if is_dark else _blend(bg, accent, 0.18)
    border = _blend(bg, muted or fg, 0.22)
    border_focus = accent
    fg_bright = _blend(fg, lift, 0.35)
    fg_muted = _blend(bg, fg, 0.62)
    fg_dim = _blend(bg, fg, 0.38)
    accent_dim = _blend(bg, accent, 0.55)
    return ThemePalette(
        bg=bg,
        surface=surface,
        surface_alt=surface_alt,
        border=border,
        border_focus=border_focus,
        fg=fg,
        fg_bright=fg_bright,
        fg_muted=fg_muted,
        fg_dim=fg_dim,
        accent=accent,
        accent_dim=accent_dim,
        success=success or "#6cc483",
        warning=warning or "#e5c07b",
        error=error or "#e06c75",
        source=source,
    )


def _parse_kitty_colors(path: Path) -> Dict[str, str]:
    colors: Dict[str, str] = {}
    try:
        text = path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return colors
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip() if not raw.strip().startswith("#") else ""
        # Handle inline hex values like `foreground #e5e1e9` without stripping the `#hex`
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        parts = stripped.split()
        if len(parts) >= 2:
            key = parts[0].lower()
            val = _norm_hex(parts[1])
            if val:
                colors[key] = val
    return colors


def _read_matugen_dusky(home: Path) -> Optional[ThemePalette]:
    tui_json = home / ".config" / "matugen" / "generated" / "dusky_tui.json"
    kitty_conf = home / ".config" / "matugen" / "generated" / "kitty-colors.conf"
    data: Dict[str, str] = {}
    if tui_json.is_file():
        try:
            raw = json.loads(tui_json.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                data = {k: v for k, v in raw.items() if isinstance(v, str)}
        except (OSError, ValueError):
            data = {}
    kitty = _parse_kitty_colors(kitty_conf) if kitty_conf.is_file() else {}
    if not data and not kitty:
        return None
    bg = _norm_hex(data.get("bg")) or kitty.get("background")
    fg = _norm_hex(data.get("fg")) or kitty.get("foreground")
    accent = (
        _norm_hex(data.get("accent"))
        or kitty.get("color4")
        or kitty.get("url_color")
        or kitty.get("color12")
    )
    if not (bg and fg and accent):
        return None
    success = kitty.get("color2") or _norm_hex(data.get("success"))
    warning = kitty.get("color3") or _norm_hex(data.get("warning"))
    error = _norm_hex(data.get("error")) or kitty.get("color9") or kitty.get("color1")
    muted = _norm_hex(data.get("muted")) or kitty.get("color0")
    return _build_palette(
        bg=bg,
        fg=fg,
        accent=accent,
        success=success,
        warning=warning,
        error=error,
        muted=muted,
        source="Matugen",
    )


def _read_kitty(home: Path) -> Optional[ThemePalette]:
    kitty_dir = home / ".config" / "kitty"
    candidates = [
        kitty_dir / "kitty-colors.conf",
        kitty_dir / "dank-theme.conf",
        kitty_dir / "current-theme.conf",
        kitty_dir / "colors.conf",
    ]
    kitty_conf = kitty_dir / "kitty.conf"
    if kitty_conf.is_file():
        try:
            for line in kitty_conf.read_text(encoding="utf-8", errors="ignore").splitlines():
                stripped = line.strip()
                if stripped.lower().startswith("include "):
                    inc = stripped.split(None, 1)[1].strip().strip("\"'")
                    inc_path = Path(inc).expanduser()
                    if not inc_path.is_absolute():
                        inc_path = kitty_dir / inc_path
                    if inc_path not in candidates:
                        candidates.insert(0, inc_path)
        except OSError:
            pass
    for path in candidates:
        if not path.is_file():
            continue
        c = _parse_kitty_colors(path)
        bg = c.get("background")
        fg = c.get("foreground")
        accent = c.get("color4") or c.get("url_color") or c.get("color5") or c.get("color6")
        if bg and fg and accent:
            return _build_palette(
                bg=bg,
                fg=fg,
                accent=accent,
                success=c.get("color2"),
                warning=c.get("color3"),
                error=c.get("color9") or c.get("color1"),
                muted=c.get("color8") or c.get("color0"),
                source="Kitty",
            )
    return None


def _read_pywal(home: Path) -> Optional[ThemePalette]:
    for label, path in (
        ("Pywal", home / ".cache" / "wal" / "colors.json"),
        ("Wallust", home / ".cache" / "wallust" / "colors.json"),
    ):
        if not path.is_file():
            continue
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        special = raw.get("special") or {}
        colors = raw.get("colors") or {}
        bg = _norm_hex(special.get("background") or colors.get("color0"))
        fg = _norm_hex(special.get("foreground") or colors.get("color7"))
        accent = _norm_hex(colors.get("color4") or colors.get("color5") or colors.get("color2"))
        if bg and fg and accent:
            return _build_palette(
                bg=bg,
                fg=fg,
                accent=accent,
                success=_norm_hex(colors.get("color2")),
                warning=_norm_hex(colors.get("color3")),
                error=_norm_hex(colors.get("color1")),
                muted=_norm_hex(colors.get("color8")),
                source=label,
            )
    return None


def _read_foot(home: Path) -> Optional[ThemePalette]:
    for path in (
        home / ".config" / "matugen" / "generated" / "foot-colors.ini",
        home / ".config" / "foot" / "foot.ini",
    ):
        if not path.is_file():
            continue
        vals: Dict[str, str] = {}
        try:
            for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
                s = line.strip()
                if not s or s.startswith(("#", ";", "[")) or "=" not in s:
                    continue
                k, v = s.split("=", 1)
                h = _norm_hex(v.split()[0])
                if h:
                    vals[k.strip().lower()] = h
        except OSError:
            continue
        bg = vals.get("background")
        fg = vals.get("foreground")
        accent = vals.get("regular4") or vals.get("bright4") or vals.get("regular5")
        if bg and fg and accent:
            return _build_palette(
                bg=bg,
                fg=fg,
                accent=accent,
                success=vals.get("regular2"),
                warning=vals.get("regular3"),
                error=vals.get("regular1"),
                muted=vals.get("bright0"),
                source="Foot",
            )
    return None


def detect_dotfiles_palette(home: Optional[Path] = None) -> ThemePalette:
    """Detects the user's active dotfiles theme, falling back to terminal ANSI."""
    root = Path(home) if home is not None else Path.home()
    for reader in (_read_matugen_dusky, _read_kitty, _read_pywal, _read_foot):
        try:
            palette = reader(root)
            if palette is not None:
                return palette
        except Exception:
            logger.debug("Theme reader %s failed", reader.__name__, exc_info=True)
    return ThemePalette(
        bg="ansi_default",
        surface="ansi_black",
        surface_alt="ansi_bright_black",
        border="ansi_bright_black",
        border_focus="ansi_blue",
        fg="ansi_white",
        fg_bright="ansi_bright_white",
        fg_muted="ansi_white",
        fg_dim="ansi_bright_black",
        accent="ansi_blue",
        accent_dim="ansi_cyan",
        success="ansi_green",
        warning="ansi_yellow",
        error="ansi_red",
        source="Terminal ANSI",
    )


def get_palette(mode: str, home: Optional[Path] = None) -> ThemePalette:
    if mode == "dotfiles":
        return detect_dotfiles_palette(home=home)
    return DEFAULT_PALETTE


def to_textual_theme(palette: ThemePalette, name: str) -> Theme:
    """Converts a ThemePalette into a Textual Theme with custom CSS variables."""
    from textual.theme import BUILTIN_THEMES

    is_ansi = palette.bg.startswith("ansi_")
    dark = True if is_ansi else (_luminance(palette.bg) < 0.5)
    variables = dict(BUILTIN_THEMES["ansi-dark"].variables) if is_ansi else {}
    variables.update({
        "ansi-background": palette.bg if is_ansi else "ansi_default",
        "ansi-foreground": palette.fg if is_ansi else "ansi_white",
        "spoff-bg": palette.bg,
        "spoff-surface": palette.surface,
        "spoff-surface-alt": palette.surface_alt,
        "spoff-border": palette.border,
        "spoff-border-focus": palette.border_focus,
        "spoff-fg": palette.fg,
        "spoff-fg-bright": palette.fg_bright,
        "spoff-fg-muted": palette.fg_muted,
        "spoff-fg-dim": palette.fg_dim,
        "spoff-accent": palette.accent,
        "spoff-accent-dim": palette.accent_dim,
        "spoff-success": palette.success,
        "spoff-warning": palette.warning,
        "spoff-error": palette.error,
    })
    return Theme(
        name=name,
        primary=palette.accent,
        secondary=palette.accent_dim,
        accent=palette.accent,
        foreground=palette.fg,
        background=palette.bg,
        surface=palette.surface,
        panel=palette.surface,
        success=palette.success,
        warning=palette.warning,
        error=palette.error,
        dark=dark,
        ansi=is_ansi,
        variables=variables,
    )
