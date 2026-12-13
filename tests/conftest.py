"""
Shared test fixtures.
"""

import os
import tempfile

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
def test_db_path():
    """Path to a temp-file SQLite DB shared by tests that need raw DB access
    (in-memory DB would create a new DB per connection)."""
    fd, db_path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    try:
        yield db_path
    finally:
        try:
            os.unlink(db_path)
        except (FileNotFoundError, PermissionError):
            pass


@pytest.fixture
def transport(test_db_path):
    from app.main import app
    from app.database import Base, get_db
    from app.config import settings

    # Use a temp-file SQLite so multiple connections from different threads
    # see the same data (in-memory DB would create a new DB per connection).
    db_path = test_db_path
    db_url = f"sqlite:///{db_path}"
    settings.DATABASE_URL = db_url

    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    test_engine = create_engine(db_url, connect_args={"check_same_thread": False})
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
    try:
        yield ASGITransport(app=app)
    finally:
        test_engine.dispose()
        app.dependency_overrides.clear()


@pytest.fixture
async def client(transport):
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac


@pytest.fixture
def user_a():
    return {
        "username": "alice",
        "email": "alice@example.com",
        "password": "testpassword123",
    }


@pytest.fixture
def user_b():
    return {
        "username": "bob",
        "email": "bob@example.com",
        "password": "testpassword456",
    }


@pytest.fixture
async def token_a(client, user_a):
    await client.post("/auth/register", json=user_a)
    resp = await client.post("/auth/login", json={"username": "alice", "password": "testpassword123"})
    return resp.json()["access_token"]


@pytest.fixture
async def token_b(client, user_a, user_b):
    await client.post("/auth/register", json=user_b)
    resp = await client.post("/auth/login", json={"username": "bob", "password": "testpassword456"})
    return resp.json()["access_token"]
