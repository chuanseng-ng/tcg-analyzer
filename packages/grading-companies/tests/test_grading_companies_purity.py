"""The grading-company adapters must depend only on the stdlib and `tcg_domain`.

`packages/grading-companies` holds published reference scales, rules, and the
`GradingCompanyAdapter` port. Predictors are injected at construction so the
API can serve grade ladders and company rules without ever importing OpenCV,
NumPy, SQLAlchemy, or any `tcg_ml_*` package.

Modelled on `packages/economic-engine/tests/test_economic_engine_purity.py`.
"""

from __future__ import annotations

import json
import subprocess
import sys
import textwrap
import tomllib
from pathlib import Path

ALLOWED_WORKSPACE = ("tcg_grading_companies", "tcg_domain")

PROBE = textwrap.dedent(
    """
    import json
    import sys

    before = set(sys.modules)
    import tcg_grading_companies  # noqa: F401
    imported = {{name.split(".")[0] for name in set(sys.modules) - before}}
    allowed = set(sys.stdlib_module_names) | {allowed!r}
    print(json.dumps(sorted(imported - allowed)))
    """
).format(allowed=set(ALLOWED_WORKSPACE))


def test_importing_grading_companies_pulls_in_nothing_else() -> None:
    result = subprocess.run(
        [sys.executable, "-c", PROBE],
        capture_output=True,
        text=True,
        check=True,
    )
    third_party = json.loads(result.stdout)

    assert third_party == [], (
        f"tcg_grading_companies imported non-stdlib modules: {third_party}. "
        "Grading-company adapters are published reference data plus injected "
        "predictors; they must never import ML packages, databases, or clients."
    )


def test_the_package_declares_only_the_domain() -> None:
    manifest = Path(__file__).resolve().parents[1] / "pyproject.toml"
    project = tomllib.loads(manifest.read_text(encoding="utf-8"))["project"]

    assert project["dependencies"] == ["tcg-domain"]
    assert "optional-dependencies" not in project


def test_the_public_surface_is_explicit() -> None:
    import tcg_grading_companies

    exported = {name for name in vars(tcg_grading_companies) if not name.startswith("_")}
    incidental = {
        "annotations",
        "companies",
        "errors",
        "port",
        "reference",
        "scale",
    }

    assert exported - incidental == set(tcg_grading_companies.__all__)
