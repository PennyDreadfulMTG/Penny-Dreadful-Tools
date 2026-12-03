import datetime
from unittest.mock import Mock

import pytest

from maintenance import insert_seasons
from shared import dtutil


@pytest.mark.parametrize('days_until_rotation', [-1, 5])
def test_reschedules_unstarted_season(monkeypatch: pytest.MonkeyPatch, days_until_rotation: int) -> None:
    now = datetime.datetime(2026, 11, 20, 8, tzinfo=datetime.UTC)
    stored = now + datetime.timedelta(days=2)
    revised = now + datetime.timedelta(days=days_until_rotation)
    connection = Mock()
    connection.select.return_value = [
        {'number': 1, 'start_date': dtutil.dt2ts(now - datetime.timedelta(days=90))},
        {'number': 2, 'start_date': dtutil.dt2ts(stored)},
    ]
    set_info = Mock(return_value=Mock(code='NEW', enter_date_dt=revised - datetime.timedelta(days=14)))
    monkeypatch.setattr(insert_seasons, 'db', lambda: connection)
    monkeypatch.setattr(insert_seasons.dtutil, 'now', lambda: now)
    monkeypatch.setattr(insert_seasons.seasons, 'SEASONS', ['OLD', 'NEW'])
    monkeypatch.setattr(insert_seasons.seasons, 'get_set_info', set_info)
    monkeypatch.setattr(insert_seasons.seasons, 'rotation_offset', lambda code: datetime.timedelta(days=14))

    insert_seasons.run()

    set_info.assert_called_once_with('NEW')
    connection.execute.assert_called_once()
    assert connection.execute.call_args.args[1] == [dtutil.dt2ts(revised), 2, dtutil.dt2ts(stored)]
