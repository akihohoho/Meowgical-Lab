import streamlit as st
import altair as alt
import pandas as pd
import json, sqlite3, tempfile, io, pathlib, os
from sim import RESULT_VERSION, analyse
st.set_page_config(page_title='Meowgical Level Lab',page_icon='🐾',layout='wide')
ROOT=pathlib.Path(__file__).parent
DB=pathlib.Path(os.environ.get('LAB_DB_PATH', ROOT/'lab.sqlite3'))
with sqlite3.connect(DB) as c:
 c.execute('CREATE TABLE IF NOT EXISTS tests (id INTEGER PRIMARY KEY, level INTEGER, stamp TEXT DEFAULT CURRENT_TIMESTAMP, result TEXT, source TEXT)')
 c.execute('CREATE TABLE IF NOT EXISTS config (key TEXT PRIMARY KEY, value TEXT)')
 c.execute('CREATE TABLE IF NOT EXISTS assets (name TEXT PRIMARY KEY, data BLOB)')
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
def history():
 with sqlite3.connect(DB) as c: rows=c.execute('SELECT id,level,stamp,result FROM tests ORDER BY id').fetchall()
 items = []
 for i, n, t, raw in rows:
    result = json.loads(raw)
    result.setdefault('result_version', 'legacy')
    if result['result_version'] != RESULT_VERSION and result.get('solvable') != 'SOLVABLE':
        for profile in ('beginner', 'average', 'skilled'):
            result[profile + '_win'] = None
        result['mc_win'] = None
    items.append(dict(result, test_id=i, levelNumber=n, tested_at=t))
 return pd.DataFrame(items)


def stored_sources():
    with sqlite3.connect(DB) as connection:
        return dict(connection.execute(
            'SELECT level, source FROM tests WHERE source IS NOT NULL ORDER BY id'
        ).fetchall())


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
TARGET=[12,16,20,25,32,56,16,25,32,39,30,58,45,90,18,42,8,23,62,42,35,38,58,79,20,31,39,48,65,38,49,58,64,83,23,35,45,53,69,42,53,62,69,87,26,43,72,58,98,48]
HARD=[12,19,29,39,47]; SH=[14,24,34,44,49]; TUTOR={7:'Arrow',15:'Layer',25:'Ice',35:'Magic',45:'Key/Lock'}
weights=config('weights',[30,25,20,15,10]); target=config('target',TARGET)
tag_options=['Normal','Hard','Super Hard']
tags=config('designer_tags',['Super Hard' if n in SH else 'Hard' if n in HARD else 'Normal' for n in range(1,51)])
def features(r):
 def v(k):
  x=r.get(k);return float(x) if x is not None and pd.notna(x) else None
 win=v('average_win'); moves=v('min_moves'); exits=v('required_exits'); den=v('density'); b=v('blocks'); tm=v('timeLimit'); tact=v('tact'); avg=v('average_moves')
 return [None if win is None else 1-win,None if moves is None or not exits else min(1,max(0,(moves/exits-1)/2)),None if den is None else min(1,den),None if not tm or tact is None or avg is None else min(1,avg*tact/tm),None if not b else min(1,sum(v(k) or 0 for k in ['arrow','layer','ice','magic','lock'])/b)]
def score(r):
 if r.get('solvable') != 'SOLVABLE' or pd.isna(r.get('average_win')): return None
 f=features(r); pairs=[(a,w) for a,w in zip(f,weights) if a is not None and w>0]; return round(100*sum(a*w for a,w in pairs)/sum(w for a,w in pairs),2) if pairs else None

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


def difficulty_chart(height):
    curve = pd.DataFrame({'Level': range(1, 51), 'Designer target': target})
    json_labels = {'Easy': 'Easy', 'Hard': 'Hard', 'SuperHard': 'Super Hard'}
    json_tiers = {'Easy': 0, 'Hard': 50, 'Super Hard': 100}
    curve['JSON label'] = curve.Level.map({
        n: json_labels.get(json.loads(source).get('difficulty'))
        for n, source in stored_sources().items()
    })
    curve['JSON difficulty'] = curve['JSON label'].map(json_tiers)
    if not latest.empty:
        results = latest.set_index('levelNumber')
        curve['Bot estimate'] = curve.Level.map(results['Predicted'])
        curve['Bot failure %'] = 100 * (1 - curve.Level.map(results['average_win']))

    names = ['JSON difficulty', 'Designer target', 'Bot estimate', 'Bot failure %']
    colors = ['#2359b8', '#7649c5', '#16817a', '#b16628']
    dashes = ['9 3 2 3', '', '5 3', '2 3']
    curves = [
        dict(name=name, color=color, dash=dash,
             scores=[None if pd.isna(value) else float(value)
                     for value in curve.get(name, [None] * len(curve))])
        for name, color, dash in zip(names, colors, dashes)
    ]
    from streamlit.components.v1 import html
    payload = json.dumps(curves)
    html("""
    <style>
      body { margin:0; color:#51485e; font:14px system-ui,sans-serif }
      nav { display:flex; flex-wrap:wrap; gap:4px 10px; padding:4px 0 10px }
      button { background:transparent; border:1px solid transparent; border-radius:5px;
               color:inherit; cursor:pointer; font:inherit; padding:4px 6px }
      button[aria-pressed=true] { border-color:currentColor; font-weight:700 }
      svg { display:block; width:100%; overflow:visible }
      .curve { cursor:pointer; transition:opacity .15s }
    </style>
    <nav aria-label="Chọn đường biểu đồ"></nav>
    <svg role="img" aria-label="Độ khó level theo JSON, điểm mục tiêu và kết quả bot"></svg>
    <script>
    const series = """ + payload + """;
    const nav = document.querySelector('nav');
    const svg = document.querySelector('svg');
    const height = """ + str(height) + """;
    const ns = 'http://www.w3.org/2000/svg';
    let selected = null;
    const groups = [];
    const buttons = [];
    function append(parent, tag, attributes, label) {
      const element = document.createElementNS(ns, tag);
      Object.entries(attributes).forEach(([name, value]) => element.setAttribute(name, value));
      if (label) element.textContent = label;
      parent.append(element);
      return element;
    }
    function focusCurve(index) {
      selected = index;
      groups.forEach(({group, line}, i) => {
        group.style.opacity = index === null || index === i ? '1' : '.17';
        line.setAttribute('stroke-width', index === i ? '4.5' : '2.5');
        buttons[i].setAttribute('aria-pressed', index === i);
      });
      if (index !== null) svg.append(groups[index].group);
    }
    series.forEach(({name, color}, index) => {
      const button = document.createElement('button');
      button.textContent = '● ' + name;
      button.style.color = color;
      button.onclick = () => focusCurve(selected === index ? null : index);
      nav.append(button);
      buttons.push(button);
    });
    function draw() {
      const width = Math.max(300, svg.clientWidth);
      const left = 35, right = width - 76, top = 16, bottom = height - 30;
      svg.setAttribute('viewBox', `0 0 ${width} ${height}`);
      svg.style.height = height + 'px';
      svg.replaceChildren();
      groups.length = 0;
      const x = index => left + index / 49 * (right - left);
      const y = score => bottom - score / 100 * (bottom - top);
      const label = (value, px, py, anchor) => append(svg, 'text',
        {x:px, y:py, fill:'currentColor', 'font-size':11, 'text-anchor':anchor}, value);
      for (let value = 0; value <= 100; value += 20) {
        append(svg, 'line', {x1:left, x2:right, y1:y(value), y2:y(value), stroke:'#e4deeb'});
        label(value.toString(), left - 7, y(value) + 4, 'end');
      }
      ['Easy', 'Hard', 'Super Hard'].forEach((tier, index) =>
        label(tier, right + 7, y(index * 50) + 4, 'start'));
      [0, 9, 19, 29, 39, 49].forEach(index =>
        label((index + 1).toString(), x(index), bottom + 20, 'middle'));
      series.forEach(({name, color, dash, scores}, index) => {
        const group = append(svg, 'g', {class:'curve', 'aria-label':name});
        let path = '', connected = false;
        scores.forEach((score, level) => {
          if (score === null) { connected = false; return; }
          path += `${connected ? 'L' : 'M'} ${x(level)} ${y(score)} `;
          connected = true;
        });
        const line = append(group, 'path', {d:path, fill:'none', stroke:color, 'stroke-dasharray':dash,
                                            'pointer-events':'none'});
        const hit = append(group, 'path', {d:path, fill:'none', stroke:'transparent', 'stroke-width':12,
                                           'pointer-events':'stroke'});
        hit.onclick = () => focusCurve(index);
        scores.forEach((score, level) => {
          if (score === null) return;
          const point = append(group, 'circle', {cx:x(level), cy:y(score), r:5, fill:'transparent'});
          const value = index === 0 ? ['Easy', 'Hard', 'Super Hard'][score / 50] :
            score.toFixed(1) + (index === 3 ? '%' : '');
          append(point, 'title', {}, `Level ${level + 1} · ${name} · ${value}`);
          point.onclick = () => focusCurve(index);
        });
        svg.ondblclick = () => focusCurve(null);
        groups.push({group, line});
      });
      focusCurve(selected);
    }
    new ResizeObserver(draw).observe(document.body);
    draw();
    </script>
    """, height=height + 80)
    st.caption('Bấm vào đường hoặc tên trong chú giải để làm nổi bật. Bấm đúp trên biểu đồ để hiện rõ tất cả.')


def show_overview():
    heading('Project overview', 'Meowgical Blocks · Level design & balancing')
    for column, metric in zip(st.columns(4), [
        ('Levels tested', f'{len(latest)}/50'),
        ('Solvable', int(latest.solvable.eq('SOLVABLE').sum()) if len(latest) else 0),
        ('Test versions', len(h)),
        ('Super Hard (JSON)', sum(json.loads(source).get('difficulty') == 'SuperHard'
                                 for source in stored_sources().values())),
    ]):
        column.metric(*metric, border=True)
    with st.container(border=True):
        st.subheader('Difficulty progression')
        difficulty_chart(310)
        st.caption('Designer target do bạn đặt. Bot estimate và Bot failure % chỉ có ở level đã test.')
    st.subheader('Level status')
    st.dataframe(level_rows(), hide_index=True, width='stretch', height=360)


def show_level_manager():
    heading('Level Manager', 'Chỉnh Difficulty Tag và Target Score cho 50 level.')
    edit_designer_difficulty()
    with st.expander('Kết quả bot và lịch sử theo level'):
        show_level_analysis()


def show_difficulty_curve():
    heading('Difficulty Curve', 'So sánh đường mục tiêu với chỉ số mô phỏng của bot.')
    with st.container(border=True):
        difficulty_chart(420)
    with st.expander('Trọng số mô hình dự đoán'):
        edit_model()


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
    rows=[]
    for n in range(1,51):
     rr=latest[latest.levelNumber==n] if len(latest) else pd.DataFrame();r=rr.iloc[0] if len(rr) else {}; w=r.get('average_win'); p=r.get('Predicted'); status='Chưa test' if not len(rr) else 'Kiểm tra solver' if r.get('solvable')!='SOLVABLE' else 'Kiểm tra onboarding' if n<=10 and pd.notna(w) and w<.95 else 'Lệch target — xem xét' if pd.notna(p) and abs(p-target[n-1])>20 else 'Tạm ổn'
     rows.append({'Level':n,'Tag':tags[n-1],'Tutorial':TUTOR.get(n,''),'Target':target[n-1],'Predicted':p,'Average win %':round(w*100,2) if pd.notna(w) else None,'Status':status})
    return pd.DataFrame(rows)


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

    sources = [(f'Level {n:02d}', stored[n]) for n in (sorted(stored) if include_all else selected)]
    sources += [(file.name, file.getvalue()) for file in files]
    if st.button('Run bot', type='primary', disabled=not sources):
        bar = st.progress(0, text='Đang chạy bot')
        results = []
        for index, (name, source) in enumerate(sources, start=1):
            try:
                src = source.decode('utf-8-sig') if isinstance(source, bytes) else source
                level = int(json.loads(src)['levelNumber'])
                if not 1 <= level <= 50:
                    raise ValueError('Level number phải từ 1 đến 50')
                with tempfile.TemporaryDirectory() as tmp:
                    level_file = pathlib.Path(tmp) / 'level.json'
                    level_file.write_text(src, encoding='utf-8')
                    result = analyse(str(level_file), int(runs), float(tact),
                                     cap=int(cap), seconds=float(secs), deep=deep,
                                     prior_paths=stored_paths(level, src))
                save(result, src)
                results.append(result)
                route = result['solution_moves']
                if route is not None:
                    st.success(f'Level {level} · Đã tìm thấy lời giải trong {route} nước.')
                elif result['solvable'] == 'UNSOLVABLE':
                    st.info(f'Level {level} · Đã xét hết mà chưa tìm được lời giải.')
                elif result['solver'] == 'timeout':
                    st.info(f'Level {level} · Hết thời gian tìm kiếm.')
                else:
                    st.info(f'Level {level} · Đã chạm giới hạn số trạng thái.')
            except Exception as error:
                st.error(f'{name} · {error}')
            bar.progress(index / len(sources), text=f'Đã xử lý {index}/{len(sources)} tệp')
        if results:
            st.dataframe(pd.DataFrame(results), hide_index=True, column_config={
                'solution_moves': 'Số nước của lời giải tìm được',
                'min_moves': 'Số nước tối thiểu đã xác nhận',
            })
            st.success('Đã lưu kết quả. Mở Overview để xem biểu đồ mới.')


def show_level_analysis():
    if latest.empty:st.info('Chưa có kết quả. Import CSV hoặc chạy bot.')
    else:
     n=st.selectbox('Level',latest.levelNumber.tolist()); versions=h[h.levelNumber==n].copy();versions['Predicted']=versions.apply(score,axis=1);r=versions.iloc[-1];a,b,c,d=st.columns(4);a.metric('Average win',f'{r.average_win:.1%}' if pd.notna(r.average_win) else '—');b.metric('Min moves',str(r.min_moves));c.metric('Density',f'{r.density:.1%}');d.metric('Predicted',str(r.Predicted));st.line_chart(versions.set_index('test_id')[['beginner_win','average_win','skilled_win']]*100);st.dataframe(versions[['test_id','tested_at','blocks','min_moves','average_moves','average_win','timeLimit','Predicted','solvable','result_version']],hide_index=True);st.json(r.dropna().to_dict());st.info('Nếu quá khó: kiểm tra đường thoát đầu tiên, bottleneck, arrow và chuỗi phụ thuộc. Nếu quá dễ: tăng phụ thuộc thay vì chỉ thêm block. Chỉ đổi một yếu tố mỗi lần.')


def edit_model():
    st.subheader('Experimental difficulty model');st.write('Score = 100 × tổng(feature × weight) / tổng weight có dữ liệu. Feature chuẩn hóa 0–1; thiếu dữ liệu sẽ bỏ trọng số tương ứng. Không dùng để khẳng định win rate người thật.')
    names=['Bot failure (1 − average win)','Extra optimal moves: clamp((min moves / exits − 1)/2)','Density','Time usage (average moves × tact / limit)','Mechanic count / blocks (clamped)'];new=[st.slider(k,0,100,int(w)) for k,w in zip(names,weights)];
    if st.button('Save weights'):saveconfig('weights',new);st.rerun()
    st.caption('Đây là điểm tham khảo, chưa hiệu chỉnh bằng playtest người thật. Các lượt mô phỏng dùng cách chọn nước khác nhau có thể cho tỷ lệ thắng và điểm khác nhau trên cùng một level.')

def edit_designer_difficulty():
    with st.form('designer_difficulty'):
     t=st.data_editor(pd.DataFrame({'Level':range(1,51),'Tag':tags,'Target':target}),disabled=['Level'],hide_index=True,width='stretch',height=460,column_config={'Tag':st.column_config.SelectboxColumn(options=tag_options,required=True),'Target':st.column_config.NumberColumn(min_value=0,max_value=100,required=True)})
     if st.form_submit_button('Save designer difficulty'):
      if t.Tag.isin(tag_options).all() and t.Target.between(0,100).all():
       with sqlite3.connect(DB) as c:
        c.executemany('INSERT OR REPLACE INTO config VALUES (?,?)',[('designer_tags',json.dumps(t.Tag.tolist())),('target',json.dumps(t.Target.tolist()))])
       st.rerun()
      else:
       st.error('Mỗi level cần có tag và target từ 0 đến 100.')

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
      latest.to_excel(w,sheet_name='Bot Result',index=False);h.to_excel(w,sheet_name='Test History',index=False);pd.DataFrame({'Level':range(1,51),'Target':target}).to_excel(w,sheet_name='Target Curve',index=False)
     st.download_button('Export analysis XLSX',buf.getvalue(),'Meowgical_Analysis.xlsx');st.download_button('Export Bot CSV (VN)',latest.to_csv(index=False,decimal=',').encode('utf-8-sig'),'bot_lab.csv');st.dataframe(latest,hide_index=True)
    with sqlite3.connect(DB) as connection:
     snapshot = connection.serialize()
    st.download_button('Tải bản sao SQLite',snapshot,'lab.sqlite3')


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
