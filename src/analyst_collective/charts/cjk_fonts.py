"""Three-tier CJK font auto-detection for matplotlib and HTML/PDF rendering.

Combines 3-tier detection (matplotlib.font_manager -> fc-list -> filesystem scan)
with language-aware preference stacks (zh-CN, zh-TW, ja-JP, ko-KR).
"""

from __future__ import annotations

import os
import platform
import re
import subprocess
import warnings
from typing import Optional

_CJK_FONT_NAME_RE = re.compile(
    r"cjk|sc|tc|jp|kr|chinese|japanese|korean|yahei|sim(h|sun)|dengxian|"
    r"fangsong|kaiti|ping[Ff]ang|hiragino|heiti|stheiti|wenquanyi|source.han|"
    r"noto.(sans|serif|mono)(.?cjk)?|malgun|nanum|batang|gungsuh|dotum|"
    r"msgothic|ipagothic|meiryo|yu.?gothic|mincho|songti|stsong|n?simsun|"
    r"apple.?gothic",
    re.IGNORECASE,
)

_CJK_UNICODE_BLOCKS = (
    (0x4E00, 0x9FFF),
    (0x3400, 0x4DBF),
    (0x3040, 0x30FF),
    (0xAC00, 0xD7AF),
    (0x3000, 0x303F),
    (0xFF00, 0xFFEF),
)

_FONT_EXTENSIONS = frozenset({".ttf", ".ttc", ".otf", ".otc", ".dfont"})

_PLATFORM_SANS_SERIF = {
    "windows": [
        "Noto Sans SC", "Noto Sans CJK SC", "Microsoft YaHei", "SimHei",
        "DengXian", "Source Han Sans SC",
    ],
    "darwin": [
        "Noto Sans CJK SC", "PingFang SC", "Hiragino Sans GB",
        "Source Han Sans SC", "Heiti SC", "STHeiti",
    ],
    "linux": [
        "Noto Sans CJK SC", "WenQuanYi Micro Hei", "Noto Sans SC",
        "WenQuanYi Zen Hei", "Source Han Sans SC",
    ],
}

_LANG_EXTRA_SANS = {
    "ja": ["Noto Sans CJK JP", "Hiragino Sans", "MS Gothic", "IPA Gothic"],
    "ko": ["Noto Sans CJK KR", "Malgun Gothic", "Nanum Gothic", "Apple Gothic"],
    "zh-tw": ["Noto Sans CJK TC", "Microsoft JhengHei", "PingFang TC"],
    "zh-hk": ["Noto Sans CJK TC", "PingFang HK", "Microsoft JhengHei"],
}

_PLATFORM_SERIF = {
    "windows": [
        "Noto Serif CJK SC", "SimSun", "NSimSun", "Source Han Serif SC", "FangSong",
    ],
    "darwin": [
        "Noto Serif CJK SC", "Songti SC", "STSong", "Source Han Serif SC",
    ],
    "linux": [
        "Noto Serif CJK SC", "WenQuanYi Zen Hei", "Source Han Serif SC",
    ],
}

_PLATFORM_MONO = {
    "windows": ["SimHei", "SimSun"],
    "darwin": ["PingFang SC", "Hiragino Sans GB"],
    "linux": ["Noto Sans Mono CJK SC", "WenQuanYi Micro Hei"],
}

_PLATFORM_HINTS = {
    "windows": (
        "No CJK fonts detected. Install Noto Sans CJK SC from "
        "https://github.com/googlefonts/noto-cjk/releases."
    ),
    "darwin": (
        "No CJK fonts detected. Run: "
        "brew install font-noto-sans-cjk-sc font-noto-serif-cjk-sc"
    ),
    "linux": (
        "No CJK fonts detected. Run: sudo apt install fonts-noto-cjk"
    ),
}


def _detect_os() -> str:
    sys_name = platform.system().lower()
    if "win" in sys_name:
        return "windows"
    if "darwin" in sys_name:
        return "darwin"
    return "linux"


def _is_cjk_font_name(name: str) -> bool:
    try:
        for ch in name:
            cp = ord(ch)
            if any(lo <= cp <= hi for lo, hi in _CJK_UNICODE_BLOCKS):
                return True
    except (TypeError, ValueError):
        pass
    return bool(_CJK_FONT_NAME_RE.search(name))


def _detect_via_matplotlib() -> list[str]:
    """Tier 1: detect CJK fonts via matplotlib.font_manager."""
    try:
        from matplotlib.font_manager import fontManager
    except ImportError:
        return []
    out: list[str] = []
    seen: set[str] = set()
    for font in fontManager.ttflist:
        if font.name not in seen and _is_cjk_font_name(font.name):
            seen.add(font.name)
            out.append(font.name)
    return out


def _detect_via_fc_list() -> list[str]:
    """Tier 2: detect CJK fonts via fc-list."""
    out: list[str] = []
    for lang in ("zh", "zh-cn", "zh-tw", "ja", "ko"):
        try:
            result = subprocess.run(
                ["fc-list", f":lang={lang}", "-f", "%{family[0]}\n"],
                capture_output=True, text=True, timeout=10,
            )
            if result.returncode == 0:
                for line in result.stdout.split("\n"):
                    name = line.split(",")[0].strip()
                    if name and name not in out:
                        out.append(name)
        except (FileNotFoundError, OSError, subprocess.TimeoutExpired):
            break
    return out


def _detect_via_filesystem() -> list[str]:
    """Tier 3: detect CJK fonts by scanning OS font directories."""
    os_key = _detect_os()
    if os_key == "windows":
        windir = os.environ.get("WINDIR", r"C:\Windows")
        font_dirs = [os.path.join(windir, "Fonts")]
    elif os_key == "darwin":
        font_dirs = [
            "/System/Library/Fonts",
            "/System/Library/Fonts/Supplemental",
            os.path.expanduser("~/Library/Fonts"),
        ]
    else:
        font_dirs = [
            "/usr/share/fonts",
            "/usr/local/share/fonts",
            os.path.expanduser("~/.fonts"),
            os.path.expanduser("~/.local/share/fonts"),
        ]

    out: list[str] = []
    seen_names: set[str] = set()
    for base_dir in font_dirs:
        if not os.path.isdir(base_dir):
            continue
        for _dirpath, _dirnames, filenames in os.walk(base_dir):
            for fname in filenames:
                ext = os.path.splitext(fname)[1].lower()
                if ext not in _FONT_EXTENSIONS:
                    continue
                if not _CJK_FONT_NAME_RE.search(fname):
                    continue
                stem = os.path.splitext(fname)[0]
                stem = re.sub(
                    r"[-_](Regular|Bold|Italic|Light|Medium|Thin|Black"
                    r"|Heavy|ExtraLight|ExtraBold|SemiBold|DemiBold"
                    r"|Normal|Oblique|It|Bd|Rg)",
                    "", stem, flags=re.IGNORECASE,
                )
                name = stem.replace("_", " ").replace("-", " ").strip()
                name_lower = name.lower()
                if name and name_lower not in seen_names:
                    seen_names.add(name_lower)
                    out.append(name)
    return out


def _find_best(stack: list[str], available: set[str], all_fonts: list[str]) -> Optional[str]:
    for name in stack:
        if name in available:
            return name
        name_lower = name.lower()
        for f in all_fonts:
            if f.lower() == name_lower:
                return f
    return all_fonts[0] if all_fonts else None


def detect_cjk_fonts(lang: str = "zh-CN") -> dict:
    """Run three-tier CJK font detection (matplotlib -> fc-list -> filesystem)."""
    cjk_fonts: list[str] = []
    method = "none"
    for tier_name, detector in (
        ("matplotlib", _detect_via_matplotlib),
        ("fc-list", _detect_via_fc_list),
        ("filesystem", _detect_via_filesystem),
    ):
        cjk_fonts = detector()
        if cjk_fonts:
            method = tier_name
            break

    os_key = _detect_os()
    if not cjk_fonts:
        return {
            "sans_serif": "DejaVu Sans",
            "serif": "DejaVu Serif",
            "mono": "DejaVu Sans Mono",
            "available": False,
            "detection_method": "none",
            "all_cjk_fonts": [],
            "warning": _PLATFORM_HINTS.get(os_key, _PLATFORM_HINTS["linux"]),
        }

    available_set = set(cjk_fonts)
    sans_stack = list(_PLATFORM_SANS_SERIF.get(os_key, _PLATFORM_SANS_SERIF["linux"]))
    lang_norm = lang.lower()
    if lang_norm.startswith("ja"):
        sans_stack = _LANG_EXTRA_SANS["ja"] + sans_stack
    elif lang_norm.startswith("ko"):
        sans_stack = _LANG_EXTRA_SANS["ko"] + sans_stack
    elif lang_norm in ("zh-tw", "zh_hant"):
        sans_stack = _LANG_EXTRA_SANS["zh-tw"] + sans_stack
    elif lang_norm in ("zh-hk",):
        sans_stack = _LANG_EXTRA_SANS["zh-hk"] + sans_stack

    serif_stack = list(_PLATFORM_SERIF.get(os_key, _PLATFORM_SERIF["linux"]))
    mono_stack = list(_PLATFORM_MONO.get(os_key, _PLATFORM_MONO["linux"]))

    sans = _find_best(sans_stack, available_set, cjk_fonts)
    serif = _find_best(serif_stack, available_set, cjk_fonts) or sans
    mono = _find_best(mono_stack, available_set, cjk_fonts) or sans

    return {
        "sans_serif": sans,
        "serif": serif,
        "mono": mono,
        "available": True,
        "detection_method": method,
        "all_cjk_fonts": cjk_fonts,
        "warning": None,
    }


def configure_cjk_rcparams(lang: str = "zh-CN") -> dict:
    """Detect CJK fonts and prepend them to matplotlib rcParams."""
    result = detect_cjk_fonts(lang)
    try:
        import matplotlib as _mpl
    except ImportError:
        return result

    _mpl.rcParams["axes.unicode_minus"] = False

    if not result["available"]:
        if lang.lower().startswith(("zh", "ja", "ko")):
            warnings.warn(result["warning"] or "No CJK fonts detected.")
        return result

    for key, rc_key in (
        ("sans_serif", "font.sans-serif"),
        ("serif", "font.serif"),
        ("mono", "font.monospace"),
    ):
        cur = _mpl.rcParams.get(rc_key, [])
        if not isinstance(cur, list):
            cur = [str(cur)]
        cur = list(cur)
        font_name = result.get(key)
        if font_name and font_name not in cur:
            _mpl.rcParams[rc_key] = [font_name] + cur

    return result


def configure_cjk_fonts(lang: str = "zh-CN") -> Optional[str]:
    """Configure matplotlib rcParams for CJK rendering; return chosen font name or None."""
    result = configure_cjk_rcparams(lang)
    return result["sans_serif"] if result["available"] else None


def format_as_css_fontface(result: dict) -> str:
    """Generate CSS @font-face rules for embedding in HTML/PDF templates."""
    if not result.get("available"):
        return "/* No CJK fonts detected -- @font-face rules skipped. */"

    sans = result.get("sans_serif")
    serif = result.get("serif")
    os_key = _detect_os()

    sans_fallbacks = [sans] if sans else []
    for name in _PLATFORM_SANS_SERIF.get(os_key, []):
        if name not in sans_fallbacks:
            sans_fallbacks.append(name)

    serif_fallbacks = [serif] if serif else []
    for name in _PLATFORM_SERIF.get(os_key, []):
        if name not in serif_fallbacks:
            serif_fallbacks.append(name)

    sans_local = ",\n       ".join(f'local("{n}")' for n in sans_fallbacks[:5])
    serif_local = ",\n       ".join(f'local("{n}")' for n in serif_fallbacks[:5])
    unicode_ranges = (
        "U+2E80-2EFF, U+3000-303F, U+31C0-31EF, U+3200-32FF,\n"
        "    U+3300-33FF, U+3400-4DBF, U+4E00-9FFF, U+F900-FAFF,\n"
        "    U+FE10-FE1F, U+FE30-FE4F, U+FF00-FFEF,\n"
        "    U+20000-2A6DF, U+2A700-2B73F, U+2B740-2B81F, U+2F800-2FA1F"
    )
    return (
        f"/* Auto-generated CJK @font-face rules */\n"
        f"/* Detection method: {result.get('detection_method', 'unknown')} */\n\n"
        "@font-face {\n"
        '  font-family: "CJK Body";\n'
        f"  src: {serif_local};\n"
        f"  unicode-range:\n    {unicode_ranges};\n"
        "}\n\n"
        "@font-face {\n"
        '  font-family: "CJK Heading";\n'
        f"  src: {sans_local};\n"
        f"  unicode-range:\n    {unicode_ranges};\n"
        "}"
    )


def format_as_markdown(result: dict) -> str:
    """Format detection result as a markdown summary."""
    lines = [
        "## CJK Font Detection",
        "",
        f"- **Available:** {'YES' if result.get('available') else 'NO'}",
        f"- **Method:** {result.get('detection_method', 'none')}",
        f"- **Sans-serif:** {result.get('sans_serif', 'N/A')}",
        f"- **Serif:** {result.get('serif', 'N/A')}",
        f"- **Monospace:** {result.get('mono', 'N/A')}",
        "",
    ]
    if result.get("warning"):
        lines.append(f"**Warning:** {result['warning']}")
        lines.append("")
    if result.get("all_cjk_fonts"):
        lines.append("### All Detected CJK Fonts")
        lines.append("")
        for name in sorted(result["all_cjk_fonts"]):
            lines.append(f"- {name}")
    return "\n".join(lines)
