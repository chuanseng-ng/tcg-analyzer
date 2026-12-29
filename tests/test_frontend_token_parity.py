"""Guard against design-token drift between `apps/web` and `apps/annotation`.

ADR 0001 keeps the two Next.js apps free of a shared TypeScript build package
for two apps, so their `styles/tokens.css` files are copied rather than
imported. This test extracts every CSS custom-property declaration from both
files and asserts identical token names and values in light and dark modes.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_COMMENT = re.compile(r"/\*.*?\*/", re.DOTALL)
_DECLARATION = re.compile(r"(--[a-z0-9-]+)\s*:\s*([^;]+);")


def _extract_tokens(path: Path) -> list[tuple[str, str]]:
    text = _COMMENT.sub("", path.read_text(encoding="utf-8"))
    return [(name, " ".join(value.split())) for name, value in _DECLARATION.findall(text)]


def test_web_and_annotation_design_tokens_stay_in_sync() -> None:
    web_tokens = _extract_tokens(ROOT / "apps/web/styles/tokens.css")
    annotation_tokens = _extract_tokens(ROOT / "apps/annotation/styles/tokens.css")

    assert web_tokens, "expected CSS custom properties in apps/web/styles/tokens.css"
    assert annotation_tokens == web_tokens, (
        "apps/annotation/styles/tokens.css has drifted from apps/web/styles/tokens.css. "
        "Update both token files together so light/dark palettes and spacing stay aligned."
    )
