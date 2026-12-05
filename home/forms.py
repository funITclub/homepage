# home/forms.py
#
# 参加フォーム（/join/apply/）。hirahira_room の InquiryForm と同じ作りで、
# モデルは持たず、入力内容をメールで送るだけ（DB には残さない）。
#
# 申し込みは大学から発行されたメールアドレスからのみ受け付ける
# （settings.JOIN_ALLOWED_EMAIL_DOMAIN）。活動ツールが大学の
# Google Workspace 前提なので、私用アドレスでは受け付けても先に進めないため。
#
# ※ 自由記述（メッセージ欄）は意図的に持たせていない。復活させないこと。
#   入力されたアドレスが本人のものか確認していないため、他人のアドレスを入れて
#   自動返信を第三者に届けられる。自由記述があると、その本文に任意の文章を
#   載せられてしまい、フィッシングの配送路になる（差出人は SPF/DKIM/DMARC が
#   通った funitclub.org なので、受信側の認証チェックはすべて成功する）。
#   聞きたいことは、届いた自動返信に返信してもらえば事務局に届く。
#
# 入力はメールアドレスだけ。お名前と興味のある WG の欄は 2026-10-20 になくした
# （クラスへの招待には要らず、個人情報はなるべく受け取らない）。名前は、クラスに
# 参加すれば Classroom の名簿に大学のアカウントの名前で出る。

from django import forms
from django.conf import settings
from django.core.mail import EmailMessage, get_connection

from edit.models import notification_emails, public_contact_email
from wgjoin import google
from wgjoin.config import club_classroom_url

#: 事務局への通知に書く、クラブのクラスへの招待の結果（views.JoinApplyView）。
#: 招待できた・もうクラスにいるときは事務局に知らせない（会の運営に介入しない）ので、
#: 手作業が要る2つだけ。
CLASSROOM_NOTES = {
    'failed': '招待を送れませんでした。手作業で招待してください',
    None: '自動の招待は使っていません。手作業で招待してください',
}

#: お知らせの Chat スペースに自動で追加できなかったとき、事務局への通知に書く
CHAT_FAILED_NOTE = 'お知らせの Chat スペースに追加できませんでした。手作業で追加してください'


class UniversityEmailForm(forms.Form):
    """大学のメールアドレスだけを受け付けるフォームの土台（参加の申し込みとお茶会で同じ制約にする）。"""

    email = forms.EmailField(
        label='大学のメールアドレス',
        help_text='大学から発行された @{} のアドレスのみ受け付けます。'.format(
            settings.JOIN_ALLOWED_EMAIL_DOMAIN),
        widget=forms.EmailInput(
            attrs={'placeholder': '例: bu0000000000@{}'.format(
                settings.JOIN_ALLOWED_EMAIL_DOMAIN)},
        ),
    )

    def clean_email(self):
        """佛教大学のドメインだけを通す。"""
        email = self.cleaned_data['email']
        domain = email.rsplit('@', 1)[-1].lower()
        if domain != settings.JOIN_ALLOWED_EMAIL_DOMAIN:
            raise forms.ValidationError(
                '大学から発行されたメールアドレス（@{}）を入力してください。'.format(
                    settings.JOIN_ALLOWED_EMAIL_DOMAIN))
        return email


class JoinForm(UniversityEmailForm):
    """参加の申し込み。申込者への自動返信を送る（クラスに招待できなかったときは事務局にも）。"""

    def send_email(self, classroom=None, chat_added=False, chat_failed=False):
        """申込者への自動返信を送る。手作業が要るときは事務局への通知も1本の接続でまとめて送る。

        classroom はクラブのクラスへの招待の結果（google.INVITED / google.MEMBER / 'failed' /
        None＝招待していない）。INVITED のときは申込者には送らない（Google の招待メールだけが届く）。
        MEMBER は事務局に知らせない。chat_added はお知らせの Chat スペースに追加したことで、
        控えにも書く。chat_failed は追加できなかったことで、そのときは事務局に知らせる。
        """
        email = self.cleaned_data['email']
        summary = f'メールアドレス: {email}'

        # 差出人は「fun IT club <no-reply@funitclub.org>」で統一する（settings の既定値）。
        # 宛先と問い合わせ先は管理者テーブル（edit.Administrator）から取る。
        from_email = settings.DEFAULT_FROM_EMAIL
        notify_to = notification_emails()
        contact = public_contact_email()

        messages = []
        notes = []
        if classroom in CLASSROOM_NOTES:
            notes.append(f'Classroom　　 : {CLASSROOM_NOTES[classroom]}')
        if chat_failed:
            notes.append(f'Chat　　　　　: {CHAT_FAILED_NOTE}')
        if notes:
            # 事務局あて。そのまま返信すれば申込者に届くよう Reply-To を申込者にする。
            messages.append(self._notification(email, summary, notes, from_email, notify_to))

        if classroom == google.INVITED:
            get_connection().send_messages(messages)
            return

        # 申込者あての控え。問い合わせ先は事務局アドレス。
        # 申し込みフォームは入力されたアドレスの持ち主を確認していないので、
        # 第三者が他人のアドレスを入れた場合にもこのメールが届く。受け取った人が
        # 戸惑わないよう、身に覚えがない場合の案内を必ず入れておく。
        auto_reply = EmailMessage(
            subject=f'[{settings.SITE_NAME}] 参加申し込みを受け付けました',
            body=(
                f'{settings.SITE_NAME} への参加申し込みをありがとうございます。\n'
                + _next_step(classroom, summary, contact)
                + (_CHAT_ADDED if chat_added else '') +
                '■ このメールに心当たりがない場合\n'
                '第三者があなたのメールアドレスを入力した可能性があります。\n'
                'このメールを破棄していただければ、手続きは進みません。\n'
                f'気になる場合は {contact} までお知らせください。\n\n'
                '--\n'
                f'{settings.SITE_NAME}（{settings.SITE_TAGLINE}）\n'
                'このメールは自動送信です。ご質問はこのまま返信してください。\n'
            ),
            from_email=from_email,
            to=[email],
            reply_to=[contact],
        )

        messages.append(auto_reply)
        connection = get_connection()
        connection.send_messages(messages)

    @staticmethod
    def _notification(email, summary, notes, from_email, notify_to):
        return EmailMessage(
            subject=f'[{settings.SITE_NAME}] 参加申し込み（手作業が必要）',
            body=(
                '公開サイトの参加フォームから申し込みがありました。\n\n'
                f'{summary}\n'
                + ''.join(f'{note}\n' for note in notes) + '\n'
                '--\n'
                'このメールは公開サイト（/join/apply/）から自動送信しています。\n'
                'このまま返信すると申込者に届きます。\n'
            ),
            from_email=from_email,
            to=notify_to,
            reply_to=[email],
        )


#: 控えのメールに書く、お知らせの Chat スペースのこと（追加できたときだけ。完了ページと同じ文面）
_CHAT_ADDED = (
    '■ Google Chat のお知らせ\n'
    '大学のアカウントで Google Chat を開くと、クラブのお知らせのスペースのメンバーになっています。\n'
    '運営や各 WG、メンバーからのお知らせは、ここに投稿されます。\n\n'
)


def _next_step(classroom, summary, contact):
    """控えのメールの、受け付けた内容と次にすること。"""
    # 招待できたとき（google.INVITED）は送らない（views.JoinApplyView）
    if classroom == google.MEMBER:
        return (
            '以下の内容で受け付けました。\n\n'
            f'{summary}\n\n'
            f'このアドレスは、すでに {settings.SITE_NAME} の Google Classroom のクラスに登録されています。\n'
            f'{club_classroom_url()}\n'
            'サイトの WG 一覧の「WG に参加」から WG に入れます。\n\n'
        )
    return (
        '以下の内容で受け付けました。担当者から7日以内に折り返しご連絡します。\n'
        'それまでにお手続きいただくことはありません。\n\n'
        f'{summary}\n\n'
        '■ 7日を過ぎても連絡がない場合\n'
        '行き違いの可能性がありますので、\n'
        f'{contact} までお知らせください。\n\n'
    )


class TeaForm(UniversityEmailForm):
    """お茶会（/tea/）の参加希望。入力されたアドレスに Meet のリンクを送り、運営にも知らせる（DB には残さない）。

    参加の申し込みと同じく、入力されたアドレスの持ち主は確かめていない。他人のアドレスを入れられても
    届くのは決まった文面（日時とリンク）だけになるよう、自由記述の欄は持たせない。

    運営への知らせは、参加の申し込み（手作業が要るときだけ知らせる）と違い、毎回送る。
    お茶会は運営が出て話す会なので、誰が来るかを前もって知っておくため（2026-12-05 に決めた）。
    """

    def send_email(self, next_session):
        """本人に Meet のリンクを、運営に参加希望があったことを、1本の接続でまとめて送る。

        next_session は次回の開催日時（home.tea.upcoming_sessions の先頭）。その次は載せない。
        """
        from .tea import format_session, meet_url_for, schedule_text

        email = self.cleaned_data['email']
        contact = public_contact_email()
        upcoming = f'次回: {format_session(next_session)}\n'

        # 運営あて。そのまま返信すれば参加希望の人に届くよう Reply-To を本人にする。
        notification = EmailMessage(
            subject=f'[{settings.SITE_NAME}] お茶会の参加希望',
            body=(
                '公開サイトのお茶会のページから参加希望がありました。\n'
                '本人には Meet のリンクを送りました。\n\n'
                f'メールアドレス: {email}\n'
                f'{upcoming}\n'
                '--\n'
                'このメールは公開サイト（/tea/）から自動送信しています。\n'
                'このまま返信すると参加希望の人に届きます。\n'
            ),
            from_email=settings.DEFAULT_FROM_EMAIL,
            to=notification_emails(),
            reply_to=[email],
        )

        link = EmailMessage(
            subject=f'[{settings.SITE_NAME}] お茶会の参加リンク',
            body=(
                f'{settings.SITE_NAME} のお茶会への参加希望をありがとうございます。\n'
                '時間になったら、下のリンクから Google Meet に入ってください。\n\n'
                f'■ 参加リンク（Google Meet。{format_session(next_session)} の回）\n'
                f'{meet_url_for(next_session)}\n'
                '第1土曜と第3土曜でリンクが違います。ほかの回に参加するときは、もう一度お申し込みください。\n\n'
                '■ 日時\n'
                f'{schedule_text()}\n'
                f'{upcoming}\n'
                '■ 内容\n'
                '活動の紹介と、ご質問への回答です。\n\n'
                '■ このメールに心当たりがない場合\n'
                '第三者があなたのメールアドレスを入力した可能性があります。\n'
                'このメールは破棄してください。\n'
                f'気になる場合は {contact} までお知らせください。\n\n'
                '--\n'
                f'{settings.SITE_NAME}（{settings.SITE_TAGLINE}）\n'
                'このメールは自動送信です。ご質問はこのまま返信してください。\n'
            ),
            from_email=settings.DEFAULT_FROM_EMAIL,
            to=[email],
            reply_to=[contact],
        )
        get_connection().send_messages([notification, link])
