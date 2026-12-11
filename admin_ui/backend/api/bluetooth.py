"""Authenticated proxy to the host's opt-in Bluetooth management service."""
import os
import httpx
from fastapi import APIRouter, Depends, HTTPException, Response, Request
from typing import Annotated
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from auth import get_current_user

router = APIRouter(prefix='/bluetooth', dependencies=[Depends(get_current_user)])
assets = APIRouter(prefix='/bluetooth')
ACTIONS = frozenset(('pin', 'pair', 'select', 'remove', 'retry', 'cancel', 'ring', 'test-ring', 'roles'))


async def host_request(method, path, body=None):
    socket = os.getenv('BTG_SOCKET', '/run/bt-sip-gateway/control.sock')
    try:
        async with httpx.AsyncClient(transport=httpx.AsyncHTTPTransport(uds=socket), timeout=60) as client:
            result = await client.request(method, 'http://localhost'+path, json=body)
    except httpx.HTTPError:
        raise HTTPException(503, 'Bluetooth phone service is unavailable.') from None
    if result.status_code >= 400:
        try:
            detail = result.json().get('error', 'Bluetooth operation failed.')
        except ValueError:
            detail = 'Bluetooth operation failed.'
        raise HTTPException(result.status_code, detail)
    return result


@assets.get('/panel.js')
@assets.get('/panel.css')
async def panel_asset(request: Request):
    # These two fixed assets contain no settings or identities. No arbitrary path
    # or host can be forwarded through this public route.
    name = request.url.path.rsplit('/', 1)[1]
    result = await host_request('GET', '/'+name)
    return Response(result.content, media_type='text/javascript' if name.endswith('.js') else 'text/css', headers={'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff'})


@router.get('/status')
async def status(response: Response):
    response.headers['Cache-Control'] = 'no-store'
    return (await host_request('GET', '/status')).json()


Address = Annotated[str, Field(pattern=r'^(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}$')]


@assets.get('/manual.pdf')
async def manual():
    result = await host_request('GET', '/manual.pdf')
    return Response(result.content, media_type='application/pdf')


class Action(BaseModel):
    model_config = ConfigDict(extra='forbid')
    pin: str | None = Field(default=None, pattern=r'^[0-9]{6,16}$')
    enabled: StrictBool | None = None
    address: Address | None = None
    primary: Address | None = None
    alternate: Address | None = None
    selected: Address | None = None
    ring: int | None = Field(default=None, strict=True, ge=0, le=3)


@router.post('/action/{action}')
async def perform(action: str, body: Action, response: Response):
    response.headers['Cache-Control'] = 'no-store'
    if action not in ACTIONS:
        raise HTTPException(404, 'Unknown Bluetooth action')
    data = body.model_dump(exclude_unset=True)
    required = {'ring': {'address', 'ring'}, 'roles': {'primary', 'alternate', 'selected'}, 'test-ring': {'address'}, 'pin': {'pin', 'enabled'}, 'select': {'address'}, 'remove': {'address'}, 'pair': set(), 'retry': set(), 'cancel': set()}[action]
    if set(data) != required or (action != 'roles' and None in data.values()):
        raise HTTPException(400, 'Invalid Bluetooth action fields')
    return (await host_request('POST', '/action/'+action, data)).json()
