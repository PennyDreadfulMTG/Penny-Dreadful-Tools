import datetime
from typing import NamedTuple, cast

from flask import g, has_request_context

from decksite.data import preaggregation, query
from decksite.database import db
from shared import dtutil
from shared.database import sqlescape
from shared.decorators import empty_dict, retry_after_calling
from shared.pd_exception import InvalidDataException


class Season(NamedTuple):
    id: int
    start_date: datetime.datetime

def get_season_id(dt: datetime.datetime) -> int:
    return _season_at(dt).id

def _season_at(dt: datetime.datetime) -> Season:
    rows = db().select(
        'SELECT id, start_date FROM season WHERE start_date <= %s ORDER BY start_date DESC LIMIT 1',
        [dtutil.dt2ts(dt.replace(microsecond=0))],
    )
    if not rows:
        raise InvalidDataException(f"Can't get a season from {dt} because it is before PD began")
    row = rows[0]
    return Season(cast(int, row['id']), dtutil.ts2dt(cast(int, row['start_date'])))

def current_season() -> Season:
    if not has_request_context():  # type: ignore[no-untyped-call]
        return _season_at(dtutil.now())
    if 'current_decksite_season' not in g:
        g.current_decksite_season = _season_at(dtutil.now())
    return cast(Season, g.current_decksite_season)

def next_season_start() -> datetime.datetime | None:
    start_date = db().value(
        'SELECT MIN(start_date) FROM season WHERE start_date > %s',
        [dtutil.dt2ts(current_season().start_date)],
    )
    return dtutil.ts2dt(start_date) if start_date is not None else None

def preaggregate() -> None:
    preaggregate_season_stats()

# All of this takes about 8s so let's not do it on user time. Split into multiple queries because it's much faster.
def preaggregate_season_stats() -> None:
    sql = f"""
        SELECT
            season.season_id,
            season_info.start_date,
            season_info.end_date,
            COUNT(DISTINCT d.id) AS num_decks,
            COUNT(DISTINCT (CASE WHEN ct.name = 'League' THEN d.id ELSE NULL END)) AS num_league_decks,
            COUNT(DISTINCT d.person_id) AS num_people,
            COUNT(DISTINCT c.id) AS num_competitions,
            COUNT(DISTINCT d.archetype_id) AS num_archetypes
        FROM
            deck AS d
        INNER JOIN
            deck_match AS dm ON d.id = dm.deck_id
        {query.competition_join()}
        {query.season_join()}
        LEFT JOIN
        (
            SELECT
                `start`.id,
                `start`.code,
                `start`.start_date AS start_date,
                `end`.start_date AS end_date
            FROM
                season AS `start`
            LEFT JOIN
                season AS `end` ON `end`.id = `start`.id + 1
        ) AS season_info ON season_info.id = season.season_id
        GROUP BY
            season.season_id;
    """
    rs = db().select(sql)
    stats = {r['season_id']: r for r in rs}
    sql = f"""
        SELECT
            season.season_id,
            COUNT(DISTINCT dm.match_id) AS num_matches
        FROM
            deck_match AS dm
        INNER JOIN
            deck AS d ON dm.deck_id = d.id
        {query.season_join()}
        GROUP BY
            season.season_id
    """
    rs = db().select(sql)
    for r in rs:
        stats.get(r['season_id'], {}).update(r)
    sql = f"""
        SELECT
            season.season_id,
            COUNT(DISTINCT dc.card) AS num_cards
        FROM
            deck_card AS dc
        INNER JOIN
            deck AS d ON dc.deck_id = d.id
        {query.season_join()}
        GROUP BY
            season.season_id
    """
    rs = db().select(sql)
    for r in rs:
        stats.get(r['season_id'], {}).update(r)
    table = '_season_stats'
    columns = ['season_id', 'start_date', 'end_date', 'num_decks', 'num_league_decks', 'num_people', 'num_competitions', 'num_archetypes', 'num_matches', 'num_cards']
    values = []
    for season in stats.values():
        values.append('(' + ', '.join(str(sqlescape(season[k])) for k in columns) + ')')
    sql = f"""
        CREATE TABLE IF NOT EXISTS _new{table} (
            season_id INT NOT NULL,
            start_date INT NOT NULL,
            end_date INT,
            num_decks INT NOT NULL,
            num_league_decks INT NOT NULL,
            num_people INT NOT NULL,
            num_competitions INT NOT NULL,
            num_archetypes INT NOT NULL,
            num_matches INT NOT NULL,
            num_cards INT NOT NULL,
            PRIMARY KEY (season_id),
            FOREIGN KEY (season_id) REFERENCES season (id) ON UPDATE CASCADE ON DELETE CASCADE
        );
    """
    preaggregation.preaggregate(table, sql)
    values_s = ', '.join(values)
    db().execute(f'INSERT INTO {table} VALUES {values_s}')

@retry_after_calling(preaggregate_season_stats, fallback=empty_dict)
def season_stats() -> dict[int, dict[str, int | datetime.datetime]]:
    sql = """
        SELECT
            season_id,
            start_date,
            end_date,
            DATEDIFF(IFNULL(FROM_UNIXTIME(end_date), NOW()), FROM_UNIXTIME(start_date)) AS length_in_days,
            num_decks,
            num_league_decks,
            num_people,
            num_competitions,
            num_archetypes,
            num_matches,
            num_cards
        FROM
            _season_stats
    """
    stats = {r['season_id']: r for r in db().select(sql)}
    for season in stats.values():
        season['start_date'] = dtutil.ts2dt(season['start_date'])
        season['end_date'] = dtutil.ts2dt(season['end_date']) if season['end_date'] else None
    return stats
