"""
Shared test fixtures.
"""

import os

import pytest
from httpx import ASGITransport, AsyncClient

# Force development settings for all tests
os.environ["APP_ENV"] = "development"
os.environ["SECRET_KEY"] = "test-secret-key-for-testing-only"
os.environ["DATABASE_URL"] = "sqlite:///./test.db"


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def transport():
    from app.main import app
    from app.database import Base, get_db
    from app.config import settings

    # Use in-memory SQLite for tests
    settings.DATABASE_URL = "sqlite:///:memory:"

    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    test_engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=test_engine)

    # Patch the app's dependency
    def override_get_db():
        SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=test_engine)
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    yield ASGITransport(app=app)
    app.dependency_overrides.clear()


@pytest.fixture
async def client(transport):
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac
