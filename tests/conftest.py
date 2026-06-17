"""
conftest.py — pytest fixtures for test isolation.

Each test module patches storage.DB_PATH at collection time.
This conftest ensures that when test_storage_deep.py's tests run,
they use their own DB and do not pollute test_web_api.py's DB.
"""

import pytest
import storage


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
