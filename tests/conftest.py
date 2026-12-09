"""Shared fixtures. anyio (already installed via FastAPI) runs the async tests,
so the SSE transport can be exercised on a real loop without a new dependency.
"""

import pytest


@pytest.fixture
def anyio_backend():
    return "asyncio"
