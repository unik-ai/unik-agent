import pytest


@pytest.fixture
def anyio_backend() -> str:
    """Async tests run on asyncio only: it is the loop the stdio server uses."""
    return "asyncio"
