"""The protected introduction ends at confirmed handset playback, not generation."""
import asyncio
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from src.config import OpenAIRealtimeProviderConfig
from src.providers.openai_realtime import OpenAIRealtimeProvider


def provider_for(**overrides):
    values = dict(api_key='test', api_version='ga', greeting='Operator Zero. May I help you?',
                  greeting_protected_prefix='Operator Zero.', greeting_interruptible=False)
    values.update(overrides)
    p = OpenAIRealtimeProvider(OpenAIRealtimeProviderConfig(**values), on_event=AsyncMock())
    p._call_id = 'split-greeting'
    p.websocket = SimpleNamespace(state=SimpleNamespace(name='OPEN'), close=AsyncMock())
    p._send_json = AsyncMock()
    p._cancel_response = AsyncMock()
    return p


async def start(p):
    await p._send_session_update()
    await p._send_explicit_greeting()
    await p._handle_event({'type':'response.created','response':{'id':'prefix'}})
    p._audio_seen_response_ids.add('prefix')


async def done(p, status='completed'):
    await p._handle_event({'type':'response.done','response':{'id':'prefix','status':status}})


async def drain(p, success=True):
    await p.release_greeting_transport_guard()
    await p.on_greeting_playback_finished(drained=success)


async def cleanup(p):
    if p._greeting_vad_task:
        p._greeting_vad_task.cancel()
        await asyncio.gather(p._greeting_vad_task, return_exceptions=True)


def creates(p):
    return [c.args[0] for c in p._send_json.await_args_list if c.args[0]['type']=='response.create']


@pytest.mark.asyncio
@pytest.mark.parametrize('drain_first', [False, True])
async def test_suffix_waits_for_successful_generation_and_confirmed_playback(drain_first):
    p=provider_for()
    try:
        await start(p)
        messages=[c.args[0] for c in p._send_json.await_args_list]
        for msg in messages[:2]:
            td=msg['session']['audio']['input']['turn_detection']
            assert td['interrupt_response'] is False and td['create_response'] is False
        assert '"Operator Zero."' in creates(p)[0]['response']['instructions']
        assert 'May I help you?' not in creates(p)[0]['response']['instructions']
        await p._handle_event({'type':'input_audio_buffer.speech_started'})
        p._cancel_response.assert_not_awaited()
        # This case tests no-caller continuation; early-caller behavior below.
        p._greeting_caller_spoke=False
        if drain_first:
            await drain(p)
        else:
            await done(p)
        assert len(creates(p)) == 1
        if drain_first:
            await done(p)
        else:
            await drain(p)
        assert len(creates(p)) == 2
        assert '"May I help you?"' in creates(p)[1]['response']['instructions']
        assert creates(p)[1]['response']['tools'] == []
        await drain(p)
        assert len(creates(p)) == 2
        await p._handle_event({'type':'response.created','response':{
            'id':'suffix', 'metadata':{'greeting_continuation':'true'}}})
        p._response_audio_start_time=time.time()
        p.on_event.reset_mock()
        await p._handle_event({'type':'input_audio_buffer.speech_started'})
        p._cancel_response.assert_awaited_once_with('suffix')
        assert any(c.args[0]['type']=='ProviderBargeIn' for c in p.on_event.await_args_list)
    finally:
        await cleanup(p)


@pytest.mark.asyncio
async def test_suffix_buffered_after_generation_is_interruptible():
    p=provider_for()
    try:
        await start(p); await done(p); await drain(p)
        await p._handle_event({'type':'response.created','response':{'id':'suffix','metadata':{'greeting_continuation':'true'}}})
        await p._handle_event({'type':'response.done','response':{'id':'suffix','status':'completed'}})
        p._outbuf.extend(b'suffix-tail')
        p.on_event.reset_mock()
        await p._handle_event({'type':'input_audio_buffer.speech_started'})
        assert p._outbuf == b''
        assert any(c.args[0]['type']=='ProviderBargeIn' for c in p.on_event.await_args_list)
    finally:
        await cleanup(p)


@pytest.mark.asyncio
@pytest.mark.parametrize('commit_after_drain', [False, True])
async def test_early_request_is_preserved_and_gets_one_reply_instead_of_suffix(commit_after_drain):
    p=provider_for()
    try:
        await start(p)
        await p._handle_event({'type':'input_audio_buffer.speech_started'})
        await p._handle_event({'type':'input_audio_buffer.speech_stopped'})
        if not commit_after_drain:
            await p._handle_event({'type':'input_audio_buffer.committed'})
        await done(p)
        p._pending_audio_provider_rate.extend(b'caller-request')
        await drain(p)
        assert p._pending_audio_provider_rate == b'caller-request'
        if commit_after_drain:
            await p._handle_event({'type':'input_audio_buffer.committed'})
        assert len(creates(p)) == 2
        assert 'greeting_continuation' not in creates(p)[1]['response'].get('metadata',{})
        assert not any(c.args[0]['type']=='input_audio_buffer.clear' for c in p._send_json.await_args_list)
        await p._handle_event({'type':'input_audio_buffer.committed'})
        assert len(creates(p)) == 2
    finally:
        await cleanup(p)


@pytest.mark.asyncio
async def test_speech_spanning_prefix_boundary_waits_for_normal_vad():
    p=provider_for()
    try:
        await start(p)
        await p._handle_event({'type':'input_audio_buffer.speech_started'})
        await done(p); await drain(p)
        assert len(creates(p)) == 1
        assert p._greeting_suffix == ''
        await p._handle_event({'type':'input_audio_buffer.speech_stopped'})
        await p._handle_event({'type':'input_audio_buffer.committed'})
        assert len(creates(p)) == 1  # Server VAD owns this turn.
    finally:
        await cleanup(p)


@pytest.mark.asyncio
@pytest.mark.parametrize('failure', ['no_audio','cancelled','failed','drain_timeout','closed'])
async def test_failed_prefix_never_speaks_suffix(failure):
    p=provider_for()
    try:
        await start(p)
        if failure == 'no_audio':
            p._audio_seen_response_ids.clear()
        if failure == 'closed':
            p._closing=True
        await done(p, failure if failure in ('cancelled','failed') else 'completed')
        await drain(p, failure != 'drain_timeout')
        assert len(creates(p)) == 1
        if failure != 'closed':
            td=[c.args[0]['session']['audio']['input']['turn_detection'] for c in p._send_json.await_args_list if c.args[0]['type']=='session.update'][-1]
            assert td['create_response'] is True and td['interrupt_response'] is True
    finally:
        await cleanup(p)


@pytest.mark.parametrize('overrides', [
    {'greeting_protected_prefix':None}, {'greeting_protected_prefix':'Other'},
    {'greeting_interruptible':True}, {'api_version':'beta'},
    {'greeting':'Operator Zero.'}, {'greeting':''},
])
def test_no_split_unless_explicitly_configured_and_supported(overrides):
    p=provider_for(**overrides)
    assert p._split_greeting() == ((p.config.greeting or '').strip(), '')


@pytest.mark.asyncio
@pytest.mark.parametrize('drained', [False, True])
async def test_engine_reports_playback_outcome_after_clearing_gate(drained):
    from src.engine import Engine
    engine=Engine.__new__(Engine)
    engine._wait_for_call_audio_drain=AsyncMock(return_value=drained)
    engine._terminal_transport_quiet_sec=Mock(return_value=.1)
    engine._provider_output_drain_tasks={'call':asyncio.current_task()}
    engine._agent_output_active_calls={'call'}
    engine.session_store=SimpleNamespace(get_by_call_id=AsyncMock(return_value=SimpleNamespace(cleanup_in_progress=False)))
    engine._clear_tts_gating_after_provider_drain=AsyncMock()
    async def finished(**kw):
        engine._clear_tts_gating_after_provider_drain.assert_awaited_once()
        assert kw == {'drained':drained}
    provider=SimpleNamespace(on_greeting_playback_finished=AsyncMock(side_effect=finished))
    engine._call_providers={'call':provider}
    await engine._finish_provider_output_after_drain('call',reset_timer=False,preserve_policy_state=True,clear_tts_gating_after_drain=True)
    provider.on_greeting_playback_finished.assert_awaited_once_with(drained=drained)


def test_provider_override_copies_prefix_and_clears_it_for_other_agents():
    from src.engine import Engine
    engine=Engine.__new__(Engine)
    p=provider_for()
    session=SimpleNamespace(call_id='test',transport_profile=None,provider_overrides={
        'greeting':'Operator Zero. May I help you?', 'greeting_protected_prefix':'Operator Zero.',
        'greeting_interruptible':False,
    })
    engine._apply_provider_overrides(p,session)
    assert p._split_greeting() == ('Operator Zero.','May I help you?')
    session.provider_overrides={'greeting':'Hello? How can I help you today?'}
    engine._apply_provider_overrides(p,session)
    assert p.config.greeting_protected_prefix is None
    assert p._split_greeting() == ('Hello? How can I help you today?','')


@pytest.mark.asyncio
async def test_shutdown_drops_unsent_remainder():
    p=provider_for()
    await start(p)
    await p.stop_session()
    assert not p._greeting_suffix
    await p.on_greeting_playback_finished(drained=True)
    assert len(creates(p)) == 1
    assert not p._background_tasks


@pytest.mark.asyncio
async def test_session_update_after_prefix_restores_automatic_responses():
    p=provider_for()
    p._greeting_completed=True
    await p._send_session_update()
    td=p._send_json.await_args.args[0]['session']['audio']['input']['turn_detection']
    assert td['create_response'] is True and td['interrupt_response'] is True


@pytest.mark.asyncio
async def test_speech_during_vad_restore_suppresses_remainder():
    p=provider_for()
    try:
        await start(p); await done(p)
        async def speech_during_restore():
            await p._handle_event({'type':'input_audio_buffer.speech_started'})
        p._re_enable_vad=AsyncMock(side_effect=speech_during_restore)
        await drain(p)
        assert len(creates(p)) == 1
        assert not p._greeting_suffix
    finally:
        await cleanup(p)
