import asyncio

from decksite import league
from decksite.data import playability, season
from magic import multiverse, seasons
from shared import dtutil
from shared import redis_wrapper as redis
from shared.pd_exception import InvalidDataException

from . import insert_seasons


def ad_hoc() -> None:
    try:
        event_loop = asyncio.get_event_loop()
    except RuntimeError:
        event_loop = asyncio.new_event_loop()
        asyncio.set_event_loop(event_loop)

    league.set_status(league.Status.CLOSED)
    multiverse.init()  # New Cards?
    event_loop.run_until_complete(multiverse.set_legal_cards_async())  # PD current list
    event_loop.run_until_complete(multiverse.update_pd_legality_async())  # PD previous lists
    insert_seasons.run()  # Make sure Season table is up to date
    current = season.current_season()
    scheduled_id = seasons.current_season_num()
    scheduled_start = seasons.last_rotation()
    if (current.id, current.start_date) != (scheduled_id, scheduled_start):
        raise InvalidDataException(
            f'Cannot reopen the league: database season {current.id} starts at {current.start_date}, '
            f'but the rotation schedule has season {scheduled_id} starting at {scheduled_start}.'
        )
    multiverse.rebuild_cache()
    playability.preaggregate_legal_cards()  # Make unplayed cards available on /rotation/changes immediately.
    if redis.REDIS:  # Clear the redis cache
        redis.REDIS.flushdb()
    league_end = league.active_league().end_date
    diff = league_end - dtutil.now()
    if diff.days > 0:  # If this is happening after midnight, we should open the new league.
        league.set_status(league.Status.OPEN)
    print('Open the gates here')
    if redis.REDIS:  # Clear the redis cache
        redis.REDIS.flushdb()
