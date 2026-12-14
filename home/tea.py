# home/tea.py
#
# お茶会（/tea/）の日程と、回ごとの参加希望の数（運営はコンソールで見る）。
# 日程は毎月 第1・第3土曜日の 10:00 から 30 分（settings.TEA_*）。決まりごとから計算するだけで、DB には持たない。

import calendar
from datetime import datetime, timedelta

from django.conf import settings
from django.utils import timezone

WEEKDAYS = '月火水木金土日'


def _sessions_in_month(year, month, tz):
    """その月の開催日時（開始）を早い順に返す。"""
    # 月の最初の土曜日（calendar.SATURDAY == 5）
    first = 1 + (calendar.SATURDAY - calendar.weekday(year, month, 1)) % 7
    hour, minute = settings.TEA_START
    days_in_month = calendar.monthrange(year, month)[1]
    sessions = []
    for week in settings.TEA_WEEKS:
        day = first + 7 * (week - 1)
        if day <= days_in_month:
            sessions.append(datetime(year, month, day, hour, minute, tzinfo=tz))
    return sessions


def upcoming_sessions(now=None, count=2):
    """これからの開催日時（開始）を count 件返す。開催中の回も、終わるまでは含める。"""
    tz = timezone.get_current_timezone()
    now = timezone.localtime(now, tz) if now else timezone.localtime(timezone.now(), tz)
    length = timedelta(minutes=settings.TEA_MINUTES)

    found = []
    year, month = now.year, now.month
    while len(found) < count:
        for start in _sessions_in_month(year, month, tz):
            if start + length > now:
                found.append(start)
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return found[:count]


def next_session(now=None):
    """参加希望を受け付ける「次回」（参加できる唯一の回）。開催まで settings.TEA_LEAD_DAYS 日以上ある、いちばん早い回。"""
    now = now or timezone.now()
    lead = timedelta(days=settings.TEA_LEAD_DAYS)
    count = 2
    while True:
        for start in upcoming_sessions(now, count=count):
            if start - now >= lead:
                return start
        count += 2


def format_session(start):
    """「2026年12月19日（土）10:00〜10:30」の形にする。"""
    start = timezone.localtime(start)
    end = start + timedelta(minutes=settings.TEA_MINUTES)
    return (f'{start.year}年{start.month}月{start.day}日（{WEEKDAYS[start.weekday()]}）'
            f'{start:%H:%M}〜{end:%H:%M}')


def schedule_text():
    """「毎月 第1・第3土曜日 10:00〜10:30」の形にする。"""
    hour, minute = settings.TEA_START
    start = datetime(2000, 1, 1, hour, minute)
    end = start + timedelta(minutes=settings.TEA_MINUTES)
    weeks = '・'.join(f'第{week}' for week in settings.TEA_WEEKS)
    return f'毎月 {weeks}土曜日 {start:%H:%M}〜{end:%H:%M}'


def week_of(start):
    """その日が第何土曜か（1〜5）。"""
    return (timezone.localtime(start).day - 1) // 7 + 1


def meet_url_for(start):
    """その回の Meet のリンク（home.models.TeaMeet。編集画面で変える）。その週のリンクが無ければ空。"""
    from .models import TeaMeet

    return TeaMeet.objects.filter(week=week_of(start)).values_list('url', flat=True).first() or ''


def locked_sessions(now=None):
    """リンクを変えられない回：受付を締め切って（開催まで TEA_LEAD_DAYS 日を切って）、まだ終わっていない回。

    {第何土曜: 開始日時}。押した人に出したリンクと食い違わないよう、開催が終わるまで編集させない。
    """
    now = now or timezone.now()
    accepting = next_session(now)
    return {week_of(start): start for start in upcoming_sessions(now, count=3) if start < accepting}


def is_ready():
    """参加希望を受け付けられるか（次回の Meet のリンクが設定されているか）。"""
    return bool(meet_url_for(next_session()))



#: お茶会の参加希望を数える ActionCount の名前の頭。後ろに回の日付を付ける（tea_wish:2026-12-19）
WISH_ACTION = 'tea_wish'


def wish_action(start):
    """その回の参加希望を数える ActionCount の名前。"""
    return f'{WISH_ACTION}:{timezone.localtime(start).date().isoformat()}'


def wishes_for(start):
    """その回の参加希望の数（押された日にかかわらず合計する）。コンソールに出す。"""
    from django.db.models import Sum

    from console.models import ActionCount

    total = ActionCount.objects.filter(name=wish_action(start)).aggregate(n=Sum('count'))['n']
    return total or 0
