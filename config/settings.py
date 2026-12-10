# config/settings.py — 本番（Azure App Service）用

import os

from .settings_common import *

# 既定は False。切り分けが必要なときだけ App Service のアプリケーション設定に
# DEBUG=True を足して一時的に有効化し、済んだら必ず戻す（hirahira-room と同じ運用）。
DEBUG = os.getenv('DEBUG', 'False') == 'True'

# WhiteNoise で静的ファイルを配信する。
# 差し込み位置は SecurityMiddleware の直後。遮断ミドルウェア（先頭）はそれより前に
# あるので、遮断中の IP には静的ファイルも返さない。
INSTALLED_APPS.insert(0, 'whitenoise.runserver_nostatic')
idx = MIDDLEWARE.index('django.middleware.security.SecurityMiddleware')
MIDDLEWARE.insert(idx + 1, 'whitenoise.middleware.WhiteNoiseMiddleware')

STORAGES = {
    'default': {
        'BACKEND': 'django.core.files.storage.FileSystemStorage',
    },
    'staticfiles': {
        'BACKEND': 'whitenoise.storage.CompressedManifestStaticFilesStorage',
    },
}

ALLOWED_HOSTS = ['*']

# カスタムドメイン。POST（編集画面と admin のログイン）を通すために CSRF の許可
# オリジンへ入れる必要がある。増えたら CUSTOM_DOMAINS に足す。
CUSTOM_DOMAINS = ['funitclub.org', 'www.funitclub.org']

CSRF_TRUSTED_ORIGINS = [f'https://{d}' for d in CUSTOM_DOMAINS]

# 正規のURLは www なし。www.funitclub.org へのアクセスは 301 でこちらへ寄せる。
CANONICAL_HOST = 'funitclub.org'
# メールに書くリンクの頭（カウントアップ＆ダウンのメール通知）
SITE_URL = f'https://{CANONICAL_HOST}'
MIDDLEWARE.insert(idx + 2, 'config.middleware.CanonicalHostMiddleware')

# FE の読み上げ音声は wwwroot の外に置く。wwwroot はデプロイで中身が入れ替わることがある。
FE_AUDIO_ROOT = '/home/fe_audio'

# Azure App Service 用の設定（既定ホスト名でもアクセスできるようにしておく）
if 'WEBSITE_HOSTNAME' in os.environ:
    _origin = f"https://{os.environ['WEBSITE_HOSTNAME']}"
    if _origin not in CSRF_TRUSTED_ORIGINS:
        CSRF_TRUSTED_ORIGINS.append(_origin)

# Azure はフロントで HTTPS を終端し X-Forwarded-Proto で転送する
SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')

# 編集画面のログインセッションを HTTPS 限定にする
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True

# http で来たら https へ 301 で寄せる（SecurityMiddleware）。判定は上の X-Forwarded-Proto。
SECURE_SSL_REDIRECT = True

# HSTS。一度 https で開いたブラウザに、以後 http で来させない（途中で http に落とされるのを防ぐ）。
# 期間は 1 年。ブラウザが覚えたものは、こちらからは取り消せない（https で来てもらって max-age=0 を返すしかない）。
# 2026-12-10 に確かめた前提：App Service の「HTTPS のみ」はオン、証明書は Azure の管理（自動更新）。
# 困ったときは App Service の設定 SECURE_HSTS_SECONDS で短くできる（0 で覚えたものを消させる）。
#
# ブラウザの preload リスト（hstspreload.org）には申し込まない（2026-12-10 に運営が決めた）。
# preload の印を付けると、持ち主でなくても誰でも申し込めてしまうので付けない。
# サブドメイン（includeSubDomains）も付けない。preload のための条件で、付けると http だけのサブドメインが開けなくなる。
SECURE_HSTS_SECONDS = int(os.getenv('SECURE_HSTS_SECONDS', str(365 * 24 * 60 * 60)))
SECURE_HSTS_INCLUDE_SUBDOMAINS = False
SECURE_HSTS_PRELOAD = False

# アカウントが作られた・パスワードが変わった・管理者の権限が付いたら運営に知らせる（edit.signals）。
# 本番のアカウントは funitclub だけで、増やすのは SSH から手作業のときだけ。知らない変更は乗っ取りを疑う。
ACCOUNT_CHANGE_NOTIFY = True

# DB。PostgreSQL サーバーは hirahira_room と同じものを使うが、
# データベースは funITclub 専用のものを分けて用意する（DB_NAME で指定）。
# hirahira_room の共有DBには触らないので、こちらは自由に migrate してよい。
# 接続情報はリポジトリに持たず、すべて App Service のアプリケーション設定から読む。
DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.postgresql',
        'NAME': os.environ.get('DB_NAME'),
        'USER': os.environ.get('DB_USER'),
        'PASSWORD': os.environ.get('DB_PASSWORD'),
        'HOST': os.environ.get('DB_HOST'),
    }
}

# 送信メール（参加フォーム /join/apply/・WG への参加・運営への通知・countdown の通知）。
# Azure Communication Services（Email）の SMTP リレーを使う。
#   ※ 大学アカウント（bukkyo-u.ac.jp）は2段階認証が許可されておらずアプリ パスワードを
#     発行できないため、Gmail の SMTP では送れない。差出人は funitclub.org のアドレスにし、
#     返信だけ大学アドレスに向ける（home/forms.py の Reply-To）。
#
# EMAIL_HOST_USER は ACS の「SMTP ユーザー名」、EMAIL_HOST_PASSWORD は紐づけた
# Microsoft Entra アプリのクライアント シークレット。どちらも App Service の
# アプリケーション設定から読む（リポジトリには持たない）。
# 差出人アドレス（JOIN_FROM_EMAIL）とは別物なので混同しないこと。
EMAIL_BACKEND = 'django.core.mail.backends.smtp.EmailBackend'
EMAIL_HOST = os.environ.get('EMAIL_HOST', 'smtp.azurecomm.net')
EMAIL_PORT = 587
EMAIL_USE_TLS = True
EMAIL_TIMEOUT = 20

EMAIL_HOST_USER = os.environ.get('EMAIL_HOST_USER', '')
EMAIL_HOST_PASSWORD = os.environ.get('EMAIL_HOST_PASSWORD', '')

LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'handlers': {
        'console': {
            'level': 'INFO',
            'class': 'logging.StreamHandler',
        },
        # 未処理の例外（500）を管理者に送る。宛先は管理者テーブルから取るため、
        # settings.ADMINS は使わない（設定ファイルにアドレスを書かない）。
        'admin_email': {
            'level': 'ERROR',
            'class': 'edit.log_handlers.DbAdminEmailHandler',
        },
    },
    # 受け皿はルートの1か所だけにする。どのロガーも最後はルートに流れ着くので、
    # home・wgjoin のほか、works/ の成果物や取り込んだ WG のアプリ（wg.*）を足しても、
    # ここに名前を並べなくてよい（ERROR は管理者に届く。通数は ERROR_NOTIFY_MAX_PER_HOUR まで）。
    # ライブラリのログがうるさいときは、そのロガーだけ 'loggers' で level を上げる。
    'root': {
        'handlers': ['console', 'admin_email'],
        'level': 'INFO',
    },
    'loggers': {
        # Django の既定の受け皿（DEBUG のときだけの console・ADMINS あての mail_admins）を外し、
        # ルートに流すだけにする（二重に出さないため）
        'django': {
            'handlers': [],
            'level': 'INFO',
            'propagate': True,
        },
    },
}
