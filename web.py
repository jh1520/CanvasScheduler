"""eClass 과제 캘린더 웹 화면

실행: python web.py  →  브라우저에서 http://127.0.0.1:5000
- 다가오는 과제와 남은 기간, 날짜 미정 과제, 제외한 항목 수를 보여 줌
- [지금 업데이트] 버튼을 누르면 scheduler.sync()로 구글 캘린더에 등록함
- 내 PC에서만 열리도록 127.0.0.1에만 띄움 (토큰이 들어 있는 프로그램이라 외부 접속 막음)
"""
import datetime
import threading

from flask import Flask, redirect, render_template_string, url_for

import scheduler

app = Flask(__name__)
updateLock = threading.Lock()
lastRun = {'time': None, 'created': [], 'updated': [], 'existing': 0, 'error': None, 'log': []}

WEEKDAYS = ['월', '화', '수', '목', '금', '토', '일']

PAGE = """<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>eClass 과제 캘린더</title>
<style>
  :root {
    --bg: #f6f6f3; --card: #ffffff; --ink: #1d1d1b; --muted: #6b6b66; --line: #e4e3de;
    --accent: #d9480f; --accent-soft: #fdeee6; --warn: #b42318; --warn-soft: #fdecea;
    --ok: #2b7a3d; --ok-soft: #e7f4ea; --tag: #f0efea;
  }
  @media (prefers-color-scheme: dark) {
    :root {
      --bg: #161615; --card: #1f1f1d; --ink: #ecebe6; --muted: #a3a29c; --line: #34332f;
      --accent: #ff8a4c; --accent-soft: #3a2418; --warn: #ff8a80; --warn-soft: #3b1d1b;
      --ok: #7fd18f; --ok-soft: #1c3322; --tag: #2b2a27;
    }
  }
  * { box-sizing: border-box; }
  body { margin: 0; background: var(--bg); color: var(--ink);
         font: 15px/1.55 "Pretendard", "Apple SD Gothic Neo", "Malgun Gothic", system-ui, sans-serif; }
  main { max-width: 880px; margin: 0 auto; padding: 32px 16px 48px; }
  header { display: flex; flex-wrap: wrap; gap: 16px; align-items: flex-end; justify-content: space-between; }
  h1 { margin: 0; font-size: 26px; letter-spacing: -0.02em; }
  .sub { margin: 4px 0 0; color: var(--muted); }
  form { margin: 0; }
  button { border: 0; border-radius: 10px; padding: 11px 18px; font: inherit; font-weight: 600;
           background: var(--accent); color: #fff; cursor: pointer; }
  button[disabled] { opacity: .6; cursor: wait; }
  .card { background: var(--card); border: 1px solid var(--line); border-radius: 14px; padding: 18px 20px; margin-top: 20px; }
  .card h2 { margin: 0 0 12px; font-size: 16px; }
  .run { border-left: 4px solid var(--ok); }
  .run.error { border-left-color: var(--warn); background: var(--warn-soft); }
  .run p { margin: 0; }
  .run ul { margin: 8px 0 0; padding-left: 18px; }
  details { margin-top: 8px; color: var(--muted); }
  pre { margin: 8px 0 0; white-space: pre-wrap; font-size: 13px; }
  table { width: 100%; border-collapse: collapse; }
  th { text-align: left; font-size: 13px; color: var(--muted); font-weight: 500; padding: 0 8px 8px; border-bottom: 1px solid var(--line); white-space: nowrap; }
  td { padding: 10px 8px; border-bottom: 1px solid var(--line); vertical-align: top; }
  tr:last-child td { border-bottom: 0; }
  .dday { font-weight: 700; white-space: nowrap; }
  .soon .dday { color: var(--accent); }
  .soon { background: var(--accent-soft); }
  .when { white-space: nowrap; color: var(--muted); font-variant-numeric: tabular-nums; }
  .course { white-space: nowrap; }
  .tag { display: inline-block; font-size: 12px; padding: 1px 8px; border-radius: 999px; background: var(--tag); color: var(--muted); white-space: nowrap; }
  .tag.lock { background: var(--accent-soft); color: var(--accent); }
  .empty { color: var(--muted); margin: 0; }
  a.task { color: inherit; text-decoration: none; border-bottom: 1px dashed var(--muted); }
  a.task:hover { color: var(--accent); border-bottom: 1px solid var(--accent); }
  .excluded { margin-top: 0; color: var(--ink); }
  .excluded summary { cursor: pointer; font-weight: 600; font-size: 16px; }
  .excluded summary span { font-weight: 400; color: var(--muted); font-size: 14px; }
  .excluded table { margin-top: 12px; }
  .meta { display: flex; flex-wrap: wrap; gap: 8px 20px; color: var(--muted); font-size: 13px; margin-top: 20px; }
  @media (max-width: 600px) {
    .list th:nth-child(2), .list td:nth-child(2) { display: none; }
    .course { white-space: normal; }
  }
</style>
</head>
<body>
{# 과제 이름을 누르면 새 탭에서 그 과제의 eClass 페이지가 열림 (주소가 없으면 글자만) #}
{% macro link(name, url) %}{% if url %}<a class="task" href="{{ url }}" target="_blank" rel="noopener" title="eClass에서 열기">{{ name }}</a>{% else %}{{ name }}{% endif %}{% endmacro %}
<main>
  <header>
    <div>
      <h1>eClass 과제 캘린더</h1>
      <p class="sub">다가오는 과제 {{ rows|length }}개</p>
    </div>
    <form method="post" action="{{ url_for('update') }}" onsubmit="this.querySelector('button').disabled=true; this.querySelector('button').textContent='업데이트 중…';">
      <button type="submit">지금 업데이트</button>
    </form>
  </header>

  {% if fetchError %}
  <section class="card run error"><p>{{ fetchError }}</p></section>
  {% endif %}

  {% if lastRun.time %}
  <section class="card run {{ 'error' if lastRun.error }}">
    {% if lastRun.error %}
      <p><strong>{{ lastRun.time }} 업데이트 실패</strong></p>
      <p>{{ lastRun.error }}</p>
    {% else %}
      <p><strong>{{ lastRun.time }} 업데이트 완료</strong> · 새로 등록 {{ lastRun.created|length }}개 · 기한 변경 {{ lastRun.updated|length }}개 · 이미 있음 {{ lastRun.existing }}개</p>
      {% if lastRun.created or lastRun.updated %}
      <ul>{% for title in lastRun.created %}<li>새로 등록: {{ title }}</li>{% endfor %}{% for title in lastRun.updated %}<li>기한 변경: {{ title }}</li>{% endfor %}</ul>
      {% endif %}
    {% endif %}
    {% if lastRun.log %}
    <details><summary>실행 기록</summary><pre>{{ lastRun.log|join('\n') }}</pre></details>
    {% endif %}
  </section>
  {% endif %}

  <section class="card">
    <h2>다가오는 과제</h2>
    {% if rows %}
    <table class="list">
      <thead><tr><th>남은 기간</th><th>마감</th><th>과목</th><th>과제</th></tr></thead>
      <tbody>
      {% for r in rows %}
        <tr class="{{ 'soon' if r.soon }}">
          <td class="dday">{{ r.dday }}</td>
          <td class="when">{{ r.when }}</td>
          <td class="course">{{ r.course }}</td>
          <td>{{ link(r.name, r.url) }} {% if r.lock %}<span class="tag lock">종료일 기준</span>{% endif %}</td>
        </tr>
      {% endfor %}
      </tbody>
    </table>
    {% else %}
    <p class="empty">앞으로 남은 과제가 없어요.</p>
    {% endif %}
  </section>

  {% if undated %}
  <section class="card">
    <h2>날짜 미정 ({{ undated|length }}개, 캘린더에 넣지 않음)</h2>
    <table><tbody>
      {% for course, name, url in undated %}<tr><td class="course">{{ course }}</td><td>{{ link(name, url) }}</td></tr>{% endfor %}
    </tbody></table>
  </section>
  {% endif %}

  {% if skipped and (skipped['items'] or skipped['inClass']) %}
  <section class="card">
    <details class="excluded">
      <summary>제외한 항목 {{ skipped['items']|length + skipped['inClass']|length }}개 <span>· 캘린더에 넣지 않음, 눌러서 보기</span></summary>
      <table>
        <thead><tr><th>과목</th><th>과제</th><th>제외 이유</th></tr></thead>
        <tbody>
        {% for course, name, url in skipped['items'] %}<tr><td class="course">{{ course }}</td><td>{{ link(name, url) }}</td><td><span class="tag">성적·시험</span></td></tr>{% endfor %}
        {% for course, name, url in skipped['inClass'] %}<tr><td class="course">{{ course }}</td><td>{{ link(name, url) }}</td><td><span class="tag">수업 중 퀴즈</span></td></tr>{% endfor %}
        </tbody>
      </table>
    </details>
  </section>
  {% endif %}

  <div class="meta"><span>화면 기준 {{ now }}</span></div>
</main>
</body>
</html>
"""


def toRow(a, now):
    """과제 하나를 표의 한 줄로 바꿈"""
    days = (a['date'].date() - now.date()).days
    dday = '오늘' if days == 0 else '내일' if days == 1 else f'D-{days}'
    when = f"{a['date']:%m/%d}({WEEKDAYS[a['date'].weekday()]}) {a['date']:%H:%M}"
    return {'dday': dday, 'soon': days <= 1, 'when': when, 'course': a['course'],
            'name': a['name'], 'lock': a['kind'] == 'lock', 'url': a.get('url')}


def explain(error):
    """자주 나는 에러를 알아보기 쉬운 안내로 바꿈"""
    text = str(error)
    if 'credentials.json' in text:
        return 'credentials.json 파일이 없어요. 구글 클라우드에서 받은 인증 파일을 이 폴더에 넣어 주세요.'
    if 'invalid_grant' in text or 'expired' in text.lower():
        return ('구글 로그인이 만료됐어요. 폴더의 token.pickle 파일을 지우고, 터미널에서 python scheduler.py를 실행해 다시 로그인한 뒤 '
                f'업데이트해 주세요. ({text})')
    return f'{type(error).__name__}: {text}'


@app.get('/')
def index():
    now = datetime.datetime.now(scheduler.KST)
    rows, undated, skipped, fetchError = [], [], None, None
    try:
        assignments, undated, skipped = scheduler.getAssignments(includePast=False)
        rows = [toRow(a, now) for a in assignments]
    except Exception as error:  # eClass 접속 실패도 화면에 보여 줌
        fetchError = f'eClass에서 과제를 가져오지 못했어요. {explain(error)}'
    return render_template_string(PAGE, rows=rows, undated=undated, skipped=skipped, fetchError=fetchError,
                                  lastRun=lastRun, now=f'{now:%m/%d %H:%M}')


@app.post('/update')
def update():
    if not updateLock.acquire(blocking=False):  # 버튼을 두 번 눌러도 한 번만 실행
        return redirect(url_for('index'))
    log = []
    try:
        result = scheduler.sync(log=log.append)
        lastRun.update(created=[scheduler.eventTitle(a) for a in result['created']],
                       updated=[scheduler.eventTitle(a) for a in result['updated']],
                       existing=len(result['existing']), error=None)
    except Exception as error:
        lastRun.update(created=[], updated=[], existing=0, error=explain(error))
    finally:
        lastRun.update(time=f"{datetime.datetime.now(scheduler.KST):%m/%d %H:%M}", log=log)
        updateLock.release()
    return redirect(url_for('index'))


if __name__ == '__main__':
    print('브라우저에서 http://127.0.0.1:5000 열기. 끝내려면 Ctrl+C')
    app.run(host='127.0.0.1', port=5000)
