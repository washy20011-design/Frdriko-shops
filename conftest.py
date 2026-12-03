import pytest


@pytest.fixture(autouse=True)
def isolate_in_memory_rate_limits_between_tests():
    """Keep independent test cases from sharing process-global request buckets."""
    try:
        import app as store
    except ImportError:
        yield
        return
    store._rate_buckets.clear()
    yield
    store._rate_buckets.clear()
