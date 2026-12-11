import sys
from pathlib import Path
from unittest.mock import AsyncMock
import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from api import bluetooth
from auth import get_current_user

@pytest.fixture
def setup(monkeypatch):
    app=FastAPI();app.include_router(bluetooth.router,prefix='/api');app.include_router(bluetooth.assets,prefix='/api')
    host=AsyncMock(return_value=httpx.Response(200,json={'configured':False}))
    monkeypatch.setattr(bluetooth,'host_request',host)
    return app,TestClient(app),host

def test_authentication_required_before_forwarding(setup):
    app,client,host=setup
    for path,body in [('/api/bluetooth/status',None),('/api/bluetooth/action/pin',{'pin':'001234','enabled':True})]:
        response=client.get(path) if body is None else client.post(path,json=body)
        assert response.status_code==401
    host.assert_not_called()

def test_fixed_public_assets_do_not_expose_status(setup):
    app,client,host=setup
    assert client.get('/api/bluetooth/panel.js').status_code==200
    host.assert_awaited_once_with('GET','/panel.js')
    assert client.get('/api/bluetooth/anything').status_code==404

def test_authenticated_status_and_validated_actions(setup):
    app,client,host=setup;app.dependency_overrides[get_current_user]=lambda: {'username':'test'}
    result=client.get('/api/bluetooth/status')
    assert result.status_code==200 and result.headers['cache-control']=='no-store'
    host.reset_mock()
    for path,data in [('shell',{}),('select',{}),('remove',{'address':'bad'}),('pin',{'pin':'123','enabled':True}),('retry',{'pin':'001234'})]:
        assert client.post('/api/bluetooth/action/'+path,json=data).status_code in (400,404,422)
    host.assert_not_called()
    assert client.post('/api/bluetooth/action/pin',json={'pin':'001234','enabled':False}).status_code==200
    host.assert_awaited_once_with('POST','/action/pin',{'pin':'001234','enabled':False})

@pytest.mark.asyncio
async def test_unavailable_socket_has_no_host_details(monkeypatch):
    monkeypatch.setenv('BTG_SOCKET','/nonexistent/private/control.sock')
    with pytest.raises(bluetooth.HTTPException) as error:
        await bluetooth.host_request('GET','/status')
    assert error.value.status_code==503
    assert '/nonexistent' not in error.value.detail


def test_pair_window_requires_login_and_empty_body(setup):
    app,client,host=setup
    assert client.post('/api/bluetooth/action/pair',json={}).status_code==401
    host.assert_not_called()
    app.dependency_overrides[get_current_user]=lambda: {'username':'test'}
    assert client.post('/api/bluetooth/action/pair',json={'address':'11:22:33:44:55:66'}).status_code==400
    host.assert_not_called()
    assert client.post('/api/bluetooth/action/pair',json={}).status_code==200
    host.assert_awaited_once_with('POST','/action/pair',{})


def test_multi_phone_actions_require_login_and_preserve_empty_roles(setup):
    app, client, host = setup
    address = '02:00:00:00:00:01'
    roles = {'primary': None, 'alternate': address, 'selected': address}
    for action, data in [('roles', roles), ('ring', {'address': address, 'ring': 3}),
                         ('test-ring', {'address': address})]:
        assert client.post('/api/bluetooth/action/' + action, json=data).status_code == 401
    host.assert_not_called()
    app.dependency_overrides[get_current_user] = lambda: {'username': 'test'}
    for action, data in [('roles', roles), ('ring', {'address': address, 'ring': 3}),
                         ('test-ring', {'address': address})]:
        assert client.post('/api/bluetooth/action/' + action, json=data).status_code == 200
        host.assert_awaited_with('POST', '/action/' + action, data)
    host.reset_mock()
    for action, data in [('roles', {'primary': address}), ('ring', {'address': address, 'ring': True}),
                         ('test-ring', {'address': None})]:
        assert client.post('/api/bluetooth/action/' + action, json=data).status_code in (400, 422)
    host.assert_not_called()
