import datetime
from collections.abc import Callable, Coroutine
from typing import Any

import pytest

from maintenance import post_rotation
from shared.pd_exception import InvalidDataException


class EventLoop:
    def run_until_complete(self, coroutine: Coroutine[Any, Any, None]) -> None:
        coroutine.close()


@pytest.mark.parametrize('synced', [True, False])
def test_post_rotation_checks_season_before_reopening_league(monkeypatch: pytest.MonkeyPatch, synced: bool) -> None:
    calls: list[str | post_rotation.league.Status] = []
    now = datetime.datetime(2026, 11, 20, 8, tzinfo=datetime.UTC)

    def record(name: str) -> Callable[[], None]:
        return lambda: calls.append(name)

    async def noop_async() -> None:
        pass

    monkeypatch.setattr(post_rotation.asyncio, 'get_event_loop', EventLoop)
    monkeypatch.setattr(post_rotation.league, 'set_status', lambda status: calls.append(status))
    monkeypatch.setattr(post_rotation.league, 'active_league', lambda: type('League', (), {'end_date': now + datetime.timedelta(days=2)})())
    monkeypatch.setattr(post_rotation.multiverse, 'init', lambda: None)
    monkeypatch.setattr(post_rotation.multiverse, 'set_legal_cards_async', noop_async)
    monkeypatch.setattr(post_rotation.multiverse, 'update_pd_legality_async', noop_async)
    monkeypatch.setattr(post_rotation.insert_seasons, 'run', record('insert seasons'))
    start = now if synced else now - datetime.timedelta(days=7)
    monkeypatch.setattr(post_rotation.season, 'current_season', lambda: post_rotation.season.Season(44, start))
    monkeypatch.setattr(post_rotation.seasons, 'current_season_num', lambda: 44)
    monkeypatch.setattr(post_rotation.seasons, 'last_rotation', lambda: now)
    monkeypatch.setattr(post_rotation.multiverse, 'rebuild_cache', record('rebuild card cache'))
    monkeypatch.setattr(post_rotation.playability, 'preaggregate_legal_cards', record('populate legal cards'))
    monkeypatch.setattr(post_rotation.dtutil, 'now', lambda: now)
    monkeypatch.setattr(post_rotation.redis, 'REDIS', None)

    expected: list[str | post_rotation.league.Status] = [post_rotation.league.Status.CLOSED, 'insert seasons']
    if synced:
        post_rotation.ad_hoc()
        expected.extend(['rebuild card cache', 'populate legal cards', post_rotation.league.Status.OPEN])
    else:
        with pytest.raises(InvalidDataException, match='Cannot reopen the league'):
            post_rotation.ad_hoc()
    assert calls == expected
