"""A separate model comparison; never recorded as regular tip exposure."""
from datetime import timedelta, timezone
from hashlib import sha256
from html import escape
import math
from zoneinfo import ZoneInfo

from special_markets import build_games, check_offer

_ZONE = ZoneInfo('Europe/Zurich')
_PAGE_SIZE = 20
_MESSAGES = {
    'floor': 'Unter 1,20 – dieses Angebot fällt aus der Auswahl.',
    'invalid': 'Bitte eine gültige Dezimalquote eingeben.',
    'even': 'Die Quote entspricht genau der rechnerischen Gewinnschwelle.',
    'above': 'Die Quote liegt über der rechnerischen Gewinnschwelle des Modells. Kein belegter Wettvorteil.',
    'below': 'Die Quote liegt unter der rechnerischen Gewinnschwelle des Modells.',
}


def _offer_key(game, pick):
    identity = (game.sport, game.event, game.start, game.home, game.away, game.revision,
                pick.key, pick.title, pick.probability)
    return 'special_offer_' + sha256(repr(identity).encode()).hexdigest()


def _selected_basis(game, pick):
    """Keep the explanation aligned with the actual market, including after filtering."""
    if pick.detail:
        return pick.detail
    if game.sport != 'Fußball':
        return game.basis
    if pick.key.startswith('SHOTS_'):
        return ('Es zählen alle Schüsse beider Teams, nicht nur Schüsse aufs Tor. '
                'Gleichstand ist ein eigenes Ergebnis. Geschätzt aus dem Torprofil vor Anpfiff '
                'und früheren Schusszahlen. Reguläre Spielzeit inklusive Nachspielzeit.')
    if pick.key.startswith('HALF_WIN_'):
        rule = ('Jede Hälfte zählt für sich. Die zweite Halbzeit beginnt für diese Wette bei 0:0. '
                'Ein Halbzeitgewinn reicht, auch bei einer Niederlage im Spiel.')
    elif pick.key == 'RACE2_NONE':
        rule = 'Kein Team darf zwei Tore erreichen. Auch ein 1:1 zählt.'
    elif pick.key.startswith('RACE2_'):
        rule = 'Entscheidend ist, welches Team zuerst zwei Tore erzielt. Die Tore müssen nicht direkt aufeinanderfolgen.'
    elif pick.key.startswith('STREAK2_'):
        rule = 'Zwischen den beiden Toren darf kein Gegentor fallen. Auch eine längere Torserie zählt.'
    else:
        return game.basis
    return f'{rule} {game.basis}'


def _card(st, game, picks):
    lead = picks[0]
    meta = f'{game.sport} · {game.start.astimezone(_ZONE):%d.%m. %H:%M}'
    names = escape(f'{game.home} – {game.away}')
    model = f'{100 * lead.probability:.1f} %'.replace('.', ',')
    st.markdown(
        '<article class="rb-row wf-rb-row"><div class="rb-row-event">'
        f'<span class="rb-row-meta">{meta}</span><strong>{names}</strong></div>'
        f'<div class="rb-row-pick"><span>{lead.family}</span><strong>{escape(lead.title)}</strong></div>'
        f'<div class="rb-row-probabilities"><span>Modell <strong>{model}</strong></span></div>'
        f'<div class="rb-row-reasons"><span class="rb-row-pro">{escape(_selected_basis(game, lead))}</span></div></article>',
        unsafe_allow_html=True,
    )
    label = f'Weitere Märkte ({len(picks) - 1}) & eigene Quote' if len(picks) > 1 else 'Eigene Quote prüfen'
    with st.expander(label):
        for pick in picks[1:]:
            p = f'{100 * pick.probability:.1f} %'.replace('.', ',')
            st.markdown(f'<div class="rb-row-pick"><span>{escape(pick.title)}</span><strong>{p}</strong></div>',
                        unsafe_allow_html=True)
        options = {x.key: x for x in picks}
        token = f'special_{game.sport}_{game.event}_{game.start.isoformat()}_{tuple(options)}'
        choice = st.selectbox('Markt prüfen', list(options), format_func=lambda k: options[k].title,
                              key=f'{token}_key')
        selected = options[choice]
        if selected != lead and _selected_basis(game, selected) != _selected_basis(game, lead):
            st.caption(_selected_basis(game, selected))
        if selected.priced:
            st.caption('Passender Preis im letzten Quotenlauf geprüft. Anbieter kann abweichen.')
        raw = st.text_input('Eigene Dezimalquote für diese Auswahl', key=_offer_key(game, selected),
                            placeholder='z. B. 1,75', max_chars=10)
        status = check_offer(raw, selected.probability)
        if status != 'absent':
            st.caption(_MESSAGES[status])


def render_special_markets(st, signals, *, now, handball, volleyball, pager):
    from special_football_prices import next_expiry
    games = build_games(signals, now=now, handball=handball, volleyball=volleyball)
    tomorrow = (now.astimezone(_ZONE) + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    deadline = min((tomorrow.astimezone(timezone.utc), *(g.start for g in games)))
    expiry = next_expiry(now=now)
    if expiry is not None and now < expiry:
        deadline = min(deadline, expiry)
    st.button('Gespeicherte Daten neu laden', key='special_refresh',
              help='Liest den letzten regulären Lauf, ohne neue Spiele oder Quoten abzurufen.')
    st.caption(f'Ansicht aktualisiert: {now.astimezone(_ZONE):%d.%m. %H:%M}')
    st.caption('Modellvergleich, keine Haupttipps. Die Reihenfolge folgt der Modellchance. '
               'Märkte ohne passende Anbieterquote bleiben für den Vergleich sichtbar.')
    if not games:
        st.info('Für die nächsten Spiele liegen noch keine vollständigen Daten für Sondermärkte vor.')
        return deadline
    page_key = 'special_page'
    state = st.session_state.setdefault('_wettfinder_pages_saved', {})
    with st.container(key='wettfinder_v2_additional'):
        left, middle, right = st.columns(3)
        sport = left.selectbox('Sportart', ['Alle Sportarten', *sorted({g.sport for g in games})],
                               key='special_sport')
        active = [g for g in games if sport in ('Alle Sportarten', g.sport)]
        family = middle.selectbox('Wettart', ['Alle Wettarten', *sorted({p.family for g in active for p in g.picks})],
                                  key='special_family')
        minimum = right.slider('Mindest-Modellchance (%)', 0, 95, 0, step=5, key='special_min')
        filters = (sport, family, minimum)
        if state.get('special_filters') != filters:
            state['special_filters'], state[page_key] = filters, 1
        visible = []
        for game in active:
            picks = [p for p in game.picks if family in ('Alle Wettarten', p.family) and p.probability >= minimum / 100]
            if picks:
                visible.append((game, picks))
        if not visible:
            st.info('Für diese Filter gibt es gerade keine Sondermärkte.')
            return deadline
        pages = math.ceil(len(visible) / _PAGE_SIZE)
        page = min(max(1, state.get(page_key, 1)), pages)
        if pages > 1:
            pager(page, pages, page_key, state, 'top')
        shown = visible[(page - 1) * _PAGE_SIZE:page * _PAGE_SIZE]
        with st.container(key='wettfinder_game_grid'):
            for start in range(0, len(shown), 2):
                for col, (game, picks) in zip(st.columns(2), shown[start:start + 2]):
                    with col:
                        _card(st, game, picks)
        if pages > 1:
            pager(page, pages, page_key, state, 'bottom')
    return deadline
