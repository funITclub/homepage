# edit/signals.py
#
# 編集画面・管理画面へのログインと、アカウントの変更を監視する。
#
#   ログイン失敗が続いた         … 総当たりを試されているかもしれない（試みの検知）
#   失敗が続いた IP・不審な IP から
#   ログインに成功した           … 総当たりが当たった・乗っ取られたかもしれない（攻撃が通ったことの検知）
#   アカウントが作られた・パスワードが
#   変わった・管理者の権限が付いた … 乗っ取った人が居座ろうとしているかもしれない（同上）
#
# 参加フォームの連続送信より、こちらのほうが実害は大きい（管理権限の奪取につながる）。
# 遮断はしない。正規の運営が打ち間違えただけで締め出すと、復旧の手段を失うため。
# どの通知も、知らない変更なら人が確かめる必要があるのでメールで送る。

import logging

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.signals import user_logged_in, user_login_failed
from django.core.cache import cache
from django.db.models.signals import post_save, pre_save
from django.dispatch import receiver

from .notify import notify_admins

logger = logging.getLogger(__name__)


@receiver(user_login_failed)
def warn_on_repeated_login_failures(sender, credentials=None, request=None, **kwargs):
    """同一IPからのログイン失敗が続いたら通知する。"""
    if request is None:
        return

    # home を読むのは循環しないが、遅延 import にしてアプリ起動順に依存させない
    from home.netutils import client_ip

    ip = client_ip(request)
    if not ip:
        return

    limit, seconds = settings.LOGIN_FAILURE_RULE
    key = f'login-failure:{ip}'
    try:
        count = (cache.get(key) or 0) + 1
        cache.set(key, count, seconds)
    except Exception:
        logger.debug('ログイン失敗の計測に失敗しました', exc_info=True)
        return

    # 入力されたユーザー名は載せない（打ち間違いで本物のIDが漏れるため）
    logger.warning('ログインに失敗しました: %s分間に%s回 IP=%s', seconds // 60, count, ip)

    if count != limit:
        # 上限に達した瞬間だけ通知する（以降は通知せずログに残す）
        return

    notify_admins(
        subject=f'ログイン失敗が続いています: {ip}',
        body=(
            '編集画面または管理画面へのログイン失敗が続いています。\n\n'
            f'IP　　: {ip}\n'
            f'回数　: {seconds // 60}分間に{count}回\n\n'
            '■ 心当たりがない場合\n'
            'パスワードの総当たりを試されている可能性があります。\n'
            '運営のパスワードを変更してください。\n'
            '  python manage.py changepassword <ユーザー名>\n\n'
            '■ 心当たりがある場合\n'
            '運営の誰かが打ち間違えているだけかもしれません。\n\n'
            '※ ログイン失敗ではIPを遮断していません。'
            '正規の運営が締め出されて復旧できなくなるのを避けるためです。\n'
        ),
        kind='login-failure',
    )


@receiver(user_logged_in)
def warn_on_login_after_failures(sender, request=None, user=None, **kwargs):
    """失敗が続いた IP や、不審なアクセスを残した IP からログインに成功したら通知する。"""
    if request is None or user is None:
        return

    from console.models import SuspiciousAccess
    from console.suspicious import is_internal
    from home.netutils import client_ip

    ip = client_ip(request)
    if not ip:
        return

    reasons = []
    try:
        failures = cache.get(f'login-failure:{ip}') or 0
    except Exception:
        failures = 0
    limit, seconds = settings.LOGIN_FAILURE_RULE
    if failures >= limit:
        reasons.append(f'直前の{seconds // 60}分間に、同じ IP からログインの失敗が{failures}回ありました')
    if not is_internal(ip):
        try:
            suspicious = SuspiciousAccess.objects.filter(ip=ip, kind__in=SuspiciousAccess.WATCHED).count()
        except Exception:
            logger.debug('不審なアクセスの記録を引けませんでした', exc_info=True)
            suspicious = 0
        if suspicious:
            reasons.append(f'同じ IP の不審なアクセス（攻撃用のパス探しなど）が{suspicious}件残っています')
    if not reasons:
        return

    logger.warning('気になる IP からログインに成功しました: IP=%s %s', ip, ' / '.join(reasons))
    notify_admins(
        subject=f'気になる IP からログインに成功しました: {ip}',
        body=(
            '編集画面または管理画面へのログインに成功しましたが、そのアクセス元に気になる点があります。\n\n'
            f'IP　　　　: {ip}\n'
            f'アカウント: {user.get_username()}\n'
            + ''.join(f'・{reason}\n' for reason in reasons) +
            '\n■ 心当たりがない場合\n'
            'パスワードを当てられた（乗っ取られた）可能性があります。すぐに次のことをしてください。\n'
            '  1. パスワードを変える（python manage.py changepassword <アカウント>）\n'
            '  2. 編集画面で、お知らせ・成果物・WG の内容が書き換えられていないか見る\n'
            '  3. 運営コンソールの「不審なアクセス」で、この IP のアクセスを見る\n\n'
            '■ 心当たりがある場合\n'
            '運営の誰かが打ち間違えたあとに入れただけかもしれません。構内の回線は IP を共有しているので、\n'
            '同じ回線の別の人が残した不審なアクセスに当たっていることもあります。\n'
        ),
        kind='login-suspicious',
    )


#: 変わったら知らせるアカウントの項目
WATCHED_ACCOUNT_FIELDS = {
    'password': 'パスワード',
    'is_superuser': '管理者（superuser）の権限',
    'is_staff': 'admin に入る権限（is_staff）',
    'is_active': '有効・無効',
    'username': 'ユーザー名',
}


@receiver(pre_save, sender=get_user_model())
def remember_account_before_save(sender, instance, update_fields=None, **kwargs):
    """保存の前の値を控える（post_save で何が変わったかを比べるため）。"""
    if not settings.ACCOUNT_CHANGE_NOTIFY or instance.pk is None:
        return
    try:
        before = sender.objects.filter(pk=instance.pk).values(*WATCHED_ACCOUNT_FIELDS).first()
    except Exception:
        logger.debug('保存前のアカウントを引けませんでした', exc_info=True)
        before = None
    instance._account_before = before


@receiver(post_save, sender=get_user_model())
def warn_on_account_change(sender, instance, created, update_fields=None, **kwargs):
    """アカウントが作られた・パスワードや権限が変わったら通知する。

    ログインのたびの last_login の更新と、ログインのときに Django がパスワードのハッシュを
    新しい方式に掛け直す保存（update_fields=['password']。パスワードそのものは変わらない）は数えない。
    """
    if not settings.ACCOUNT_CHANGE_NOTIFY:
        return
    if update_fields is not None and set(update_fields) <= {'last_login', 'password'}:
        return

    if created:
        changes = ['アカウントが作られました']
    else:
        before = getattr(instance, '_account_before', None)
        if before is None:
            return
        changes = []
        for field, label in WATCHED_ACCOUNT_FIELDS.items():
            old, new = before[field], getattr(instance, field)
            if old == new:
                continue
            if field == 'password':
                changes.append('パスワードが変わりました')
            elif isinstance(new, bool):
                changes.append(f'{label}: {"あり" if old else "なし"} → {"あり" if new else "なし"}')
            else:
                changes.append(f'{label}: {old} → {new}')
    if not changes:
        return

    logger.warning('アカウントが変わりました: %s %s', instance.get_username(), ' / '.join(changes))
    notify_admins(
        subject=f'アカウントが変わりました: {instance.get_username()}',
        body=(
            '編集画面・管理画面のアカウントが作られたか、パスワード・権限が変わりました。\n\n'
            f'アカウント: {instance.get_username()}\n'
            f'管理者　　: {"はい" if instance.is_superuser else "いいえ"}\n'
            + ''.join(f'・{change}\n' for change in changes) +
            '\n■ 心当たりがない場合\n'
            '乗っ取った人がアカウントを足したり、パスワードを変えて居座ろうとしている可能性があります。\n'
            'SSH で入り、知らないアカウントを止めて（is_active を外して）、運営のパスワードを変えてください。\n\n'
            '■ 心当たりがある場合\n'
            '運営が SSH から作業しただけなら、問題ありません。\n'
        ),
        kind='account-change',
    )
