from canvasapi import Canvas
from canvasapi.exceptions import CanvasException
import datetime
import html
import re
import sys
import Keys

# 한국 시간 (한국은 서머타임이 없어서 +9시간 고정으로 충분함)
KST = datetime.timezone(datetime.timedelta(hours=9), 'KST')

# 캘린더에서 뺄 과제: 이름이 이 말로 끝나는 항목 (시험, 성적 입력용 칸)
# 이름 중간에만 '고사'가 들어간 과제는 제출물일 수 있어서 남김
EXCLUDE_NAME_ENDINGS = ('고사', '성적')

# 일정 메모에 넣을 과제 설명의 최대 글자 수 (넘으면 잘라 내고 eClass 주소를 남김)
MEMO_LIMIT = 1000

# 어떤 날짜를 썼는지 일정 제목 뒤에 붙일 표시
# 열리는 시각(unlock_at)만 있는 항목은 수업 중 퀴즈라서 캘린더에 넣지 않음
TAGS = {
    'due': '',                  # 마감일을 지정한 과제
    'lock': ' (종료일 기준)',    # 마감일 없이 제출 종료만 걸린 과제
}


def parseDate(text):
    """Canvas의 UTC 시간 문자열(예: 2026-01-01T14:59:59Z)을 한국 시간으로 변환"""
    if not text:
        return None
    utc = datetime.datetime.fromisoformat(text.replace('Z', '+00:00'))
    return utc.astimezone(KST)


def pickDate(assignment):
    """마감일 → 제출 종료일 → 열리는 시각 순서로, 처음 있는 날짜를 사용"""
    for field, kind in (('due_at', 'due'), ('lock_at', 'lock'), ('unlock_at', 'unlock')):
        date = parseDate(getattr(assignment, field, None))
        if date:
            return date, kind
    return None, None


def shortName(courseName):
    """eClass 과목 이름을 일정 제목에 쓰기 좋게 줄임
    '과목명 01분반_...' → '과목명'
    '[OO센터] 202n년 교육명 nn분반(...)' → '교육명' (비교과 과목의 기관 표시와 연도 등 뺌)"""
    short = re.sub(r'[\s_]*\(?\d+분반.*$', '', courseName)   # 분반 번호부터 뒤를 잘라 냄
    short = re.sub(r'^\s*[\[(][^\])]*[\])]\s*', '', short)   # 맨 앞 [OO센터], (OO센터) 표시
    short = re.sub(r'^\d{4}(년|-\d)\s*', '', short)          # 맨 앞 '202n년', '202n-n' 같은 연도·학기
    short = short.strip(' _')
    return short or courseName


def memoText(assignment):
    """eClass 과제 설명(HTML)을 캘린더 메모용 글자로 바꾸고, 끝에 과제 페이지 주소를 붙임"""
    text = getattr(assignment, 'description', None) or ''
    text = re.sub(r'(?i)<br\s*/?>|</p>|</div>|</li>|</h\d>', '\n', text)  # 줄이 바뀌는 태그는 줄바꿈으로
    text = re.sub(r'<[^>]+>', '', text)                                  # 나머지 HTML 태그는 지움
    text = html.unescape(text).replace('\xa0', ' ')                      # &nbsp; 같은 기호를 글자로
    text = '\n'.join(line.strip() for line in text.splitlines() if line.strip())
    if len(text) > MEMO_LIMIT:
        text = text[:MEMO_LIMIT].rstrip() + '…'

    url = getattr(assignment, 'html_url', None)
    if url:
        text = (text + '\n\n' if text else '') + f'eClass: {url}'
    return text


def getAssignments(includePast=False):
    API_URL, API_KEY = Keys.getAPIinfo()
    canvas = Canvas(API_URL, API_KEY)
    now = datetime.datetime.now(KST)

    assignments = []  # 캘린더에 넣을 과제
    undated = []      # 날짜 정보가 하나도 없는 과제
    skipped = {'items': [], 'inClass': []}  # 제외한 성적·시험 항목, 수업 중 항목 (과목, 과제 이름)

    # 원본: get_upcoming_events() → 마감일(due_at)이 있는 과제만 나옴
    # 개선: 이번 학기 교과/ 비교과 과목을 모두 돌면서 과제 목록을 직접 가져옴
    for course in canvas.get_courses(enrollment_state='active'):
        label = shortName(getattr(course, 'name', str(course.id)))
        try:
            courseAssignments = list(course.get_assignments())
        except CanvasException as error:
            print('과제를 가져오지 못한 과목:', label, error)
            continue

        for a in courseAssignments:
            if a.name.strip().endswith(EXCLUDE_NAME_ENDINGS):
                skipped['items'].append((label, a.name))
                continue

            date, kind = pickDate(a)
            if kind == 'unlock':  # 열리는 시각만 있음 = 수업 시간에 하는 항목
                skipped['inClass'].append((label, a.name))
                continue
            if date is None:
                undated.append((label, a.name))
            elif includePast or date >= now:
                assignments.append({'id': str(a.id), 'course': label, 'name': a.name,
                                    'date': date, 'kind': kind, 'memo': memoText(a)})

    assignments.sort(key=lambda x: x['date'])
    return assignments, undated, skipped


def grabExisting(googCalendar):
    """구글 캘린더에 앞으로 일정을 과제 번호별, 이름별로 정리
    개선: 일정에 저장해 둔 eClass 과제 번호로 어느 과제의 일정인지 찾아 변경"""
    byId, byName = {}, {}
    for event in googCalendar.getEvents():
        # 원본 버그: 캘린더에 앞으로의 일정이 없으면 getEvents()가 문자열을 돌려줘서 여기서 멈춤
        if not isinstance(event, dict):
            continue
        eclassId = event.get('extendedProperties', {}).get('private', {}).get('eclassId')
        if eclassId:
            byId[eclassId] = event
        elif event.get('description'):
            byName[event['description']] = event  # 과제 번호를 저장하기 전에 등록한 일정
    return byId, byName


def eventTitle(a):
    """캘린더 일정 제목: '[과목] 과제 이름 마감 (종료일 기준)'"""
    return f"[{a['course']}] {a['name']} 마감{TAGS[a['kind']]}"


def isChanged(event, a):
    """이미 있는 일정과 eClass 과제의 마감 시각이나 제목이 달라졌는지 확인"""
    endText = event.get('end', {}).get('dateTime')
    if not endText:
        return True
    end = datetime.datetime.fromisoformat(endText.replace('Z', '+00:00'))
    return abs((end - a['date']).total_seconds()) >= 60 or event.get('summary') != eventTitle(a)


def sync(dryRun=False, includePast=False, log=print):
    """eClass 과제를 가져와 구글 캘린더에 등록하고 결과를 돌려줌 (터미널과 웹 화면 함께 씀)"""
    assignments, undated, skipped = getAssignments(includePast)
    result = {'assignments': assignments, 'undated': undated, 'skipped': skipped,
              'created': [], 'updated': [], 'existing': []}
    log(f"제외: 성적·시험 항목 {len(skipped['items'])}개, 수업 중 항목(열리는 시각만 있음) {len(skipped['inClass'])}개")

    if dryRun:
        log(f'\n[테스트 모드] 캘린더에 등록할 과제 {len(assignments)}개')
        for a in assignments:
            log(f"  {a['date']:%m/%d %H:%M}  {eventTitle(a)}")
    else:
        import googCalendar  # 구글 라이브러리는 실제로 등록할 때만 불러옴
        byId, byName = grabExisting(googCalendar)
        for a in assignments:
            start = (a['date'] - datetime.timedelta(hours=1)).isoformat()
            end = a['date'].isoformat()
            # 일정에 과제 번호를 함께 저장 (구글 캘린더의 보이지 않는 칸 extendedProperties)
            idInfo = ('extendedProperties', {'private': {'eclassId': a['id']}})
            memo = a['memo'] or a['name']  # 일정 메모: 과제 설명 + eClass 주소 (없으면 과제 이름)

            event, oldEvent = byId.get(a['id']), False
            if event is None:
                # 번호가 없는 예전 일정은 같은 과목·같은 이름일 때만 같게 봄
                candidate = byName.get(a['name'])
                if candidate and candidate.get('summary', '').startswith(f"[{a['course']}]"):
                    event, oldEvent = byName.pop(a['name']), True

            if event is None:
                # 원본 createEvent()의 *args로 과제 번호를 넘김
                googCalendar.createEvent(eventTitle(a), start, end, memo, '', 'Asia/Seoul', idInfo)
                result['created'].append(a)
                continue

            changed = isChanged(event, a)
            memoChanged = (event.get('description') or '').strip() != memo.strip()
            # 기한 변경, 예전 일정에 과제 번호를 붙이기, 메모가 다를 때 일정을 고침
            if changed or oldEvent or memoChanged:
                googCalendar.updateEvent(event['id'], eventTitle(a), start, end, 'Asia/Seoul',
                                         idInfo, ('description', memo))
            if changed:
                log(f"updated: {a['name']}")
                result['updated'].append(a)
            else:
                log(f"already made: {a['name']}")
                result['existing'].append(a)

    if undated:
        log(f'\n날짜 미정 과제 {len(undated)}개 (캘린더에 등록하지 않음)')
        for course, name in undated:
            log(f'  [{course}] {name}')
    return result


def main():
    dryRun = '--dry-run' in sys.argv   # 구글 캘린더에 넣지 않고 화면에만 출력
    includePast = '--all' in sys.argv  # 이미 지난 과제도 포함 (--dry-run과 함께 확인용으로 사용)
    sync(dryRun, includePast)


if __name__ == '__main__':
    main()
