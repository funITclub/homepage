# home/views.py
#
# 認証なしの公開サイト。掲載内容は編集画面（/edit/）で編集し、
# ここでは DB から読んで表示するだけ。WG・成果物のリンク先（サブアプリの URL）が
# 未設定のものは「作成中」ページへ集約する。
#
# LoginRequiredMiddleware で全ビューが既定ログイン必須になっているため、
# このファイルのビューだけ login_not_required で公開している。

import logging
import smtplib
import time
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.decorators import login_not_required
from django.core.cache import cache
from django.core.mail import BadHeaderError
from django.http import Http404, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse, reverse_lazy
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.generic import FormView, TemplateView

from catalog.models import Wg, Work
from console import suspicious
from console.models import ActionCount, SuspiciousAccess
from news.models import News
from wgjoin import google
from wgjoin.config import can_add_to_club_chat, can_invite_to_club, club_chat_space, club_course_id
from wgjoin.config import is_enabled as wgjoin_enabled
from wgjoin.http import ServiceError

from . import tea
from .forms import JoinForm
from .models import BlockedIp
from .netutils import client_ip
from .notifications import send_block_notification

logger = logging.getLogger(__name__)


def detect_and_block_burst_submissions(request):
    """同一IPからの連続送信を数え、settings.JOIN_BURST_RULES を超えたら**そのIPを遮断する**。

    参加フォームは入力されたアドレスの持ち主を確認していないため、第三者あてに
    自動返信を送らせる踏み台にできる。1件ずつでは正規の申し込みと区別できないので、
    数と間隔で異常を拾う。

    遮断は home.BlockedIp に記録され、以降そのIPからのアクセスは
    config.middleware.BlockedIpMiddleware が 403 で止める。期間は繰り返すほど延び
    （24時間 → 7日 → 恒久。settings.IP_BLOCK_DURATIONS）、admin から今すぐ解除もできる。
    上限を超えた送信そのものは受け付ける（遮断が効くのは次のアクセスから）。

    ログにはメールアドレスを出さず、IP と件数だけを残す。
    数えるだけの機能なので、キャッシュが使えなくても申し込みは通す。
    """
    ip = client_ip(request)
    if not ip:
        return

    now = time.time()
    for limit, seconds in settings.JOIN_BURST_RULES:
        key = f'join-burst:{seconds}:{ip}'
        try:
            # (件数, 窓の開始時刻) を持つ。開始時刻から seconds 過ぎたら数え直す。
            # incr は backend によって有効期限の扱いが違うので使わない。
            entry = cache.get(key)
            if entry and now - entry[1] < seconds:
                count, started = entry[0] + 1, entry[1]
            else:
                count, started = 1, now
            cache.set(key, (count, started), seconds)
        except Exception:
            logger.debug('連続送信の計測に失敗しました', exc_info=True)
            return

        if count > limit:
            logger.warning(
                '参加フォームの連続送信を検知しました: %s分間に%s件（上限%s件） IP=%s',
                seconds // 60, count, limit, ip,
            )
            block_ip(ip, f'参加フォームの連続送信（{seconds // 60}分間に{count}件）')
            suspicious.record(request, SuspiciousAccess.BURST, ip=ip)
            return


def block_ip(ip, reason, notify=True):
    """IP を遮断する。繰り返しているほど期間を延ばす（settings.IP_BLOCK_DURATIONS）。

    notify=False なら事務局に知らせない（不審なアクセスの自動遮断。手作業が要らないため）。

    期限切れの行は消さずに残してあるので、再犯なら回数を引き継いで重くできる。
    遮断できなくても申し込み自体は通す（付加機能のために本筋を止めない）。
    """
    try:
        blocked, created = BlockedIp.objects.get_or_create(ip=ip)
        if not created:
            blocked.block_count += 1

        durations = settings.IP_BLOCK_DURATIONS
        seconds = durations[min(blocked.block_count, len(durations)) - 1]

        blocked.reason = reason
        blocked.expires_at = (
            None if seconds is None else timezone.now() + timedelta(seconds=seconds)
        )
        blocked.save()
    except Exception:
        logger.exception('IP の遮断に失敗しました: IP=%s', ip)
        return

    logger.warning(
        'IP を遮断しました: IP=%s %s回目 解除予定=%s 理由=%s',
        ip, blocked.block_count, blocked.expires_at or '恒久', reason,
    )

    # middleware は home.models を読むので、循環を避けてここで import する
    from config.middleware import BlockedIpMiddleware
    BlockedIpMiddleware.forget_cache()

    if notify:
        send_block_notification(blocked)


class NavMixin:
    """テンプレートでナビの現在地を判定するための識別子を渡す。"""

    nav = ''

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['nav'] = self.nav
        return context


@method_decorator(login_not_required, name='dispatch')
class IndexView(NavMixin, TemplateView):
    """TOP。ヒーロー（青空の絵と案内のリンク）・お知らせ。

    お知らせは新しい news_limit 件だけを出し、残りは NewsListView に送る。
    """

    #: TOP に載せるお知らせの件数
    news_limit = 5

    template_name = 'home/index.html'
    nav = 'top'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['news_list'] = News.objects.published()[:self.news_limit]
        return context


@method_decorator(login_not_required, name='dispatch')
class NewsListView(NavMixin, TemplateView):
    """お知らせ一覧。TOP は新しい5件だけなので、残りはここで読む。

    ナビには項目を置いていない（TOP の「すべて見る」から来る）ため、
    nav は空にして現在地をどこにも当てない。
    """

    template_name = 'home/news_list.html'
    nav = ''

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['news_list'] = News.objects.published()
        return context


@method_decorator(login_not_required, name='dispatch')
class WgListView(NavMixin, TemplateView):
    """WG一覧。"""

    template_name = 'home/wg_list.html'
    nav = 'wg'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['wg_list'] = Wg.objects.published()
        # 「WG に参加」は設定がそろい（wgjoin.config）、WG に授業とチームが登録されているときだけ出す
        context['wg_join_enabled'] = wgjoin_enabled()
        return context


@method_decorator(login_not_required, name='dispatch')
class WorkListView(NavMixin, TemplateView):
    """成果物一覧。"""

    template_name = 'home/work_list.html'
    nav = 'works'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['work_list'] = Work.objects.published()
        return context


@method_decorator(login_not_required, name='dispatch')
class JoinView(NavMixin, TemplateView):
    """参加する。活動紹介（3枚のカード）・活動方法・参加の案内（おすすめと申し込みボタン）・お問い合わせを持つ。

    申し込みボタンの下に、申し込んだあとに起きること（Classroom の招待・お知らせの Chat）を出す。
    完了ページ（JoinDoneView）の手順と同じ事実なので、出し分けも同じ設定で決める。
    """

    template_name = 'home/join.html'
    nav = 'join'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['classroom_invite'] = can_invite_to_club()
        context['club_chat'] = can_add_to_club_chat()
        return context


#: WG 立ち上げガイドの資料。並び順がそのまま番号（00〜04）と前後のリンクになる。
#: 本文は home/templates/home/guide/<slug>.html に書く。sections は節の（id, 題）で、
#: 資料の目次と /guide/ の一覧に出る。節を足したら、本文の <section id="..."> と合わせてここにも足す。
GUIDE_DOCS = [
    {'no': '00', 'slug': 'overview', 'title': '概要', 'who': '全員',
     'summary': '全体の流れ、運営と WG の分担、守ること、WG のライフサイクル。',
     'lead': 'テーマを決めてから、アプリを作って公開するまでの全体の流れ。役割とルール、どの資料を読めばよいかもここで。',
     'sections': [
         ('flow', '立ち上げは 5 ステップ'),
         ('roles', '運営と WG の分担'),
         ('docs', '自分に関係する資料を読む'),
         ('rules', '守ることは 4 つだけ'),
         ('lifecycle', 'WG のライフサイクル'),
         ('links', '迷ったら、ここを見る'),
     ]},
    {'no': '01', 'slug': 'repository', 'title': 'リポジトリの作り方と運用', 'who': '運営',
     'summary': 'WG のリポジトリとチームの用意、サイトへの掲載、アプリの公開、メンバーの交代と終了。',
     'lead': 'WG のリポジトリの作り方（公開）、main の守り方、WG のチーム、サイトへの掲載、アプリの公開、メンバーの交代と終了。',
     'sections': [
         ('tasks', 'WG が立ち上がったらやること'),
         ('publish-wg', '手順 1　まずサイトに「準備中」で載せる'),
         ('create', '手順 2　テンプレートからリポジトリを作る'),
         ('protect', '補足　main はテンプレートの仕組みで守る'),
         ('team', '手順 3　WG のチームを作って権限を付ける'),
         ('connect', '手順 4　WG紹介にチームと Chat を入れる'),
         ('join', 'メンバーの参加は自動'),
         ('watch', '手順 5　メンバーの交代と、WG の終了'),
         ('deploy', 'アプリは homepage の中で動かす'),
         ('deploy-github', '登録 ①　GitHub でやること'),
         ('deploy-homepage', '登録 ②　homepage でやること・確かめ方'),
         ('deploy-care', '同じアプリで動かすので、3 つに気をつける'),
     ]},
    {'no': '02', 'slug': 'setup', 'title': 'パソコンの準備', 'who': 'メンバー全員・初回だけ',
     'summary': 'WG に参加してから、VS Code と Docker Desktop を入れ、サイトを起動するまでの 8 つの手順。',
     'lead': 'サイトから WG に参加し、VS Code・Git・Docker Desktop を入れて、WG のサイトを起動するまで。8 つの手順を順番に。',
     'sections': [
         ('steps', '8 つの手順を順番に'),
         ('apps', 'パソコンに入れるのは 3 つだけ'),
         ('why-docker', 'なぜ Docker を使うのか'),
         ('step1', '手順 1　サイトから WG に参加する'),
         ('step2', '手順 2　GitHub のメールアドレスを非公開にする'),
         ('step3', '手順 3　VS Code を入れる'),
         ('step4', '手順 4　Git を入れて、名前を登録する'),
         ('step5', '手順 5　Docker Desktop を入れる'),
         ('step6', '手順 6　VS Code に Dev Containers を入れる'),
         ('step7', '手順 7　リポジトリをクローンする'),
         ('step8', '手順 8　サイトを起動して確かめる'),
         ('trouble', 'よくあるつまずき'),
     ]},
    {'no': '03', 'slug': 'development', 'title': '開発の進め方', 'who': 'メンバー全員',
     'summary': '作業の始め方と終わり方、ブランチ → プルリクエスト → マージ、レビューのしかた、活動ページの作り方とチケットの書き方。',
     'lead': '作業の始め方と終わり方、ブランチ → プルリクエスト → マージ、レビュー、活動ページとチケットの書き方。',
     'sections': [
         ('branch', 'ブランチで作って、main にまとめる'),
         ('start-end', '始め方と終わり方'),
         ('commit', '変更を届ける ①　VS Code：ブランチを作ってコミット'),
         ('pull-request', '変更を届ける ②　GitHub：プルリクエストを出してマージ'),
         ('review', 'プルリクエストを確認する'),
         ('activity', '活動ページを作る'),
         ('tickets', 'チケットを書く'),
         ('issue-pr', 'チケットと PR をつなぐ'),
         ('wbs', '作業の分け方と日程'),
         ('commands', 'よく使う操作とコマンド'),
         ('rules', '守ることは 4 つだけ'),
         ('trouble', 'よくあるつまずき'),
     ]},
    {'no': '04', 'slug': 'architecture', 'title': 'アプリケーション構成', 'who': 'メンバー全員',
     'summary': 'このサイトの中身。何がどこにあるか、公開ページと編集画面の違い、外につながる先。',
     'lead': '公開サイト・編集画面・WG への参加を、1 つの Django アプリで動かしている。その中身と、外につながる先。',
     'sections': [
         ('overview', '1 つの Django アプリと、外の 4 つ'),
         ('directories', '8 つのまとまりで出来ている'),
         ('urls', '認証が要るのは編集画面だけ'),
         ('data', 'DB にあるのは掲載内容と連絡先だけ'),
         ('request-public', 'リクエストの通り道 ①　公開ページ'),
         ('request-edit', 'リクエストの通り道 ②　編集画面'),
         ('contents', '直す場所は 1 つ、HTML は触らない'),
         ('join', '運営の手作業なしで、本人が入る'),
         ('mail', '独自ドメインから、要るときだけ送る'),
         ('defense', '持たない・通さない・気づく'),
         ('settings', '3 ファイルに分け、既定は本番'),
         ('works', 'WG の成果が公表されるまで'),
         ('links', '迷ったら、ここを見る'),
     ]},
]


@method_decorator(login_not_required, name='dispatch')
class GuideView(NavMixin, TemplateView):
    """WG 立ち上げガイド（資料の一覧）。

    「WG に参加」の完了画面と確認のメールから案内する。ナビには置かない
    （メンバー向けで、初めて来た人に見せるページではないため）。
    """

    template_name = 'home/guide.html'
    nav = ''

    def get_context_data(self, **kwargs):
        return super().get_context_data(docs=GUIDE_DOCS, **kwargs)


@method_decorator(login_not_required, name='dispatch')
class GuideDocView(NavMixin, TemplateView):
    """WG 立ち上げガイドの資料 1 本（/guide/<slug>/）。以前は pptx を配っていた。"""

    nav = ''

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        slugs = [doc['slug'] for doc in GUIDE_DOCS]
        if kwargs['slug'] not in slugs:
            raise Http404
        index = slugs.index(kwargs['slug'])
        context.update(
            docs=GUIDE_DOCS,
            doc=GUIDE_DOCS[index],
            prev_doc=GUIDE_DOCS[index - 1] if index > 0 else None,
            next_doc=GUIDE_DOCS[index + 1] if index + 1 < len(GUIDE_DOCS) else None,
        )
        return context

    def get_template_names(self):
        return [f'home/guide/{self.kwargs["slug"]}.html']


@method_decorator(login_not_required, name='dispatch')
class JoinApplyView(NavMixin, FormView):
    """参加を申し込む。案内（/join/）とは別ページにして、フォームだけを置く。

    申し込みは DB に残さず、事務局（edit.Administrator）へのメールと申込者への
    自動返信で完結する（hirahira_room のお問い合わせと同じ作り）。

    設定がそろっていれば（wgjoin.config.can_invite_to_club）、運営の権限でクラブの
    Classroom のクラスに招待する。運営の承認は挟まない。他人のアドレスを入れられても
    届くのは招待だけで、本人が「参加」を押さなければクラスには入らない。
    招待できたときはサイトからはメールを送らない（Google の招待メールだけが届く）。
    もうクラスにいるときは本人にだけ知らせる。招待できなかったときは事務局に知らせ
    （ERROR）、これまでどおり手作業で案内する。

    クラブのお知らせの Chat スペースが設定されていれば（wgjoin.config.can_add_to_club_chat）、
    同じく運営の権限で申込者をそのスペースに追加する。招待とは別に試し、追加できなかったときだけ
    事務局に知らせる（ERROR）。
    """

    template_name = 'home/join_apply.html'
    nav = 'join'
    form_class = JoinForm
    #: 送信後はこのページに戻さず、完了ページへ送る（JoinDoneView の説明を参照）
    success_url = reverse_lazy('home:join_apply_done')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        # 「お預かりする情報について」に、アドレスを招待にも使うことを書くため
        context['classroom_invite'] = can_invite_to_club()
        context['club_chat'] = can_add_to_club_chat()
        return context

    def post(self, request, *args, **kwargs):
        # 「申し込む」が押された回数（コンソールのページビューに出す）。通ったかどうかは問わない
        ActionCount.record_now(request, 'join_apply')
        return super().post(request, *args, **kwargs)

    def form_valid(self, form):
        detect_and_block_burst_submissions(self.request)

        classroom = None  # 招待しない（設定がそろっていない）。手作業で案内する
        if can_invite_to_club():
            try:
                classroom = google.invite_to_club(form.cleaned_data['email'], club_course_id())
                logger.info('参加申し込み: クラブのクラスへの招待 %s', classroom)
            except ServiceError:
                classroom = 'failed'
                logger.error('参加申し込み: クラブのクラスに招待できませんでした', exc_info=True)

        chat_added = False   # お知らせの Chat スペースに追加した（控えのメールを送るときはそれも書く）
        chat_failed = False  # お知らせの Chat スペースに追加できなかった（手作業で追加する）
        if can_add_to_club_chat():
            try:
                google.add_to_chat_space(club_chat_space(), form.cleaned_data['email'])
                chat_added = True
                logger.info('参加申し込み: お知らせの Chat スペースに追加しました')
            except ServiceError:
                chat_failed = True
                logger.error('参加申し込み: お知らせの Chat スペースに追加できませんでした', exc_info=True)

        try:
            # 招待できたときは申込者には何も送らない。Google の招待メール（クラスの「参加」ボタン付き）だけが届く。
            # Chat に追加できなかったときは、事務局にだけ知らせる
            if classroom != google.INVITED or chat_failed:
                form.send_email(classroom=classroom, chat_added=chat_added, chat_failed=chat_failed)
        except (smtplib.SMTPException, OSError, BadHeaderError):
            # SMTP の設定漏れや送信障害で 500 にせず、フォームに戻して知らせる。
            # BadHeaderError はヘッダに改行を入れられたときに出る（Django が
            # ヘッダインジェクションを阻止した結果）。これも 500 にしない。
            logger.exception('参加フォームのメール送信に失敗しました')
            form.add_error(None, 'メールの送信に失敗しました。'
                                 'お手数ですが時間をおいて再度お試しください。')
            return self.form_invalid(form)

        # 受付の知らせは完了ページ（JoinDoneView）に持たせているので、
        # ここでメッセージは出さない。
        #
        # 申込者のメールアドレスはログに残さない（ログの閲覧権限を持つ全員に
        # 個人情報が見えてしまうため）。
        logger.info('参加申し込みを受け付けました')
        return super().form_valid(form)


@method_decorator(login_not_required, name='dispatch')
class JoinDoneView(NavMixin, TemplateView):
    """申し込みの完了ページ。**フォームを置かないこと**が目的のページ。

    以前は送信後に申し込みページ自身へ戻していたが、それだと完了メッセージの下に
    空のフォームと「申し込む」ボタンが並ぶ。送れたのか分からず押し直した人は、
    detect_and_block_burst_submissions() の上限（settings.JOIN_BURST_RULES、
    既定で10分に3件）を超えて遮断されうる。大学の構内ネットワークは出口IPを
    共有しているため、巻き添えで同じ回線の他の人まで 403 になる。

    直接開かれることもある（ブックマーク・戻る操作）ので、申し込みの有無は問わず
    同じ内容を出す。個人情報は載せない。
    """

    template_name = 'home/join_done.html'
    nav = 'join'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        # 申し込みごとの結果（招待できたか・もうメンバーか）は画面に出さない。メールで本人にだけ伝える
        context['classroom_invite'] = can_invite_to_club()
        context['club_chat'] = can_add_to_club_chat()
        return context


#: 「参加」を押した回（開始日時の ISO 形式）をセッションに持つキー。
#: /tea/sent/ はこれがあって、しかも次回と同じ回のときだけ Meet のリンクを出す。
TEA_SESSION_KEY = 'tea_session'


@method_decorator(login_not_required, name='dispatch')
class TeaView(NavMixin, TemplateView):
    """お茶会。日時と内容を案内し、「参加」ボタンで、次回（home.tea.next_session。開催まで 1 週間以上ある、
    最短の回）の参加希望を 1 つ数えて（home.tea.wish_action。運営はコンソールのトップで見る）、
    /tea/sent/ でその回の Meet のリンクを出す。参加できるのは次回だけ。

    アドレスは受け取らない（2026-12-14 に、メールでリンクを送る形から変えた）。
    学外の人を止めるのは Meet の側（大学のアカウントで主催する。学生以外は「参加をリクエスト」になり、主催者が許可しない限り入れない）。
    同じブラウザで同じ回に押し直したときは数えない（セッションの TEA_SESSION_KEY）。
    運営にメールでは知らせない（2026-12-14 に、毎回メールで知らせる形からコンソールで見る形に変えた）。
    参加の申し込みのような IP の遮断（detect_and_block_burst_submissions）はかけない。構内の回線は
    IP を共有していて、お茶会の前に学内の何人かが続けて押すと、構内からサイト全体が見られなくなるため。
    次回の Meet のリンク（home.models.TeaMeet。home.tea.meet_url_for）が未設定のあいだは、
    日時だけを出して受け付けない。
    """

    template_name = 'home/tea.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['schedule'] = tea.schedule_text()
        # 受け付けている次回だけを出す（その次は載せない）。開催まで 1 週間を切った回は締め切っている
        context['next_session'] = tea.format_session(tea.next_session())
        context['lead_days'] = settings.TEA_LEAD_DAYS
        context['ready'] = tea.is_ready()
        return context

    def post(self, request, *args, **kwargs):
        if not tea.is_ready():
            return redirect('home:tea')

        start = tea.next_session()
        # 同じ回の押し直しは数えない（リンクだけ出す）
        if request.session.get(TEA_SESSION_KEY) != start.isoformat():
            ActionCount.record_now(request, tea.wish_action(start))
            request.session[TEA_SESSION_KEY] = start.isoformat()
        # リンクは別のページで出す（再読み込みで知らせが重ならないように）
        return redirect('home:tea_sent')


@method_decorator(login_not_required, name='dispatch')
class TeaSentView(NavMixin, TemplateView):
    """「参加」を押したあとのページ。次回の Meet のリンクを出す。

    リンクを出すのは、押した回（セッションの TEA_SESSION_KEY）が今の次回のときだけ。
    参加できるのは次回だけなので、その回の受付を締め切ったあと（開催まで 1 週間を切ったあと）は出さない
    （押したときに控えてもらう）。押さずに直接開いたときも出さず、お茶会のページへ案内する。
    このページに「参加」は置かない（もうリンクを出しているので要らない）。
    """

    template_name = 'home/tea_sent.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        start = tea.next_session()
        context['schedule'] = tea.schedule_text()
        # 受け付けている次回だけを出す（その次は載せない）
        context['next_session'] = tea.format_session(start)
        if self.request.session.get(TEA_SESSION_KEY) == start.isoformat():
            context['meet_url'] = tea.meet_url_for(start)
        return context


@method_decorator(login_not_required, name='dispatch')
class ComingSoonView(NavMixin, TemplateView):
    """サブアプリ（WGごとのWebアプリ・成果物ページ）の作成中プレースホルダ。

    一覧から別タブで開かれ、閉じるボタンで元の一覧に戻る。どこから来たかを
    ?from= で受け取り、説明文とナビの現在地をそれに合わせる。直接開かれたときや
    想定外の値のときは、どちらでもない文にする。
    """

    template_name = 'home/coming_soon.html'
    nav = ''

    #: ?from= の値 -> (説明文, ナビの現在地)
    sources = {
        'wg': ('このWGのWebアプリは準備中です。', 'wg'),
        'works': ('この成果物のページは準備中です。', 'works'),
    }
    default_source = ('リンク先のページは準備中です。', '')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        message, nav = self.sources.get(
            self.request.GET.get('from'), self.default_source)
        context['message'] = message
        context['nav'] = nav
        return context


# ---- 検索エンジン向け ----------------------------------------------------
# Google などに載せたいのは公開サイトの一覧ページだけ。編集画面・申し込みの途中・
# サブアプリ（一覧から辿って入るもの。config/gate.py）は robots.txt で巡回から外す。
# 例外は直に開けるサブアプリ（settings.GATE_OPEN）の入口で、これはサイトマップにも載せる。

#: サイトマップに載せるページ（URL名）。ナビにある公開ページと、直に開けるサブアプリ
#: （settings.GATE_OPEN）の入口だけを並べる
SITEMAP_PAGES = ['home:index', 'home:news_list', 'home:wg_list', 'home:work_list', 'home:join', 'home:tea',
                 'fe:index']


@login_not_required
def robots_txt(request):
    lines = [
        'User-agent: *',
        'Disallow: /edit/',
        'Disallow: /admin/',
        'Disallow: /join/apply/',
        'Disallow: /coming-soon/',
        # WG への参加の手続き（/wg/<id>/join/ と /wg/join/...）。WG一覧 /wg/ は載せる
        'Disallow: /wg/*/join/',
        'Disallow: /wg/join/',
    ]
    # サブアプリは通行証が無いと一覧へ送り返すので、巡回させても中身は読めない
    lines += [f'Disallow: {prefix}' for prefix in sorted(settings.GATE_BACK)]
    # 直に開けるサブアプリは、サイトマップに載せた入口だけを巡回させる。ほかの画面
    # （一問一答・学習・成績・メール・問題の管理）は始めた人向けで、直に開くと入口へ送られる
    pages = [reverse(name) for name in SITEMAP_PAGES]
    for prefix in sorted(settings.GATE_OPEN):
        lines += [f'Allow: {page}$' for page in pages if page.startswith(prefix)]
        lines.append(f'Disallow: {prefix}')
    lines += ['', f'Sitemap: {settings.SITE_URL}{reverse("sitemap")}', '']
    return HttpResponse('\n'.join(lines), content_type='text/plain; charset=utf-8')


@login_not_required
def sitemap_xml(request):
    urls = [f'{settings.SITE_URL}{reverse(name)}' for name in SITEMAP_PAGES]
    return render(request, 'home/sitemap.xml', {'urls': urls},
                  content_type='application/xml; charset=utf-8')
