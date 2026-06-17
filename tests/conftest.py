"""
conftest.py — pytest fixtures for test isolation.

Each test module patches storage.DB_PATH at collection time.
This conftest ensures that when test_storage_deep.py's tests run,
they use their own DB and do not pollute test_web_api.py's DB.
"""

import pytest
import storage


def pytest_collection_finish(session):
    """After all modules are collected, restore storage.DB_PATH.

    Problem: both test_storage_deep.py and test_web_api.py patch
    storage.DB_PATH at module-import (collection) time. Since
    test_web_api.py is collected last (alphabetical order), its
    DB_PATH wins. When test_storage_deep.py's tests then run they
    write to test_web_api.py's database and corrupt it.

    Fix: record the final DB_PATH set by test_web_api (the "owner")
    and give each module its own snapshot via a per-file fixture.
    """
    pass


# Per-test-module DB_PATH isolation.
# Each test module records its intended DB_PATH in this registry
# (keyed by module name) so the fixture can restore it.
_module_db_paths: dict = {}


def pytest_itemcollected(item):
    """Record the DB_PATH active when each test item was collected."""
    module = item.module.__name__
    if module not in _module_db_paths:
        _module_db_paths[module] = storage.DB_PATH


@pytest.fixture(autouse=True)
def _isolate_storage_db(request):
    """Restore storage.DB_PATH to the value the test's module intended."""
    module = request.module.__name__
    intended_path = _module_db_paths.get(module)
    if intended_path is not None:
        storage.DB_PATH = intended_path
    yield
    # No teardown needed — next fixture call will set the right path.
