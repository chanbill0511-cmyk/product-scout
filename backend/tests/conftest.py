"""Legacy functional suites explicitly act as the owner; boundary tests opt out.

This is only a FastAPI test dependency override, never a production auth bypass.
"""
from types import SimpleNamespace
import pytest


def pytest_configure(config):
    config.addinivalue_line('markers','owner_auth_boundary: exercise real owner authentication without the functional-suite override')


@pytest.fixture(autouse=True)
def explicit_functional_owner(request):
    if request.node.get_closest_marker('owner_auth_boundary'):
        yield
        return
    from app.main import app
    from app.api.v1.auth import require_owner
    async def functional_owner():
        return SimpleNamespace(id='isolated-functional-owner',email='owner@example.com',display_name='Functional owner',is_owner=True,is_active=True,token_version=0)
    sentinel=object()
    previous=app.dependency_overrides.get(require_owner,sentinel)
    app.dependency_overrides[require_owner]=functional_owner
    try:yield
    finally:
        if previous is sentinel:app.dependency_overrides.pop(require_owner,None)
        else:app.dependency_overrides[require_owner]=previous
