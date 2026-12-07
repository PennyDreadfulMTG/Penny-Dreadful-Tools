import urllib.parse
from collections.abc import Mapping, Sequence

from anytree import PreOrderIter
from flask import g, session, url_for

from decksite.data import archetype
from decksite.data.archetype import Archetype
from decksite.data.models.person import Person
from decksite.data.season import current_season
from decksite.deck_type import DeckType
from magic import fetcher, oracle, seasons
from magic.colors import find_colors
from magic.models import Card, Deck
from shared import dtutil
from shared.container import Container
from shared.pd_exception import InvalidDataException
from shared_web import friendly_time
from shared_web.number import display_number

# Take 'raw' items from the database and decorate them for use and display.

def prepare_cards(cs: list[Card], tournament_only: bool = False, season_id: int | str | None = None) -> None:
    for c in cs:
        prepare_card(c, tournament_only, season_id)

def prepare_card(c: Card, tournament_only: bool = False, season_id: int | str | None = None) -> None:
    c.win_percent_display = display_number(c.get('win_percent'), format='#,##0.0')
    season_name = seasons.current_season_name()
    prepare_card_urls(c, tournament_only, season_id)
    c.card_img_class = 'two-faces' if c.layout in ['transform', 'meld', 'modal_dfc'] else ''
    c.pd_legal = c.legalities.get(season_name, False) and c.legalities[season_name] != 'Banned'
    c.legal_formats = {k for k, v in c.legalities.items() if v != 'Banned'}
    c.non_pd_legal_formats = {k for k, v in c.legalities.items() if 'Penny Dreadful' not in k and v != 'Banned'}
    c.has_legal_format = len(c.legal_formats) > 0
    c.legal_seasons = sorted(seasons.SEASONS.index(fmt.replace('Penny Dreadful ', '')) + 1 for fmt in c.legal_formats - c.non_pd_legal_formats)
    c.first_legal_this_season = c.legal_seasons and min(c.legal_seasons) == season_id
    set_legal_icons(c)
    if c.get('num_decks') is not None:
        c.show_record = c.get('wins') or c.get('losses') or c.get('draws')
    if c.get('rank') == 0:
        c.display_rank = 'NEW'
    elif not c.get('rank'):
        c.display_rank = '-'
    else:
        c.display_rank = str(c.rank)
    c.alternate_printed_names = [
        {
            'name': name,
            'url': url_for_card_name(name, tournament_only, season_id),
            'separator': '' if i == 0 else ', ',
        }
        for i, name in enumerate(oracle.official_alternate_names(c))
    ]
    c.has_alternate_printed_names = bool(c.alternate_printed_names)
    c.decklist_alternate_printed_names = [
        alternate
        for alternate in c.alternate_printed_names
        if (printing := oracle.preferred_printing_for_alternate_name(c, alternate['name'])) is not None
        and str(printing.set_code).lower() == oracle.OMENPATHS_SET_CODE
    ]

def prepare_card_urls(c: Card, tournament_only: bool = False, season_id: int | str | None = None) -> None:
    c.url = url_for_card(c, tournament_only, season_id)
    c.img_url = url_for_image(c.name, c.get('preferred_printing'), c.get('preferred_printing_system_id'))

def url_for_image(name: str, preferred_printing: str | None = None, preferred_printing_system_id: str | None = None, version: str | None = None) -> str:
    if g.get('url_cache') is None:
        g.url_cache = {}
    if g.url_cache.get('card_image') is None:
        g.url_cache['card_image'] = url_for('image', c='--cardname--')
    # Encode the name. Unencoded spaces are tolerated in an img src but make the URL invalid inside a
    # CSS url(), which is how /metagame draws its tiles.
    url = g.url_cache['card_image'].replace('--cardname--', urllib.parse.quote(name))
    query = {}
    if preferred_printing:
        query['printing'] = preferred_printing
    if preferred_printing_system_id:
        query['printing_id'] = preferred_printing_system_id
    if version:
        query['version'] = version
    if query:
        return f'{url}?{urllib.parse.urlencode(query)}'
    return url

def url_for_card(c: Card, tournament_only: bool = False, season_id: int | str | None = None) -> str:
    return url_for_card_name(c.name, tournament_only, season_id)

def url_for_card_name(name: str, tournament_only: bool = False, season_id: int | str | None = None) -> str:
    if g.get('url_cache') is None:
        g.url_cache = {}
    if g.url_cache.get('card_page') is None:
        if season_id is None or season_id == current_season().id:
            g.url_cache['card_page'] = url_for('.card', name='--cardname--', deck_type=DeckType.TOURNAMENT.value if tournament_only else None)
        else:
            g.url_cache['card_page'] = url_for('seasons.card', name='--cardname--', deck_type=DeckType.TOURNAMENT.value if tournament_only else None, season_id=season_id)
    return g.url_cache['card_page'].replace('--cardname--', urllib.parse.quote(name))

def prepare_decks(ds: list[Deck]) -> None:
    for d in ds:
        prepare_deck(d)

def prepare_deck(d: Deck) -> None:
    season_name = seasons.current_season_name()
    set_stars_and_top8(d)
    if d.get('colors') is not None:
        d.colors_safe = colors_html(d.colors, d.colored_symbols)
    if d.get('mtgo_username'):
        d.person_url = url_for('seasons.person', mtgo_username=d.mtgo_username, season_id=d.season_id)
    else:
        d.person_url = url_for('seasons.person', person_id=d.person_id, season_id=d.season_id)
    d.date_sort = dtutil.dt2ts(d.active_date)
    d.friendly_date = friendly_time.friendly_date(d.active_date)
    d.display_date = d.friendly_date.display  # API compatibility.
    d.show_record = d.wins or d.losses or d.draws
    if d.competition_id:
        d.competition_url = f'/competitions/{d.competition_id}/'
    d.url = f'/decks/{d.id}/'
    d.export_url = f'/export/{d.id}/'
    if d.is_in_current_run():
        d.active_safe = '<span class="active" title="Active in the current league">⊕</span>'
        d.stars_safe = f'{d.active_safe} {d.stars_safe}'.strip()
        d.source_sort = '1'
    d.source_is_external = not d.source_name == 'League'
    d.comp_row_len = len(f'{d.competition_name} (Piloted by {d.person}')
    if d.get('archetype_id', None):
        d.archetype_url = url_for('seasons.archetype', archetype_id=d.archetype_id, season_id=d.season_id)
    # We might be getting '43%'/'' from cache or '43'/None from the db. Cope with all possibilities.
    # It might be better to use display_omw and omw as separate properties rather than overwriting the numeric value.
    if d.get('omw') is None or d.omw == '':
        d.omw = ''
    elif '%' not in str(d.omw):
        d.omw = str(int(d.omw)) + '%'
    d.has_legal_format = len(d.legal_formats) > 0
    d.pd_legal = season_name in d.legal_formats
    d.non_pd_legal_formats = {f for f in d.legal_formats if season_name not in f}
    set_season_icon(d)
    set_legal_icons(d)
    if session.get('admin') or session.get('demimod') or not d.is_in_current_run():
        d.decklist = str(d)
    else:
        d.decklist = ''
    total, num_cards = 0, 0
    for c in d.maindeck:
        if c.card.cmc is None:
            c.card.cmc = 0
        if 'Land' not in c.card.type_line:
            num_cards += c['n']
            total += c['n'] * c.card.cmc
    d.average_cmc = round(total / max(1, num_cards), 2)

def prepare_people(ps: Sequence[Person], season_id: int | str | None = None) -> None:
    for p in ps:
        p.win_percent_display = display_number(p.get('win_percent'), format='#,##0.0')
        if season_id == 0:
            if p.get('mtgo_username'):
                p.url = f'/seasons/all/people/{p.mtgo_username.lower()}/'
            else:
                p.url = f'/seasons/all/people/id/{p.id}/'
        elif p.get('mtgo_username'):
            p.url = f'/people/{p.mtgo_username.lower()}/'
        else:
            p.url = f'/people/id/{p.id}/'
        p.show_record = p.get('wins', None) or p.get('losses', None) or p.get('draws', None)

def prepare_leaderboard(leaderboard: Sequence[Container]) -> None:
    for entry in leaderboard:
        if entry.get('finish', 9) <= 8:
            entry.position = chr(9311 + entry.finish)  # ①, ②, ③, …
        entry.url = url_for('seasons.person', person_id=entry.person_id, season_id=entry.season_id)

def prepare_matches(ms: Sequence[Container], show_rounds: bool = False) -> None:
    for m in ms:
        if m.get('date'):
            m.date_sort = dtutil.dt2ts(m.date)
            m.friendly_date = friendly_time.friendly_date(m.date)
            m.display_date = m.friendly_date.display  # API compatibility.
        if m.get('person'):
            m.person_url = url_for('person', mtgo_username=m.person)
        if m.get('deck_id'):
            m.deck_url = url_for('deck', deck_id=m.deck_id)
        if m.get('opponent'):
            m.opponent_url = url_for('.person', mtgo_username=m.opponent)
        else:
            m.opponent = 'BYE'
            m.opponent_url = False
        if m.get('opponent_deck_id'):
            m.opponent_deck_url = url_for('deck', deck_id=m.opponent_deck_id)
        else:
            m.opponent_deck_name = '-'
            m.opponent_deck_url = False
        if m.get('mtgo_id'):
            m.log_url = fetcher.logsite_url('/match/{id}/'.format(id=m.get('mtgo_id')))
        if show_rounds:
            m.display_round = display_round(m)

def prepare_archetypes(archetypes: list[Archetype], current_id: int | None, tournament_only: bool, season_id: int | str | None) -> None:
    for a in archetypes:
        prepare_archetype(a, archetypes, current_id, tournament_only, season_id)

def prepare_archetype(a: archetype.Archetype, archetypes: list[archetype.Archetype], current_id: int | None, tournament_only: bool, season_id: int | str | None) -> None:
    a.win_percent_display = display_number(a.get('win_percent'), format='#,##0.0')
    a.current = a.id == current_id
    a.show_record = a.get('num_decks') is not None and (a.get('wins') or a.get('draws') or a.get('losses'))
    archetype_ids = {a.id for a in archetypes}
    for b in [b for b in PreOrderIter(a) if b.id in archetype_ids]:
        b['url'] = url_for('seasons.archetype', archetype_id=b['id'], deck_type=DeckType.TOURNAMENT.value if tournament_only else None, season_id=season_id)
        # It perplexes me that this is necessary. It's something to do with the way NodeMixin magic works. Mustache doesn't like it.
        b['depth'] = b.depth

def prepare_archetypes_for_api(archetypes: list[Archetype], key_card_names: Mapping[int, Sequence[str]], cards_by_name: Mapping[str, Card], tournament_only: bool, season_id: int | str | None) -> None:
    for a in archetypes:
        key_cards = [cards_by_name[name] for name in key_card_names.get(a.id, [])]
        a.key_cards = [
            Card({'name': card.name, 'url': url_for_image(card.name, version='art_crop_small')})
            for card in key_cards
            if not is_uninteresting(card)
        ][:5]
        a.num_matches = (a.wins or 0) + (a.losses or 0) + (a.draws or 0)
        colors, colored_symbols = find_colors(key_cards)
        a.colors_safe = colors_html(colors, colored_symbols)
    prepare_archetypes(archetypes, None, tournament_only, season_id)

def is_uninteresting(c: Card) -> bool:
    is_basic = 'Basic' in c.type_line
    is_dual = '} or {' in c.oracle_text or '}, or {' in c.oracle_text
    return c.is_land() and (is_basic or is_dual)

def display_round(m: Container) -> str:
    if not m.get('elimination'):
        return m.round
    if int(m.elimination) == 8:
        return 'QF'
    if int(m.elimination) == 4:
        return 'SF'
    if int(m.elimination) == 2:
        return 'F'
    raise InvalidDataException(f'Do not recognize round in {m}')

def set_stars_and_top8(d: Deck) -> None:
    if d.finish == 1 and d.competition_top_n >= 1:
        d.top8_safe = '<span title="Winner">①</span>'
        d.stars_safe = '★★★'
    elif d.finish == 2 and d.competition_top_n >= 2:
        d.top8_safe = '<span title="Losing Finalist">②</span>'
        d.stars_safe = '★★'
    elif d.finish == 3 and d.competition_top_n >= 3:
        d.top8_safe = '<span title="Losing Semifinalist">④</span>'
        d.stars_safe = '★★'
    elif d.finish == 5 and d.competition_top_n >= 5:
        d.top8_safe = '<span title="Losing Quarterfinalist">⑧</span>'
        d.stars_safe = '★'
    elif d.finish and d.finish <= 16 and has_top_16(d.competition_name):
        d.top8_safe = '<span title="Top 16">⑯</span>'
        d.stars_safe = '★'
    elif d.finish and d.finish <= 32 and has_top_32(d.competition_name):
        d.top8_safe = '<span title="Top 32">Ⓣ</span>'
        d.stars_safe = '★'
    else:
        d.top8_safe = ''
        if d.get('wins') is not None and d.get('losses') is not None:
            if d.wins - 5 >= d.losses:
                d.stars_safe = '★★'
            elif d.wins - 3 >= d.losses:
                d.stars_safe = '★'
            else:
                d.stars_safe = ''
        else:
            d.stars_safe = ''

    if len(d.stars_safe) > 0:
        d.stars_safe = f'<span class="stars" title="Success Rating">{d.stars_safe}</span>'

def has_top_16(competition_name: str) -> bool:
    return 'Penny Dreadful 500' in competition_name or 'Kick Off' in competition_name or 'Super Saturday' in competition_name

def has_top_32(competition_name: str) -> bool:
    return 'Kick Off' in competition_name

def colors_html(colors: list[str], colored_symbols: list[str]) -> str:
    total = len(colored_symbols)
    s = '<div class="mana-bar">'
    if total == 0:
        s += '<span class="stacked-bar mana" style="flex-grow: 1"></span>'  # For decks with only generic mana costs we'll show an empty bar, not nothing.
    for color in colors:
        n = colored_symbols.count(color)
        width = max(round(100 * n / total), 0)
        if width > 0:
            s += f'<span class="stacked-bar mana-{color}" style="flex-grow: {width}"></span>'
    return s + '</div>'

def set_season_icon(d: Deck) -> None:
    code = seasons.season_code(d.season_id)
    d.season_icon = season_icon_link(code)

def set_legal_icons(o: Card | Deck) -> None:
    o.legal_icons = ''
    pd_formats = [fmt.replace('Penny Dreadful ', '') for fmt in o.legal_formats if 'Penny Dreadful ' in fmt]
    pd_formats.sort(key=lambda code: -seasons.SEASONS.index(code))
    for code in pd_formats:
        o.legal_icons += season_icon_link(code)

def season_icon_link(code: str) -> str:
    is_current_season = code in seasons.current_season_name()
    current_season_class = ' current-season-icon' if is_current_season else ''
    current_season_title = ' title="Current season"' if is_current_season else ''
    n = seasons.SEASONS.index(code.upper()) + 1
    return f'<a class="season-icon-link{current_season_class}" href="/seasons/{n}/"{current_season_title}><i class="ss ss-{code.lower()} season-icon"><span class="ss-num">{n}</span></i></a>'
