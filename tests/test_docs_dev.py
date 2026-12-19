"""Development documentation builds require no image-rendering tools."""

import json
import re
from pathlib import Path
from textwrap import dedent
from typing import cast

from tests.docs_build import build_docs, copy_docs_project


def test_dev_rendering_uses_browser_scripts_without_image_tools(tmp_path: Path) -> None:
    # Given: documentation with deliberately unavailable TeX and Mermaid tools.
    copy_docs_project(Path(__file__).parents[1], tmp_path)
    with (tmp_path / "docs/conf.py").open("a", encoding="utf-8") as stream:
        _ = stream.write(
            dedent(
                """
                imgmath_latex = "perfcheck-missing-latex"
                imgmath_dvisvgm = "perfcheck-missing-dvisvgm"
                mermaid_cmd = "perfcheck-missing-mermaid"
                """
            )
        )

    # When: the development variant builds the actual authored documentation.
    result = build_docs(tmp_path, dev=True)

    # Then: equations and diagrams use browser scripts, not image conversion.
    assert result.returncode == 0, result.stdout + result.stderr
    html = tmp_path / "docs/_build-dev/html"
    chapter = (html / "explanation/probability-and-distributions.html").read_text(
        encoding="utf-8"
    )
    assert not re.search(r'<img\b[^>]*\bclass="[^"]*\bmath\b', chapter)
    assert "\\[" in chapter
    assert re.search(r'<script\b[^>]*src="[^"]*mathjax[^"\s]*"', chapter, re.IGNORECASE)
    landing = (html / "index.html").read_text(encoding="utf-8")
    assert "<object" not in landing
    assert 'class="mermaid"' in landing
    assert re.search(r'import mermaid from "https://[^"\s]+"', landing)
    lock = cast(
        "dict[str, object]",
        json.loads(
            (tmp_path / "tools/docs/package-lock.json").read_text(encoding="utf-8")
        ),
    )
    packages = cast("dict[str, dict[str, object]]", lock["packages"])
    version = packages["node_modules/mermaid"]["version"]
    assert isinstance(version, str)
    assert f"mermaid@{version}/dist/mermaid.esm.min.mjs" in landing
    assert "mermaid.run(" in landing
    stylesheet = (html / "_static/custom.css").read_text(encoding="utf-8")
    assert ".workflow-diagram pre.mermaid" in stylesheet
    assert not (tmp_path / "docs/_build/html/index.html").exists()
