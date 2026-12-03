import datetime

import pytest

from decksite.data import season
from decksite.database import db
from decksite.main import APP
from shared import dtutil
from shared.pd_exception import InvalidDataException


def test_get_season_id() -> None:
    # These tests check pretty old dates because the test db only has up to season 7.
    dt = dtutil.parse('2017-09-12 00:00:00', '%Y-%m-%d %H:%M:%S', dtutil.WOTC_TZ)
    assert season.get_season_id(dt) == 5
    dt = dtutil.parse('2016-11-01 00:00:00', '%Y-%m-%d %H:%M:%S', dtutil.WOTC_TZ)
    assert season.get_season_id(dt) == 2
    with pytest.raises(InvalidDataException):
        dt = dtutil.parse('1990-01-01 00:00:00', '%Y-%m-%d %H:%M:%S', dtutil.WOTC_TZ)
        season.get_season_id(dt)


def test_lookup_observes_a_changed_cutoff() -> None:
    cutoff = dtutil.parse('2017-09-12 00:00:00', '%Y-%m-%d %H:%M:%S', dtutil.WOTC_TZ)
    with APP.app_context():
        connection = db()
        connection.begin('test_season_cutoff')
        try:
            assert season.get_season_id(cutoff) == 5
            connection.execute("UPDATE season SET start_date = %s WHERE code = 'XLN'", [dtutil.dt2ts(cutoff)])
            assert season.get_season_id(cutoff - datetime.timedelta(milliseconds=100)) == 5
            assert season.get_season_id(cutoff) == 6
        finally:
            connection.rollback('test_season_cutoff')
