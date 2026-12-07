import pytest
from conftest import *


def test_revert_reason_check_really_inspects_the_message(raw):
    """Guard for the harness itself: a revert for the WRONG reason must fail the test."""
    receipt = raw.tx(raw.alice, "register_payment", [raw.carol.address, "x"], value=10, ok=False)
    text = revert_text(receipt)
    if text is None:
        pytest.skip("this node does not expose revert text; `why=` checks are inactive")
    assert "payer identity not registered" in text
    with pytest.raises(AssertionError):
        raw.tx(raw.alice, "register_payment", [raw.carol.address, "x"], value=10, ok=False, why="something else entirely")
