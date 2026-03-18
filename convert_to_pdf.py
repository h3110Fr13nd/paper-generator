"""
convert_to_pdf.py
─────────────────────────────────────────────────────────────────
Converts research_paper.md (with its figures/) to a styled PDF.
Always runs from the paper_generator directory so figures/ is found.

Usage:
    uv run convert_to_pdf.py                 # converts research_paper.md
    uv run convert_to_pdf.py path/to/file.md # copies to SCRIPT_DIR first, then converts
"""

import sys
import shutil
import tempfile
import subprocess
from datetime import datetime
from pathlib import Path

SCRIPT_DIR   = Path(__file__).parent          # paper_generator/
STYLE_CSS    = SCRIPT_DIR / "paper_style.css"
VERSIONS_DIR = SCRIPT_DIR / "versions"


def convert(source_md: Path) -> Path:
    VERSIONS_DIR.mkdir(exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    pdf_name  = f"{source_md.stem}_{timestamp}.pdf"
    pdf_path  = VERSIONS_DIR / pdf_name

    # If the source file is NOT in SCRIPT_DIR we copy it there temporarily
    # so that all relative paths (figures/) resolve correctly.
    if source_md.parent.resolve() != SCRIPT_DIR.resolve():
        tmp_md = SCRIPT_DIR / f"_tmp_convert_{timestamp}.md"
        shutil.copy2(source_md, tmp_md)
        working_md = tmp_md
        cleanup = True
    else:
        working_md = source_md
        cleanup = False

    try:
        print(f"Converting {source_md.name} → {pdf_name} …")

        # Resolve all image paths in the markdown to absolute paths
        # so pandoc --embed-resources can always find them.
        import re
        md_text = working_md.read_text(encoding="utf-8")
        img_re  = re.compile(r'!\[([^\]]*)\]\(([^)]+)\)')

        def make_absolute(m):
            alt, path = m.group(1), m.group(2)
            if path.startswith(("http://", "https://", "data:")):
                return m.group(0)  # already absolute URL or data URI
            abs_path = (source_md.parent / path).resolve()
            return f"![{alt}]({abs_path})"

        patched_md = img_re.sub(make_absolute, md_text)
        patched_file = SCRIPT_DIR / f"_tmp_patched_{timestamp}.md"
        patched_file.write_text(patched_md, encoding="utf-8")

        # Step 1: pandoc → self-contained HTML (images inlined as base64)
        with tempfile.NamedTemporaryFile(suffix=".html", delete=False,
                                         dir=SCRIPT_DIR) as tmp:
            tmp_html = Path(tmp.name)

        result = subprocess.run(
            ["pandoc", str(patched_file),
             "--standalone",
             "--embed-resources",
             "--resource-path", str(SCRIPT_DIR),
             "--metadata", "title=CIS Hardening Sentinel - Research Paper",
             "-o", str(tmp_html)],
            capture_output=True, text=True,
            cwd=str(SCRIPT_DIR),
        )

        patched_file.unlink(missing_ok=True)

        if result.returncode != 0:
            print(f"pandoc error:\n{result.stderr}")
            raise RuntimeError("pandoc failed")

        if result.stderr:
            print(f"pandoc warnings:\n{result.stderr}")

        # Step 2: weasyprint → PDF
        from weasyprint import HTML, CSS
        stylesheets = [CSS(filename=str(STYLE_CSS))] if STYLE_CSS.exists() else []
        HTML(
            filename=str(tmp_html),
            base_url=str(SCRIPT_DIR),
        ).write_pdf(str(pdf_path), stylesheets=stylesheets)

        tmp_html.unlink(missing_ok=True)

    finally:
        if cleanup and working_md.exists():
            working_md.unlink()

    print(f"✅ PDF saved: {pdf_path}  ({pdf_path.stat().st_size // 1024} KB)")
    return pdf_path


if __name__ == "__main__":
    if len(sys.argv) > 1:
        target = Path(sys.argv[1]).resolve()
    else:
        # Default: use the canonical research_paper.md right next to this script
        target = SCRIPT_DIR / "research_paper.md"

    convert(target)
