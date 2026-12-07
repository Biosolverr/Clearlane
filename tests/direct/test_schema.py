"""Guards for "Studio does not see the contract schema".

Studio asks GenVM for the contract schema (the SDK's own `__get_schema__`) and resolves the
runner named in the file header. Both are checked here, plus the AST lint (if genvm-lint is installed).
"""
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent.parent
CONTRACT = ROOT / "contracts" / "clearlane.py"
PINNED_RUNNER = "py-genlayer:kzybg95x1gn21dw72m7hyg0maaap04n4nx55j9yt6fkdqxtz6bz0"   # GenVM v0.4 runner (Studio v0.123)

PAYABLE = {"register_payment", "open_dispute"}
VIEWS = {"payment_info", "invoice_info", "identity_info", "screen_info", "dispute_info",
         "committed_of", "deposit_info", "watchlist_version", "totals", "policy_info", "required_deposit"}
WRITES = {"register_identity", "add_watchlist_entry", "deactivate_watchlist_entry", "create_invoice",
          "cancel_invoice", "register_payment", "screen_originator", "screen_beneficiary", "match",
          "settle", "claim_refund", "open_dispute", "submit_evidence", "decide", "force_deadlock",
          "rescreen", "update_policy", "propose_admin", "accept_admin"}


def test_header_layout_matches_genvm_v04_rules():
    """Cause of "Could not load contract schema": GenVM concatenates EVERY consecutive leading `#` line
    into the runner JSON, so the header must be exactly two lines followed by a blank line, and no
    comment may be glued under it."""
    lines = CONTRACT.read_text().splitlines()
    assert lines[0] == "# v0.4.0"
    assert lines[1] == '# { "Depends": "' + PINNED_RUNNER + '" }'
    assert lines[2] == "", "a blank line must follow the two header lines"
    leading = []
    for ln in lines:
        if not ln.startswith("#"):
            break
        leading.append(ln)
    assert len(leading) == 2, f"comments glued to the header: {leading[2:]}"
    assert json.loads(lines[1][2:]) == {"Depends": PINNED_RUNNER}
    assert "latest" not in lines[1]


def test_schema_exposes_every_public_method(raw):
    cls = sys.modules["_contract_clearlane"].ClearLane
    schema = json.loads(cls.__get_schema__())
    methods = schema["methods"]
    assert schema["ctor"]["params"] == []
    assert set(methods) == VIEWS | WRITES, set(methods) ^ (VIEWS | WRITES)
    for name in VIEWS:
        assert methods[name]["readonly"] is True, name
    for name in WRITES:
        assert methods[name]["readonly"] is False, name
    assert {n for n, m in methods.items() if m.get("payable", False)} == PAYABLE
    # Address-like parameters are plain strings: any UI/client encoding is accepted and normalised
    assert methods["register_payment"]["params"][0] == ["beneficiary", "string"]
    assert methods["identity_info"]["params"] == [["addr", "string"]]
    assert methods["screen_info"]["params"] == [["addr", "string"]]
    assert methods["propose_admin"]["params"] == [["new_admin", "string"]]


@pytest.mark.skipif(shutil.which("genvm-lint") is None,
                    reason='pip install --pre "genvm-linter==0.11.1rc2" to enable (needs GitHub for the SDK)')
def test_genvm_lint_check_passes():
    """Lint + SDK validation + schema, as the v0.4-aware linter does it (GENVM_VERSION=v0.6.0-rc17)."""
    r = subprocess.run(["genvm-lint", "check", str(CONTRACT), "--json"], capture_output=True, text=True)
    out = json.loads(r.stdout.strip().splitlines()[-1])
    assert out["ok"] is True, out
    assert out["validate"]["contract"] == "ClearLane"
    assert (out["validate"]["view_methods"], out["validate"]["write_methods"]) == (len(VIEWS), len(WRITES))
