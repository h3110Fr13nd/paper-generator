"""
generate_figures.py
────────────────────────────────────────────────────────────
Post-processing tool that replaces every fenced Mermaid code block
in research_paper.md with an actual embedded PNG image.

Rendering uses the public mermaid.ink API — no local dependencies needed.
Images are saved to paper_generator/figures/figure_N.png and the
Markdown is updated in-place with ![caption](figures/figure_N.png).

Usage:
    uv run generate_figures.py
"""

import re
import base64
import urllib.request
import urllib.error
from pathlib import Path

# ── Config ────────────────────────────────────────────────────────────────────
PAPER_PATH    = Path(__file__).parent / "research_paper.md"
FIGURES_DIR   = Path(__file__).parent / "figures"
MERMAID_INK   = "https://mermaid.ink/img/{encoded}?type=png"
MERMAID_RE    = re.compile(
    r'```mermaid\s*\n(.*?)```',
    re.DOTALL | re.IGNORECASE
)
# Looks for an optional caption line immediately after the closing ```
# e.g.  *Figure 1: Something.*   or   _Figure 1: Something_
CAPTION_RE    = re.compile(r'^\s*[\*_]?(Figure\s*\d*[.:][^\n]*)[\*_]?\s*$', re.MULTILINE)
# ─────────────────────────────────────────────────────────────────────────────


def encode_mermaid(diagram: str) -> str:
    """Base64-encode Mermaid source for the mermaid.ink API."""
    return base64.urlsafe_b64encode(diagram.strip().encode("utf-8")).decode("ascii")


def download_png(url: str, dest: Path) -> bool:
    """Download a PNG from url to dest. Returns True on success."""
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=30) as response:
            dest.write_bytes(response.read())
        return True
    except urllib.error.URLError as exc:
        print(f"  ⚠  Failed to fetch {url}: {exc}")
        return False


def extract_caption(text: str, block_end_pos: int) -> str | None:
    """Look for a caption line within the 3 lines following block_end_pos."""
    tail = text[block_end_pos : block_end_pos + 300]
    m = CAPTION_RE.search(tail)
    return m.group(1).strip(" *_") if m else None


def process_paper(paper_path: Path) -> None:
    if not paper_path.exists():
        print(f"❌  Paper not found: {paper_path}")
        return

    FIGURES_DIR.mkdir(exist_ok=True)

    content = paper_path.read_text(encoding="utf-8")
    replacements: list[tuple[str, str]] = []  # (original_block, replacement_md)
    figure_index = 1

    for match in MERMAID_RE.finditer(content):
        diagram_source = match.group(1)
        full_block     = match.group(0)           # the entire ```mermaid...``` span
        block_end      = match.end()

        figure_filename = f"figure_{figure_index}.png"
        figure_path     = FIGURES_DIR / figure_filename
        rel_path        = f"figures/{figure_filename}"

        print(f"\n[Figure {figure_index}] Rendering Mermaid diagram → {rel_path}")

        encoded = encode_mermaid(diagram_source)
        url     = MERMAID_INK.format(encoded=encoded)

        success = download_png(url, figure_path)

        if success:
            # Try to find an existing caption in the source
            caption = extract_caption(content, block_end)
            if not caption:
                caption = f"Figure {figure_index}: Architectural diagram"

            replacement = f"![{caption}]({rel_path})\n*{caption}*"
            replacements.append((full_block, replacement))
            print(f"  ✅  Saved {figure_path} ({figure_path.stat().st_size // 1024} KB)")
        else:
            print(f"  ⚠  Keeping original Mermaid block for Figure {figure_index}.")

        figure_index += 1

    if not replacements:
        print("\nNo Mermaid diagrams found — nothing to replace.")
        return

    # Apply all replacements (latest first to preserve positions)
    for original, replacement in replacements:
        content = content.replace(original, replacement, 1)

    paper_path.write_text(content, encoding="utf-8")
    print(f"\n✅  Done. {len(replacements)} diagram(s) replaced with real images in {paper_path}")

    # Save a versioned copy so figure runs are also trackable
    from datetime import datetime
    versions_dir = paper_path.parent / "versions"
    versions_dir.mkdir(exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    versioned = versions_dir / f"research_paper_{timestamp}_figures.md"
    versioned.write_text(content, encoding="utf-8")
    print(f"📁  Versioned (with figures) saved to: {versioned}")


if __name__ == "__main__":
    process_paper(PAPER_PATH)
