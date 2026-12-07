"""Documentation must not drift from the code: generated docs are current, the checksum in DEPLOYMENT.md matches
the contract, every test referenced by the docs exists, and relative links resolve."""
import hashlib
import importlib.util
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
DOCS = ROOT / "docs"


def _gen():
    spec = importlib.util.spec_from_file_location("gen_docs", ROOT / "scripts" / "gen_docs.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["gen_docs"] = mod
    spec.loader.exec_module(mod)
    return mod


def test_generated_docs_are_current():
    gen = _gen()
    assert (DOCS / "API.md").read_text() == gen.render_api(), "run: python scripts/gen_docs.py"
    assert (DOCS / "POLICY.md").read_text() == gen.render_policy(), "run: python scripts/gen_docs.py"


def test_deployment_checksum_matches_the_contract():
    digest = hashlib.sha256((ROOT / "contracts" / "clearlane.py").read_bytes()).hexdigest()
    text = (DOCS / "DEPLOYMENT.md").read_text()
    m = re.search(r"SHA-256 of `contracts/clearlane.py`: `([0-9a-f]{64})`", text)
    assert m, "DEPLOYMENT.md has no checksum line"
    assert m.group(1) == digest, f"update the checksum in docs/DEPLOYMENT.md to {digest}"


def test_no_unfilled_placeholders():
    for path in [ROOT / "README.md", *DOCS.glob("*.md"), ROOT / "SECURITY.md", ROOT / "CHANGELOG.md"]:
        assert "@" + "DIRECT@" not in path.read_text() and "@" + "INTEG@" not in path.read_text() \
            and "@" + "SHA256@" not in path.read_text(), path.name


def test_tests_referenced_in_the_threat_model_exist():
    text = (DOCS / "THREAT_MODEL.md").read_text()
    refs = re.findall(r"`(test_[a-z_]+)::(test_[a-z0-9_]+)\*?`", text)
    assert refs, "no references found: the check would be vacuous"
    for module, prefix in refs:
        src = (ROOT / "tests" / "direct" / f"{module}.py").read_text()
        assert re.search(rf"^def {re.escape(prefix)}", src, re.M), f"{module}::{prefix}* does not exist"
    for module in set(re.findall(r"`(test_[a-z_]+)`", text)):
        assert (ROOT / "tests" / "direct" / f"{module}.py").exists(), module


def test_relative_links_resolve():
    files = [ROOT / "README.md", ROOT / "SECURITY.md", ROOT / "CONTRIBUTING.md", ROOT / "CHANGELOG.md", *DOCS.glob("*.md")]
    for path in files:
        for target in re.findall(r"\]\(([^)#\s]+)(?:#[^)]*)?\)", path.read_text()):
            if target.startswith(("http://", "https://", "mailto:")):
                continue
            assert (path.parent / target).resolve().exists(), f"{path.name}: broken link {target}"


def test_readme_mentions_every_doc():
    readme = (ROOT / "README.md").read_text()
    for name in ("ARCHITECTURE", "THREAT_MODEL", "API", "TESTING", "DEPLOYMENT", "MANUAL_RUNBOOK", "TEST_EVIDENCE"):
        assert f"docs/{name}.md" in readme, f"README does not link docs/{name}.md"
