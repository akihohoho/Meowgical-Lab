import streamlit as st
import altair as alt
import pandas as pd
import json, sqlite3, tempfile, io, pathlib, os
import difficulty as dm
from sim import RESULT_VERSION, analyse
st.set_page_config(page_title='Meowgical Level Lab',page_icon='🐾',layout='wide')
ROOT=pathlib.Path(__file__).parent
DB=pathlib.Path(os.environ.get('LAB_DB_PATH', ROOT/'lab.sqlite3'))
with sqlite3.connect(DB) as c:
 c.execute('CREATE TABLE IF NOT EXISTS tests (id INTEGER PRIMARY KEY, level INTEGER, stamp TEXT DEFAULT CURRENT_TIMESTAMP, result TEXT, source TEXT)')
 c.execute('CREATE TABLE IF NOT EXISTS config (key TEXT PRIMARY KEY, value TEXT)')
 c.execute('CREATE TABLE IF NOT EXISTS assets (name TEXT PRIMARY KEY, data BLOB)')
 # Append-only: a level or a parameter set is never edited in place, so every old version can be restored.
 c.execute('CREATE TABLE IF NOT EXISTS level_sources (id INTEGER PRIMARY KEY, level INTEGER, stamp TEXT DEFAULT CURRENT_TIMESTAMP, source TEXT)')
 c.execute('CREATE TABLE IF NOT EXISTS param_versions (id INTEGER PRIMARY KEY, kind TEXT, stamp TEXT DEFAULT CURRENT_TIMESTAMP, name TEXT, origin TEXT, params TEXT)')
 for kind, name, params in (('formula', 'v0', dm.FORMULA_V0), ('curve', 'sawtooth v2', dm.CURVE_V2)):
  if not c.execute('SELECT 1 FROM param_versions WHERE kind=?', (kind,)).fetchone():
   c.execute('INSERT INTO param_versions(kind,name,origin,params) VALUES (?,?,?,?)', (kind, name, 'Giả định ban đầu', json.dumps(params)))
def config(k,default):
 with sqlite3.connect(DB) as c: r=c.execute('SELECT value FROM config WHERE key=?',(k,)).fetchone()
 return json.loads(r[0]) if r else default
def saveconfig(k,v):
 with sqlite3.connect(DB) as c: c.execute('INSERT OR REPLACE INTO config VALUES (?,?)',(k,json.dumps(v)))
def save(r,source=None):
 n=int(r['levelNumber'])
 if not 1<=n<=50: return False
 with sqlite3.connect(DB) as c: c.execute('INSERT INTO tests(level,result,source) VALUES (?,?,?)',(n,json.dumps(r,ensure_ascii=False),source))
 return True
@st.cache_data(show_spinner=False)
def source_fingerprint(source):
    return dm.gameplay_fingerprint(json.loads(source))


@st.cache_data(show_spinner=False)
def source_facts(source):
    return dm.level_facts(json.loads(source))


def history():
 with sqlite3.connect(DB) as c: rows=c.execute('SELECT id,level,stamp,result,source FROM tests ORDER BY id').fetchall()
 items = []
 for i, n, t, raw, source in rows:
    result = json.loads(raw)
    result.setdefault('result_version', 'legacy')
    if result['result_version'] != RESULT_VERSION and result.get('solvable') != 'SOLVABLE':
        for profile in ('beginner', 'average', 'skilled'):
            result[profile + '_win'] = None
        result['mc_win'] = None
    items.append(dict(result, test_id=i, levelNumber=n, tested_at=t,
                      level_version=source_fingerprint(source) if source else None))
 return pd.DataFrame(items)


def stored_sources():
    """Current JSON of each level: the last one uploaded, else the last one the bot ran."""
    with sqlite3.connect(DB) as connection:
        tested = dict(connection.execute(
            'SELECT level, source FROM tests WHERE source IS NOT NULL ORDER BY id').fetchall())
        uploaded = dict(connection.execute('SELECT level, source FROM level_sources ORDER BY id').fetchall())
    return tested | uploaded


def read_level(contents):
    """(level number, text) of an uploaded level JSON. Raises ValueError when it cannot be used."""
    source = contents.decode('utf-8-sig') if isinstance(contents, bytes) else contents
    data = json.loads(source)
    if not isinstance(data, dict) or 'levelNumber' not in data:
        raise ValueError('Không phải file level: thiếu levelNumber')
    n = int(data['levelNumber'])
    if not 1 <= n <= 50:
        raise ValueError('Level number phải từ 1 đến 50')
    if data.get('difficulty') not in (*dm.TAGS, None):
        raise ValueError(f"Difficulty Tag không hợp lệ: {data.get('difficulty')!r}")
    dm.level_facts(data)
    return n, source


def save_level(n, source):
    """Add a level version. Returns False when it is already the current one."""
    if stored_sources().get(n) == source:
        return False
    with sqlite3.connect(DB) as connection:
        connection.execute('INSERT INTO level_sources(level,source) VALUES (?,?)', (n, source))
    return True


def param_versions(kind):
    with sqlite3.connect(DB) as connection:
        rows = connection.execute(
            'SELECT id,name,origin,stamp,params FROM param_versions WHERE kind=? ORDER BY id', (kind,)).fetchall()
    return [dict(id=i, name=n, origin=o, stamp=s, params=json.loads(p)) for i, n, o, s, p in rows]


def active_version(kind):
    versions = param_versions(kind)
    chosen = config('active_' + kind, versions[0]['id'])
    return next((v for v in versions if v['id'] == chosen), versions[0])


def save_version(kind, name, origin, params):
    with sqlite3.connect(DB) as connection:
        new_id = connection.execute('INSERT INTO param_versions(kind,name,origin,params) VALUES (?,?,?,?)',
                                    (kind, name, origin, json.dumps(params))).lastrowid
    saveconfig('active_' + kind, new_id)


def stored_paths(level, source):
    with sqlite3.connect(DB) as connection:
        rows = connection.execute(
            'SELECT DISTINCT result FROM tests WHERE level=? AND source=? ORDER BY id DESC',
            (level, source),
        ).fetchall()
    paths = []
    for (raw,) in rows:
        path = json.loads(raw).get('solution_path')
        if path:
            moves = json.loads(path) if isinstance(path, str) else path
            if moves not in paths:
                paths.append(moves)
    return paths
def parse_csv(data):
 df=pd.read_csv(io.BytesIO(data),dtype=str,keep_default_na=False,encoding='utf-8-sig'); out=[]
 for r in df.to_dict('records'):
  for k,v in list(r.items()):
   if not v:r[k]=None;continue
   try:r[k]=float(v.replace(',','.')) if ('.' in v or ',' in v) else int(v)
   except ValueError:pass
  out.append(r)
 return out
TUTOR={7:'Arrow',15:'Layer',25:'Ice',35:'Magic',45:'Key/Lock'}
weights=config('weights_v2',[35,30,20,15])
sources=stored_sources()
facts={n:source_facts(s) for n,s in sources.items()}
tags={n:f['tag'] for n,f in facts.items()}
formula=active_version('formula'); curve_rules=active_version('curve')
designed=dm.designed_curve(tags,curve_rules['params'])
def features(r):
 """Four 0-1 features. Bot failure uses all three player profiles (average counts twice);
 route and time use the shortest known solution, so a replayed level still counts."""
 def v(k):
  x=r.get(k);return float(x) if x is not None and pd.notna(x) else None
 wins=[x for x in (v('beginner_win'),v('average_win'),v('average_win'),v('skilled_win')) if x is not None]
 if not wins and v('average_win') is not None: wins=[v('average_win')]
 moves=v('min_moves') or v('solution_moves'); exits=v('required_exits'); tm=v('timeLimit'); tact=v('tact')
 clamp=lambda x:min(1,max(0,x))
 families=sum(1 for k in (('arrow',),('layer',),('ice',),('magic',),('lock','key')) if any((v(x) or 0)>0 for x in k))
 tutorial=int(r.get('levelNumber') or 0) in TUTOR
 return [None if not wins else 1-sum(wins)/len(wins),
         None if moves is None or not exits else clamp((moves/exits-1)/2.5),
         None if moves is None or not tm or tact is None else clamp(moves*tact/tm),
         0.0 if tutorial else clamp(families/3)]
def score(r):
 if r.get('solvable') != 'SOLVABLE': return None
 f=features(r)
 if f[0] is None: return None
 pairs=[(a,w) for a,w in zip(f,weights) if a is not None and w>0]; return round(100*sum(a*w for a,w in pairs)/sum(w for a,w in pairs),2) if pairs else None

st.html("""<style>
  .block-container {max-width: 1370px; padding-top: 3rem; padding-bottom: 4rem;}
  [data-testid="stSidebar"] {border-right: 1px solid #e8e2f3;}
  [data-testid="stSidebarNav"] a {border-radius: .65rem;}
  [data-testid="stSidebarNav"] a[aria-current="page"] {background: #e7dcfa;}
  [data-testid="stHeadingWithActionElements"] h1 {letter-spacing: -.045em; line-height: 1.12;}
  [data-testid="stHeadingWithActionElements"] h2,
  [data-testid="stHeadingWithActionElements"] h3 {letter-spacing: -.025em;}
  [data-testid="stMetric"] {min-height: 105px;}
  [data-testid="stMetricValue"] {font-weight: 700; letter-spacing: -.04em;}
  [data-testid="stVerticalBlockBorderWrapper"] {border-radius: 1rem;}
  .lab-brand {display: flex; gap: .72rem; align-items: center; padding: .25rem 0 .85rem;}
  .lab-mark {display: grid; place-items: center; min-width: 2.4rem; height: 2.4rem;
             background: #6c46af; color: white; border-radius: .75rem; font-size: 1.12rem;}
  .lab-brand strong {display: block; font-size: 1.08rem; letter-spacing: -.025em;}
  .lab-brand small {display: block; color: #645a76; font-size: .73rem;}
  @media (max-width: 650px) {.block-container {padding-top: 2.3rem;}}
</style>""")

h = history()
latest = (h.drop_duplicates('levelNumber', keep='last').sort_values('levelNumber').copy()
          if not h.empty else pd.DataFrame())
if not latest.empty:
    latest['Predicted'] = latest.apply(score, axis=1)


def heading(title, detail):
    st.title(title)
    st.caption(detail)


SOLVER_STATUS = {
    'exhausted': 'Đã chứng minh không giải được',
    'timeout': 'Hết giờ, chưa biết có giải được không',
    'search_limit': 'Chạm giới hạn tìm, chưa biết',
}


def bot_state(n):
    """(usable rows, status) of a level. Only runs of the current level and current bot rules count."""
    if n not in sources:
        return pd.DataFrame(), 'Chưa có JSON level'
    rows = h[h.levelNumber == n] if len(h) else h
    if rows.empty:
        return rows, 'Chưa chạy bot'
    same_level = rows[rows.level_version == source_fingerprint(sources[n])]
    if same_level.empty:
        known = rows.level_version.notna().any()
        return same_level, 'Kết quả cũ: level đã đổi' if known else 'Kết quả cũ: không rõ phiên bản level'
    usable = same_level[same_level.result_version == RESULT_VERSION]
    if usable.empty:
        return usable, 'Kết quả cũ: luật bot đã đổi'
    lower, upper = bounds_of(usable, n)
    if upper is None:
        return usable, SOLVER_STATUS.get(usable.iloc[-1].solver, 'Chưa rõ')
    return usable, 'Đã chứng minh số nước tối thiểu' if lower >= upper else 'Đã giải, chưa chứng minh tối thiểu'


def bounds_of(rows, n):
    clean = [{k: v for k, v in r.items() if k in ('moves_lower', 'min_moves', 'solution_moves') and pd.notna(v)}
             for r in rows.to_dict('records')]
    return dm.move_bounds(clean, facts[n]['exits'])


@st.cache_data(show_spinner='Đang tính khoảng bất định')
def cached_bands(level_facts, bounds, params):
    return dm.rank_bands(level_facts, bounds, params)


def comparison():
    """One row per level: the three sources kept in separate columns."""
    params, rows, bounds = formula['params'], {}, {}
    for n in dm.LEVELS:
        usable, status = bot_state(n)
        row = rows[n] = {'Level': n, 'Tag': tags.get(n), 'Mechanic mới': TUTOR.get(n, ''), 'Designed': designed[n],
                         'Trạng thái bot': status, 'Phiên bản level': source_fingerprint(sources[n]) if n in sources else None,
                         'Bot v0': None, 'Bot cũ': None, 'Bot thua %': None}
        if usable.empty:
            continue
        last = usable.iloc[-1]
        row['Bot cũ'] = score(last)
        row['Bot thua %'] = 100 * (1 - last.average_win) if pd.notna(last.average_win) else None
        lower, upper = bounds_of(usable, n)
        row['Số nước thấp nhất'], row['Số nước cao nhất'] = lower, upper
        if upper is not None:
            bounds[n] = lower, upper
            parts = dm.breakdown(facts[n], (lower + upper) / 2, params)
            row['Bot v0'] = round(parts['score'], 1)
            row |= {dm.GROUPS[k]: round(parts[k], 3) for k in dm.GROUPS}
    frame = pd.DataFrame(rows.values())
    for column in ('Số nước thấp nhất', 'Số nước cao nhất', *dm.GROUPS.values()):
        if column not in frame:
            frame[column] = None
    bands = cached_bands({n: facts[n] for n in bounds}, bounds, params)
    # Rank every source over the same levels, otherwise a partly tested set is not comparable.
    shared = {n for n in bounds}
    for column in ('Designed', 'Bot v0', 'Bot cũ', 'Bot thua %'):
        values = {n: v for n, v in zip(frame.Level, frame[column]) if n in shared and pd.notna(v)}
        rank = dm.ranks(values)
        if column == 'Designed':
            # The design exists for every level: place untested ones among the tested ones.
            rank = {n: rank.get(n, dm.rank_among(designed[n], values.values())) for n in dm.LEVELS} if values else dm.ranks(designed)
        frame['Hạng ' + column] = frame.Level.map(rank)
    frame['Hạng v0 thấp'] = frame.Level.map({n: b[0] for n, b in bands.items()})
    frame['Hạng v0 cao'] = frame.Level.map({n: b[1] for n, b in bands.items()})
    frame['Chênh hạng'] = frame['Hạng Bot v0'] - frame['Hạng Designed']
    frame['Nhận xét'] = [dm.mismatch(r['Hạng Designed'], bands.get(r['Level'])) if r['Level'] in bands else ''
                         for r in frame.to_dict('records')]
    return frame


SERIES = {'Designed': ('#7649c5', [1, 0]), 'Bot v0': ('#008f72', [10, 4]),
          'Bot cũ': ('#b16628', [2, 3]), 'Bot thua %': ('#857c93', [2, 5])}


def difficulty_chart(height, key):
    left, right = st.columns([3, 1])
    shown = left.pills('Đường hiển thị', list(SERIES), selection_mode='multi',
                       default=['Designed', 'Bot v0'], key=key + ':series')
    by_rank = right.segmented_control('Trục dọc', ['Hạng', 'Điểm'], default='Hạng', key=key + ':scale') != 'Điểm'
    if not shown:
        st.info('Chọn ít nhất một đường để xem biểu đồ.')
        return
    prefix = 'Hạng ' if by_rank else ''
    wide = compare.assign(Tag=compare.Tag.fillna('Chưa có JSON'))
    data = pd.concat([wide[['Level', 'Tag', 'Mechanic mới', 'Trạng thái bot']].assign(
        Nguồn=s, Giá_trị=pd.to_numeric(wide[prefix + s])) for s in shown])
    if data['Giá_trị'].isna().all():
        st.info('Chưa có level nào đủ kết quả bot để xếp hạng. Chọn trục Điểm để xem đường Designed.')
        return
    x = alt.X('Level:Q', scale=alt.Scale(domain=[1, 50]), axis=alt.Axis(tickMinStep=1, grid=False))
    y = alt.Y('Giá_trị:Q', scale=alt.Scale(domain=[0, 108], nice=False), axis=alt.Axis(values=[0, 25, 50, 75, 100]),
              title='Hạng trong các level đã test' if by_rank else 'Điểm (thang riêng của từng nguồn)')
    color = alt.Color('Nguồn:N', title=None, legend=alt.Legend(orient='top', symbolType='stroke', symbolStrokeWidth=3),
                      scale=alt.Scale(domain=shown, range=[SERIES[s][0] for s in shown]))
    nearest = alt.selection_point(fields=['Level'], nearest=True, on='pointerover', clear='pointerout', empty=False)
    base = alt.Chart(data).encode(x=x, y=y, color=color)
    layers = []
    if by_rank and 'Bot v0' in shown:
        layers.append(alt.Chart(wide).mark_area(color=SERIES['Bot v0'][0], opacity=.12).encode(
            x=x, y=alt.Y('Hạng v0 thấp:Q'), y2='Hạng v0 cao:Q'))
    intro = pd.DataFrame({'Level': list(TUTOR), 'Mechanic': list(TUTOR.values())})
    layers.append(alt.Chart(intro).mark_rule(color='#b9aecb', strokeDash=[6, 4]).encode(x=x))
    layers.append(alt.Chart(intro).mark_text(align='left', dx=4, color='#645a76', fontSize=11).encode(
        x=x, y=alt.value(6), text='Mechanic:N'))
    layers.append(base.mark_line(strokeWidth=2).encode(strokeDash=alt.StrokeDash(
        'Nguồn:N', legend=None, scale=alt.Scale(domain=shown, range=[SERIES[s][1] for s in shown]))))
    if 'Designed' in shown:
        layers.append(alt.Chart(data[(data['Nguồn'] == 'Designed') & data.Tag.isin(['Hard', 'SuperHard'])]).mark_point(
            filled=True, size=110, color=SERIES['Designed'][0], stroke='#ffffff', strokeWidth=1.5, opacity=1).encode(
            x=x, y=y, shape=alt.Shape('Tag:N', title=None, legend=alt.Legend(orient='top'), scale=alt.Scale(
                domain=['Hard', 'SuperHard'], range=['triangle-up', 'diamond']))))
    layers.append(base.mark_circle(size=64).encode(
        opacity=alt.condition(nearest, alt.value(1), alt.value(0)),
        tooltip=[alt.Tooltip('Level:Q', format='d'), 'Tag:N', 'Nguồn:N',
                 alt.Tooltip('Giá_trị:Q', title='Giá trị', format='.1f'), 'Mechanic mới:N', 'Trạng thái bot:N'],
    ).add_params(nearest))
    st.altair_chart(alt.layer(*layers).resolve_scale(shape='independent').properties(height=height), width='stretch')


CURVE_NOTE = ('Designed là điểm tạm dựng từ quy tắc và tag trong JSON. Bot v0 dùng trọng số giả định, chưa hiệu chỉnh bằng '
              'playtest. Vùng nhạt là khoảng bất định 80% của Bot v0.')


def show_overview():
    heading('Project overview', 'Meowgical Blocks · Level design & balancing')
    for column, metric in zip(st.columns(4), [
        ('Levels tested', f'{len(latest)}/50'),
        ('Solvable', int(latest.solvable.eq('SOLVABLE').sum()) if len(latest) else 0),
        ('Test versions', len(h)),
        ('Super Hard', list(tags.values()).count('SuperHard')),
    ]):
        column.metric(*metric, border=True)
    with st.container(border=True):
        st.subheader('Difficulty progression')
        difficulty_chart(310, 'overview')
        st.caption(CURVE_NOTE)
    st.subheader('Level status')
    st.dataframe(level_rows(), hide_index=True, width='stretch', height=360)


def show_level_manager():
    heading('Level Manager', 'Difficulty Tag được đọc thẳng từ level JSON. Muốn đổi tag, sửa trong Level Tool rồi tải JSON lên lại.')
    files = st.file_uploader('Cập nhật level JSON (không chạy bot)', type=['json'], accept_multiple_files=True)
    if st.button('Lưu phiên bản level', disabled=not files):
        saved, failed = 0, []
        for file in files:
            try:
                saved += save_level(*read_level(file.getvalue()))
            except (ValueError, KeyError, TypeError, ZeroDivisionError) as error:
                failed.append(f'{file.name} · {error}')
        st.session_state['level_upload'] = saved, len(files) - saved - len(failed), failed
        st.rerun()
    if 'level_upload' in st.session_state:
        saved, same, failed = st.session_state.pop('level_upload')
        st.success(f'Đã lưu {saved} phiên bản mới. {same} level không đổi.')
        for message in failed:
            st.error(message)
    st.dataframe(level_rows(), hide_index=True, width='stretch', height=460)
    with st.expander('Kết quả bot và lịch sử theo level'):
        show_level_analysis()


def show_difficulty_curve():
    heading('Difficulty Curve', 'So sánh ý đồ thiết kế với kết quả bot trên cùng một thang hạng.')
    with st.container(border=True):
        difficulty_chart(420, 'curve')
        st.caption(CURVE_NOTE)
    st.caption(f"Công thức: {formula['name']} ({formula['origin']}) · Curve: {curve_rules['name']} ({curve_rules['origin']})")
    st.subheader('Đối chiếu từng level')
    only_flagged = st.toggle('Chỉ hiện level lệch rõ')
    table = compare[compare['Nhận xét'] != ''] if only_flagged else compare
    columns = ['Level', 'Tag', 'Designed', 'Bot v0', 'Bot cũ', 'Hạng Designed', 'Hạng Bot v0', 'Chênh hạng', 'Nhận xét', 'Trạng thái bot']
    st.dataframe(table[columns], hide_index=True, width='stretch', height=360, column_config={
        c: st.column_config.NumberColumn(format='%.0f') for c in ('Hạng Designed', 'Hạng Bot v0', 'Chênh hạng')})
    st.download_button('Xuất bảng so sánh CSV', compare.to_csv(index=False).encode('utf-8-sig'), 'meowgical_comparison.csv')
    st.subheader('Chi tiết độ khó của một level')
    show_breakdown(st.selectbox('Level', list(dm.LEVELS), key='breakdown_level'))
    with st.expander('Công thức Bot v0'):
        edit_formula()
    with st.expander('Quy tắc Designed Curve'):
        edit_curve()
    with st.expander('Công thức cũ (giữ để đối chiếu)'):
        edit_model()


def show_breakdown(n):
    row = compare[compare.Level == n].iloc[0]
    a, b, c, d = st.columns(4)
    a.metric('Difficulty Tag', row.Tag or '—')
    b.metric('Designed (tạm)', row.Designed)
    c.metric('Bot v0 (tạm)', f"{row['Bot v0']:.1f}" if pd.notna(row['Bot v0']) else '—')
    low, high = row['Số nước thấp nhất'], row['Số nước cao nhất']
    d.metric('Số nước tối thiểu', '—' if pd.isna(high) else f'{high:.0f}' if low >= high else f'{low:.0f}–{high:.0f}')
    st.caption(f"Trạng thái bot: {row['Trạng thái bot']} · Phiên bản level: {row['Phiên bản level'] or '—'}")
    if n not in facts:
        st.info('Chưa có JSON của level này. Tải lên ở Level Manager.')
        return
    f = facts[n]
    used = ', '.join(f'{name} ({count})' for name, count in f['mechanics'].items() if count) or 'không có'
    st.write(f"{f['blocks']} khối · {f['exits']} lần thoát · {f['colors']} màu · mật độ {f['density']:.0%} · "
             f"{f['stuck']:.0%} khối bị kẹt lúc đầu · timer {f['time_limit']:g} giây · mechanic: {used}")
    if pd.isna(row['Bot v0']):
        st.info('Chưa có lời giải cho đúng phiên bản level này nên chưa tính được điểm. Chạy lại ở Bot Simulator.')
        return
    weight = formula['params']['weights']
    total = sum(weight.values())
    st.dataframe(pd.DataFrame([{
        'Nhóm': name, 'Giá trị': row[name], 'Trung bình các level': pd.to_numeric(compare[name]).mean(),
        'Trọng số': f'{weight[k] / total:.0%}', 'Điểm đóng góp': round(100 * row[name] * weight[k] / total, 1),
    } for k, name in dm.GROUPS.items()]), hide_index=True, width='stretch', column_config={
        'Giá trị': st.column_config.ProgressColumn(min_value=0, max_value=1, format='%.2f'),
        'Trung bình các level': st.column_config.NumberColumn(format='%.2f')})
    if row['Nhận xét']:
        gap = {name: row[name] - pd.to_numeric(compare[name]).mean() for name in dm.GROUPS.values()}
        name = (max if row['Chênh hạng'] > 0 else min)(gap, key=gap.get)
        st.warning(f"{row['Nhận xét']}: hạng {row['Hạng Bot v0']:.0f} so với {row['Hạng Designed']:.0f}. "
                   f"Nhóm lệch nhiều nhất so với trung bình: {name}. Nên chơi thử trước khi sửa level hay công thức.")


def pick_version(kind, current):
    versions = {v['id']: v for v in param_versions(kind)}
    chosen = st.selectbox('Phiên bản đang dùng', list(versions), index=list(versions).index(current['id']), key='pick:' + kind,
                          format_func=lambda i: f"#{i} {versions[i]['name']} · {versions[i]['origin']} · {versions[i]['stamp']}")
    if st.button('Dùng phiên bản này', key='use:' + kind, disabled=chosen == current['id']):
        saveconfig('active_' + kind, chosen)
        st.rerun()


ORIGINS = ['Giả định ban đầu', 'Hiệu chỉnh từ bot', 'Hiệu chỉnh từ playtest']


def edit_formula():
    pick_version('formula', formula)
    p = formula['params']
    st.write('Điểm = 100 × trung bình có trọng số của 4 nhóm, mỗi nhóm từ 0 đến 1. Không dùng Difficulty Tag hay tỷ lệ thắng của bot.')
    with st.form('formula'):
        st.caption('Trọng số nhóm')
        new_weights = {k: c.number_input(name, 0., 100., float(p['weights'][k]), key='w:' + k)
                       for c, (k, name) in zip(st.columns(4), dm.GROUPS.items())}
        st.caption('Trọng số mechanic (đang bằng nhau vì chưa có dữ liệu playtest)')
        mechanics = {k: c.number_input(k, 0., 10., float(p['mechanics'][k]), key='m:' + k)
                     for c, k in zip(st.columns(5), dm.MECHANICS)}
        st.caption('Mốc chia thang')
        labels = {'seconds_per_move': 'Giây mỗi nước', 'ref_exits': 'Lần thoát', 'ref_density': 'Mật độ',
                  'ref_colors': 'Số màu', 'ref_detour': 'Nước dời thêm / lần thoát'}
        refs = {k: c.number_input(label, 0., 100., float(p[k]), key='r:' + k)
                for c, (k, label) in zip(st.columns(5), labels.items())}
        name = st.text_input('Tên phiên bản mới', f"v{len(param_versions('formula'))}")
        origin = st.selectbox('Nguồn gốc trọng số', ORIGINS)
        if st.form_submit_button('Lưu thành phiên bản mới'):
            params = dict(weights=new_weights, mechanics=mechanics, **refs)
            errors = dm.formula_errors(params) + ([] if name.strip() else ['Cần đặt tên phiên bản.'])
            if errors:
                st.error(' '.join(errors))
            else:
                save_version('formula', name.strip(), origin, params)
                st.rerun()


def edit_curve():
    pick_version('curve', curve_rules)
    p = curve_rules['params']
    st.write('Curve được tính từ quy tắc, không nhập điểm riêng cho từng level. Đỉnh Hard và SuperHard lấy từ tag trong JSON.')
    labels = {'trend_start': 'Xu hướng ở L1', 'trend_end': 'Xu hướng ở L50', 'trend_power': 'Độ cong',
              'ramp_step': 'Leo mỗi level', 'ramp_cap': 'Leo tối đa', 'valley_big': 'Hạ sau đỉnh lớn',
              'valley_hard': 'Hạ sau đỉnh Hard', 'peak_main': 'Đỉnh chính', 'peak_superhard': 'Đỉnh SuperHard',
              'peak_hard': 'Đỉnh Hard', 'peak_bump': 'Nhịp nhỏ'}
    with st.form('curve'):
        columns = st.columns(4)
        params = {k: columns[i % 4].number_input(label, 0., 100., float(p[k]), key='c:' + k)
                  for i, (k, label) in enumerate(labels.items())}
        params['main_peaks'] = st.multiselect('Level là đỉnh chính', list(dm.LEVELS), p['main_peaks'])
        params['bumps'] = st.multiselect('Level là nhịp khó nhỏ', list(dm.LEVELS), p['bumps'])
        name = st.text_input('Tên phiên bản mới', f"curve {len(param_versions('curve')) + 1}")
        if st.form_submit_button('Lưu thành phiên bản mới'):
            if dm.curve_errors(params) or not name.strip():
                st.error('Cần tên phiên bản và các tham số từ 0 trở lên.')
            else:
                save_version('curve', name.strip(), 'Designer', params)
                st.rerun()


def show_playtest():
    heading('Playtest', 'Mở workbook đã lưu để đối chiếu kết quả người chơi.')
    with sqlite3.connect(DB) as connection:
        workbooks = connection.execute('SELECT name, data FROM assets ORDER BY name').fetchall()
    if workbooks:
        for name, contents in workbooks:
            st.download_button(name, contents, file_name=name, key=f'playtest:{name}')
    else:
        st.info('Chưa có workbook. Bạn có thể lưu workbook playtest ở Data Center.')


def level_rows():
    wins = 100 - pd.to_numeric(compare['Bot thua %'])
    onboarding = (compare.Level <= 10) & (wins < 95)
    return compare[['Level', 'Tag', 'Mechanic mới', 'Designed', 'Bot v0']].assign(**{
        'Average win %': wins.round(2),
        'Trạng thái bot': compare['Trạng thái bot'],
        'Nhận xét': compare['Nhận xét'].mask(onboarding, 'Kiểm tra onboarding'),
    })


def show_bot():
    heading('Bot Simulator', 'Chạy lại JSON đã lưu hoặc bổ sung level mới.')
    stored = stored_sources()
    with st.container(border=True):
        selected = st.multiselect('Level đã lưu', sorted(stored), format_func=lambda n: f'Level {n:02d}')
        include_all = st.checkbox(f'Chạy lại toàn bộ {len(stored)} level đã lưu', disabled=not stored)
        files = st.file_uploader('Tệp level JSON', type=['json'], accept_multiple_files=True)
        deep = st.radio('Chế độ solver', ('Quick Test', 'Deep Solve'), horizontal=True) == 'Deep Solve'
        a, b, c, d = st.columns(4)
        runs = a.number_input('Runs / profile', 1, 1000, 30)
        tact = b.number_input('Seconds / move', .1, 30., 2.5)
        cap = c.number_input('Solver cap', 100, 1000000, 120000)
        secs = d.number_input('Solver seconds', 1, 300, 25)
    st.caption('Tỷ lệ thắng chỉ xuất hiện khi solver có lời giải qua kiểm tra replay và nhóm có lượt mô phỏng hợp lệ.')

    queue = [(f'Level {n:02d}', stored[n]) for n in (sorted(stored) if include_all else selected)]
    queue += [(file.name, file.getvalue()) for file in files]
    if st.button('Run bot', type='primary', disabled=not queue):
        bar = st.progress(0, text='Đang chạy bot')
        results = []
        for index, (name, source) in enumerate(queue, start=1):
            try:
                level, src = read_level(source)
                with tempfile.TemporaryDirectory() as tmp:
                    level_file = pathlib.Path(tmp) / 'level.json'
                    level_file.write_text(src, encoding='utf-8')
                    result = analyse(str(level_file), int(runs), float(tact),
                                     cap=int(cap), seconds=float(secs), deep=deep,
                                     prior_paths=stored_paths(level, src))
                save_level(level, src)
                save(result, src)
                results.append(result)
                route = result['solution_moves']
                if route is not None:
                    proof = 'đã chứng minh là ngắn nhất' if result['solver'] == 'exact' else f"chưa chắc ngắn nhất, cận dưới {result['moves_lower']}"
                    st.success(f'Level {level} · Đã tìm thấy lời giải trong {route} nước ({proof}).')
                elif result['solvable'] == 'UNSOLVABLE':
                    st.info(f'Level {level} · Đã xét hết các trạng thái: level không giải được.')
                elif result['solver'] == 'timeout':
                    st.info(f'Level {level} · Hết thời gian tìm, chưa biết có giải được không.')
                else:
                    st.info(f'Level {level} · Đã chạm giới hạn số trạng thái, chưa biết có giải được không.')
            except Exception as error:
                st.error(f'{name} · {error}')
            bar.progress(index / len(queue), text=f'Đã xử lý {index}/{len(queue)} tệp')
        if results:
            st.dataframe(pd.DataFrame(results), hide_index=True, column_config={
                'solution_moves': 'Số nước của lời giải tìm được',
                'min_moves': 'Số nước tối thiểu đã xác nhận',
                'moves_lower': 'Cận dưới đã chứng minh',
            })
            st.success('Đã lưu kết quả. Mở Overview để xem biểu đồ mới.')


def show_level_analysis():
    if latest.empty:st.info('Chưa có kết quả. Import CSV hoặc chạy bot.')
    else:
     n=st.selectbox('Level',latest.levelNumber.tolist()); versions=h[h.levelNumber==n].copy();versions['Predicted']=versions.apply(score,axis=1);r=versions.iloc[-1];a,b,c,d=st.columns(4);a.metric('Average win',f'{r.average_win:.1%}' if pd.notna(r.average_win) else '—');b.metric('Min moves',str(r.min_moves));c.metric('Density',f'{r.density:.1%}');d.metric('Predicted',str(r.Predicted));st.line_chart(versions.set_index('test_id')[['beginner_win','average_win','skilled_win']]*100);st.dataframe(versions[['test_id','tested_at','blocks','min_moves','average_moves','average_win','timeLimit','Predicted','solvable','result_version']],hide_index=True);st.json(r.dropna().to_dict());st.info('Nếu quá khó: kiểm tra đường thoát đầu tiên, bottleneck, arrow và chuỗi phụ thuộc. Nếu quá dễ: tăng phụ thuộc thay vì chỉ thêm block. Chỉ đổi một yếu tố mỗi lần.')


def edit_model():
    st.subheader('Experimental difficulty model');st.write('Score = 100 × tổng(feature × weight) / tổng weight. Feature chuẩn hóa 0–1. Số nước lấy từ lời giải ngắn nhất đã biết (solver hoặc replay). Level tutorial không tính điểm cơ chế. Không dùng để khẳng định win rate người thật.')
    names=['Bot failure: 1 − win (beginner, average ×2, skilled)','Route length: clamp((moves / exits − 1) / 2.5)','Time pressure: clamp(moves × tact / time limit)','Mechanic families in play / 3 (0 at tutorial levels)'];new=[st.slider(k,0,100,int(w)) for k,w in zip(names,weights)];
    if st.button('Save weights'):saveconfig('weights_v2',new);st.rerun()
    st.caption('Đây là điểm tham khảo, chưa hiệu chỉnh bằng playtest người thật. Các lượt mô phỏng dùng cách chọn nước khác nhau có thể cho tỷ lệ thắng và điểm khác nhau trên cùng một level.')

def show_data():
    heading('Data Center', 'Nhập kết quả bot, lưu workbook và xuất dữ liệu.')
    st.subheader('Import bot CSV');f=st.file_uploader('CSV từ sim.py (hỗ trợ dấu thập phân Việt Nam)',type=['csv']);
    if st.button('Import as new test versions',disabled=f is None):
     count=0
     try:
      for r in parse_csv(f.getvalue()):
       if r.get('solvable') and r.get('levelNumber') is not None:count+=save(r)
      st.success(f'Đã lưu {count} level. Level ngoài 1–50 được bỏ qua.')
     except Exception as e:st.error(str(e))
    st.subheader('Excel storage');x=st.file_uploader('Lưu bản sao workbook gốc',type=['xlsx']);
    if x and st.button('Save workbook copy'):
     with sqlite3.connect(DB) as c:c.execute('INSERT OR REPLACE INTO assets VALUES (?,?)',(x.name,x.getvalue()))
    with sqlite3.connect(DB) as c: assets=c.execute('SELECT name,data FROM assets').fetchall()
    for name,data in assets:st.download_button('Download '+name,data,file_name=name,key=name)
    if len(latest):
     buf=io.BytesIO()
     with pd.ExcelWriter(buf,engine='openpyxl') as w:
      latest.to_excel(w,sheet_name='Bot Result',index=False);h.to_excel(w,sheet_name='Test History',index=False);compare.to_excel(w,sheet_name='Comparison',index=False);pd.DataFrame([dict(v,kind=k,params=json.dumps(v['params'])) for k in ('formula','curve') for v in param_versions(k)]).to_excel(w,sheet_name='Versions',index=False)
      old_target=config('target',None)
      if old_target:pd.DataFrame({'Level':range(1,51),'Target':old_target}).to_excel(w,sheet_name='Old Target',index=False)
     st.download_button('Export analysis XLSX',buf.getvalue(),'Meowgical_Analysis.xlsx');st.download_button('Export Bot CSV (VN)',latest.to_csv(index=False,decimal=',').encode('utf-8-sig'),'bot_lab.csv');st.dataframe(latest,hide_index=True)
    with sqlite3.connect(DB) as connection:
     snapshot = connection.serialize()
    st.download_button('Tải bản sao SQLite',snapshot,'lab.sqlite3')


compare = comparison()

with st.sidebar:
    st.html('<div class="lab-brand"><span class="lab-mark" aria-hidden="true">✦</span>'
            '<div><strong>Meowgical Lab</strong><small>Level Design Workspace</small></div></div>')

nav = st.navigation({
    'WORKSPACE': [
        st.Page(show_overview, title='Overview', icon=':material/space_dashboard:', default=True),
        st.Page(show_level_manager, title='Level Manager', icon=':material/view_list:', url_path='levels'),
        st.Page(show_bot, title='Bot Simulator', icon=':material/smart_toy:', url_path='bot'),
        st.Page(show_difficulty_curve, title='Difficulty Curve', icon=':material/show_chart:', url_path='curve'),
        st.Page(show_playtest, title='Playtest', icon=':material/sports_esports:', url_path='playtest'),
    ],
    'FILES': [
        st.Page(show_data, title='Data Center', icon=':material/folder_open:', url_path='data'),
    ],
})
nav.run()
