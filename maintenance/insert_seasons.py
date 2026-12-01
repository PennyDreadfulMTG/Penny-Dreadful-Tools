from decksite.database import db
from magic import seasons
from shared import dtutil
from shared.pd_exception import DoesNotExistException

DAILY = True

def run() -> None:
    connection = db()
    now = dtutil.now()
    now_ts = dtutil.dt2ts(now)
    existing = {row['number']: row['start_date'] for row in connection.select('SELECT `number`, start_date FROM season')}
    for number, setcode in enumerate(seasons.SEASONS, start=1):
        stored_start = existing.get(number)
        # Published cutoffs have decks assigned to them and require an explicit data repair.
        if stored_start is not None and stored_start <= now_ts:
            continue
        try:
            info = seasons.get_set_info(setcode)
        except DoesNotExistException as e:
            print(f'Unable to find rotation data for {setcode}: {e}')
            continue
        season_start = dtutil.dt2ts(info.enter_date_dt + seasons.rotation_offset(info.code))
        if number not in existing and info.enter_date_dt <= now:
            print(f'Inserting {setcode} into season table.')
            connection.execute('INSERT INTO season (`number`, code, start_date) VALUES (%s, %s, %s)', [number, setcode, season_start])
        elif number in existing and season_start != stored_start:
            print(f'Updating the scheduled start for {setcode}.')
            connection.execute(
                '''
                UPDATE season
                SET start_date = %s
                WHERE `number` = %s AND start_date <=> %s
                    AND (start_date IS NULL OR start_date > UNIX_TIMESTAMP())
                ''',
                [season_start, number, stored_start],
            )
