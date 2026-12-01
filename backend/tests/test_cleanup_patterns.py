"""The cleanup script must only ever match test users."""

import importlib.util
from pathlib import Path

import pytest

_spec = importlib.util.spec_from_file_location(
    "cleanup", Path(__file__).resolve().parent.parent / "scripts" / "cleanup_test_data.py")
cleanup = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cleanup)  # type: ignore[union-attr]


@pytest.mark.parametrize("name", [
    "E2E-Asha-123456", "E2E-Ravi-987654", "Asha 066039", "Ravi 123456", "try_catalog script",
    "try_negotiation seller (live)", "try_negotiation seller (fake)", "buyer n0", "buyer n2", "Live Test",
])
def test_matches_test_users(name: str) -> None:
    assert cleanup.is_test_name(name, cleanup.TEST_NAME_PATTERNS)


@pytest.mark.parametrize("name", [
    "Asha Devi", "Asha", "Ravi 12345", "Harpreet Kaur", "buyer", "My E2E-shop", "e2e-asha", "Live Testing",
])
def test_never_matches_real_users(name: str) -> None:
    assert not cleanup.is_test_name(name, cleanup.TEST_NAME_PATTERNS)


def test_storage_path_from_public_url() -> None:
    url = "https://abc.supabase.co/storage/v1/object/public/product-images/9f1c.jpg"
    assert cleanup.storage_path(url) == "9f1c.jpg"
    assert cleanup.storage_path("https://elsewhere/x.jpg") is None
    assert cleanup.storage_path(None) is None
