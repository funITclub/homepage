# home/models.py
#
# 公開ページ自体は DB を持たないが、参加フォームの悪用対策で遮断した IP だけを記録する。

from django.db import models
from django.utils import timezone


class BlockedIpQuerySet(models.QuerySet):

    def active(self):
        """いま効いている遮断だけを返す。"""
        return self.filter(
            models.Q(expires_at__isnull=True) | models.Q(expires_at__gt=timezone.now())
        )


class BlockedIp(models.Model):
    """遮断した IP アドレス。

    参加フォームの連続送信を検知したときに追加され、以降そのIPからのアクセスを
    403 で返す（config.middleware.BlockedIpMiddleware）。

    期間は繰り返すほど延びる（settings.IP_BLOCK_DURATIONS）。IP は個人の持ち物ではなく
    貸出品で、大学の構内ネットワークや携帯のCGNATでは多数の人が共有している。初回から
    恒久にすると、1人の乱用で無関係な人を巻き込んだまま気づけない。まず短く切って
    自動で解け、繰り返す相手だけ恒久に落とす。

    期限切れの行は消さずに残す（回数を数えるため）。解除は admin から。
    """

    ip = models.GenericIPAddressField('IPアドレス', unique=True)
    reason = models.CharField('理由', max_length=200, blank=True)
    block_count = models.PositiveIntegerField(
        '遮断回数',
        default=1,
        help_text='繰り返すほど遮断期間が延びます。',
    )
    expires_at = models.DateTimeField(
        '解除予定',
        null=True,
        blank=True,
        help_text='空欄なら恒久遮断（解除するまで続きます）。',
    )
    created_at = models.DateTimeField('初回遮断日時', auto_now_add=True)
    updated_at = models.DateTimeField('最終遮断日時', auto_now=True)

    objects = BlockedIpQuerySet.as_manager()

    class Meta:
        db_table = 'funitclub_blocked_ip'
        ordering = ['-updated_at']
        verbose_name = '遮断IP'
        verbose_name_plural = '遮断IP'

    def __str__(self):
        return self.ip

    @property
    def is_permanent(self):
        return self.expires_at is None

    @property
    def is_active(self):
        return self.is_permanent or self.expires_at > timezone.now()


MEET_URL_PREFIX = 'https://meet.google.com/'


def validate_meet_url(value):
    """Google Meet のリンクだけを受け付ける（ほかのサイトへ誘導されないように）。"""
    from django.core.exceptions import ValidationError

    if value and not value.startswith(MEET_URL_PREFIX):
        raise ValidationError(f'Google Meet のリンク（{MEET_URL_PREFIX} で始まるもの）を入れてください。')


class TeaMeet(models.Model):
    """お茶会（/tea/）の Meet のリンク。第何土曜の回かごとに 1 行（settings.TEA_WEEKS）。

    2026-12-14 に環境変数（TEA_MEET_URL_WEEK1・TEA_MEET_URL_WEEK3）から移した。編集画面（/edit/tea/）で変える。
    受付を締め切った回（開催まで 1 週間を切った回）のリンクは、開催が終わるまで変えられない
    （押した人に出したリンクと食い違わないように。home.tea.locked_weeks）。
    """

    week = models.PositiveSmallIntegerField('第何土曜', unique=True)
    url = models.URLField('Meet のリンク', blank=True, validators=[validate_meet_url])
    updated_at = models.DateTimeField('更新日時', auto_now=True)

    class Meta:
        db_table = 'funitclub_tea_meet'
        ordering = ['week']
        verbose_name = 'お茶会の Meet のリンク'
        verbose_name_plural = 'お茶会の Meet のリンク'

    def __str__(self):
        return f'第{self.week}土曜 {self.url}'
