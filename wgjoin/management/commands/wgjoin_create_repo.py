# WG のリポジトリを、決まった形で1回で作る（運営が手元で流す）。
#
#   python manage.py wgjoin_create_repo <名前> [--description "何を作る WG か"]
#
#   <名前> は countdown でも wg-countdown でもよい。リポジトリとチームは wg-<名前> になる。
#
# やること（何度流しても壊れない。できているところは飛ばす）
#   1. wg-template から、公開のリポジトリ funITclub/wg-<名前> を作る
#   2. homepage のルールセット「main」を写して掛ける（テンプレートからは引き継がれないため）
#   3. チーム wg-<名前> を作り（公開範囲は Visible。流した人が maintainer で入る）、Write を付ける
#   4. 公開・ルール4つ・チームの Write が効いているかを確かめる
#
# WG の main に入ったものは、次のデプロイでそのまま本番に載る（deploy.txt の「WG のアプリを載せる」）。
# だから main は GitHub のルールセットで守る。無料プランでは公開のリポジトリにしか掛けられない。
#
# 流すのは org の管理者のアカウント。gh（GitHub CLI）の権限をそのまま使い、鍵はどこにも置かない。
# 作業部屋（Dev Container）には gh が無いので、gh を入れた手元のパソコンで流す。
# 既定のアカウントが別なら、そのときだけ切り替える：
#   GH_TOKEN=$(gh auth token --user <管理者のアカウント>) python manage.py wgjoin_create_repo countdown
#
# 自動では動かさない（テンプレートのワークフローやサーバーで動かすと、ルールを外せる強い鍵を
# どこかに置くことになり、WG のメンバーやサーバーの乗っ取りでルールを外されうるため）。
#
# すでに非公開のリポジトリがあるときは止まる。公開にすると過去の履歴まで誰でも読めるので、
# 履歴に秘密情報が無いのを確かめてから --make-public を付けて流し直す。

import json
import re
import subprocess
import time

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from wgjoin.links import is_wg_team

TEMPLATE_REPO = 'wg-template'

#: ルールセットの手本。homepage の main と同じ守りにする
RULESET_SOURCE_REPO = 'homepage'
RULESET_NAME = 'main'

#: main に効いているべきルール（homepage と同じ4つ）
EXPECTED_RULES = {'deletion', 'non_fast_forward', 'pull_request', 'required_status_checks'}

#: テンプレートの中身が写り終わるのを待つ回数と間隔（秒）
WAIT_TRIES = 30
WAIT_SECONDS = 2


class GhError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def gh_api(method, path, data=None):
    """gh api を呼んで JSON を返す。HTTP のエラーは GhError（status 付き）にする。"""
    command = ['gh', 'api', '-X', method, path, '-H', 'Accept: application/vnd.github+json']
    if data is not None:
        command += ['--input', '-']
    try:
        result = subprocess.run(command, input=json.dumps(data) if data is not None else None,
                                capture_output=True, text=True, check=False)
    except FileNotFoundError:
        raise CommandError('gh（GitHub CLI）が見つかりません。https://cli.github.com/ から入れてください。')
    if result.returncode != 0:
        found = re.search(r'HTTP (\d{3})', result.stderr)
        raise GhError(int(found.group(1)) if found else 0, (result.stderr or result.stdout).strip())
    return json.loads(result.stdout) if result.stdout.strip() else None


def ruleset_payload(ruleset):
    """取ってきたルールセットから、別のリポジトリに掛けられる形（id などを落とした形）を作る。"""
    return {
        'name': ruleset['name'],
        'target': ruleset['target'],
        'enforcement': ruleset['enforcement'],
        'conditions': ruleset['conditions'],
        'bypass_actors': ruleset.get('bypass_actors', []),
        'rules': [{'type': rule['type'], **({'parameters': rule['parameters']} if rule.get('parameters') else {})}
                  for rule in ruleset['rules']],
    }


class Command(BaseCommand):
    help = 'WG のリポジトリを作り、公開・ルールセット・チームの Write まで1回で整える'

    #: テストで差し替える
    api = staticmethod(gh_api)
    sleep = staticmethod(time.sleep)

    def add_arguments(self, parser):
        parser.add_argument('name', help='WG の名前（countdown または wg-countdown）')
        parser.add_argument('--description', default='', help='リポジトリとチームの説明（何を作る WG か）')
        parser.add_argument('--make-public', action='store_true',
                            help='すでにある非公開のリポジトリを公開にする（履歴に秘密情報が無いのを確かめてから）')

    def handle(self, *args, name, description, make_public, **options):
        self.org = settings.GITHUB_ORG
        slug = name if name.startswith('wg-') else f'wg-{name}'
        if not is_wg_team(slug):
            raise CommandError('名前は英小文字・数字・ハイフンにしてください（例: countdown → wg-countdown）。')
        self.check_admin()
        self.ensure_repo(slug, description, make_public)
        self.ensure_ruleset(slug)
        self.ensure_team(slug, description)
        self.verify(slug)
        self.stdout.write(self.style.SUCCESS(f'\nできました: https://github.com/{self.org}/{slug}'))
        self.stdout.write(
            '次にやること（ガイド「リポジトリの作り方と運用」）\n'
            f'  - 編集画面の WG紹介で、その WG の「GitHub のチーム」に {slug} を入れる（「WG に参加」が出る）\n'
            '  - アプリを本番に載せるときは、deploy.txt の「WG のアプリを載せる」（App・Secrets・wg-apps.yml）')

    def call(self, method, path, data=None):
        try:
            return self.api(method, path, data)
        except GhError as error:
            if error.status in (401, 403):
                raise CommandError(
                    f'GitHub に断られました（{error.status}）。org の管理者のアカウントで流してください。\n'
                    '  GH_TOKEN=$(gh auth token --user <管理者のアカウント>) python manage.py wgjoin_create_repo ...\n'
                    f'{error}')
            raise

    def exists(self, path):
        try:
            return self.call('GET', path)
        except GhError as error:
            if error.status == 404:
                return None
            raise

    def check_admin(self):
        membership = self.exists(f'user/memberships/orgs/{self.org}')
        if not membership or membership.get('role') != 'admin' or membership.get('state') != 'active':
            raise CommandError(f'{self.org} の管理者のアカウントで流してください（gh の既定のアカウントが違うかもしれません）。\n'
                               '  GH_TOKEN=$(gh auth token --user <管理者のアカウント>) python manage.py wgjoin_create_repo ...')

    def ensure_repo(self, slug, description, make_public):
        repo = self.exists(f'repos/{self.org}/{slug}')
        if repo is None:
            self.call('POST', f'repos/{self.org}/{TEMPLATE_REPO}/generate', {
                'owner': self.org, 'name': slug, 'description': description,
                'private': False, 'include_all_branches': False,
            })
            self.stdout.write(f'リポジトリを作りました（公開）: {self.org}/{slug}')
        elif repo.get('private'):
            if not make_public:
                raise CommandError(
                    f'{self.org}/{slug} は非公開のリポジトリとしてすでにあります。公開にすると過去の履歴まで誰でも読めます。\n'
                    '履歴に秘密情報（鍵・パスワード・.env など）が無いのを確かめてから、--make-public を付けて流し直してください。')
            self.call('PATCH', f'repos/{self.org}/{slug}', {'visibility': 'public'})
            self.stdout.write(f'リポジトリを公開にしました: {self.org}/{slug}')
        else:
            self.stdout.write(f'リポジトリはもうあります（公開）: {self.org}/{slug}')

        # テンプレートの中身が写り終わり、main ができるまで待つ（ルールセットは main に掛けるため）
        for _ in range(WAIT_TRIES):
            if self.exists(f'repos/{self.org}/{slug}/branches/main'):
                return
            self.sleep(WAIT_SECONDS)
        raise CommandError(f'{self.org}/{slug} に main ができません。少し待ってから流し直してください。')

    def ensure_ruleset(self, slug):
        source = self.find_ruleset(RULESET_SOURCE_REPO)
        if source is None:
            raise CommandError(f'手本のルールセット「{RULESET_NAME}」が {self.org}/{RULESET_SOURCE_REPO} にありません。')
        payload = ruleset_payload(self.call('GET', f'repos/{self.org}/{RULESET_SOURCE_REPO}/rulesets/{source}'))
        current = self.find_ruleset(slug)
        if current is None:
            self.call('POST', f'repos/{self.org}/{slug}/rulesets', payload)
            self.stdout.write(f'ルールセット「{RULESET_NAME}」を掛けました（{RULESET_SOURCE_REPO} と同じ）')
        else:
            self.call('PUT', f'repos/{self.org}/{slug}/rulesets/{current}', payload)
            self.stdout.write(f'ルールセット「{RULESET_NAME}」を {RULESET_SOURCE_REPO} と同じ中身にしました')

    def find_ruleset(self, repo):
        for ruleset in self.call('GET', f'repos/{self.org}/{repo}/rulesets') or []:
            if ruleset.get('name') == RULESET_NAME:
                return ruleset['id']
        return None

    def ensure_team(self, slug, description):
        if self.exists(f'orgs/{self.org}/teams/{slug}') is None:
            # privacy=closed は画面の「Visible」。作った人（流した運営）が maintainer で入る
            self.call('POST', f'orgs/{self.org}/teams', {
                'name': slug, 'description': description, 'privacy': 'closed',
            })
            self.stdout.write(f'チームを作りました: {slug}')
        else:
            self.stdout.write(f'チームはもうあります: {slug}')
        self.call('PUT', f'orgs/{self.org}/teams/{slug}/repos/{self.org}/{slug}', {'permission': 'push'})
        self.stdout.write(f'チーム {slug} に Write を付けました（メンバーは入れない。本人が「WG に参加」から入る）')

    def verify(self, slug):
        problems = []
        repo = self.call('GET', f'repos/{self.org}/{slug}')
        if repo.get('private'):
            problems.append('リポジトリが公開になっていない')
        rules = {rule['type'] for rule in self.call('GET', f'repos/{self.org}/{slug}/rules/branches/main') or []}
        if missing := EXPECTED_RULES - rules:
            problems.append(f'main に効いていないルールがある: {", ".join(sorted(missing))}')
        teams = {team['slug']: team.get('permission') for team in
                 self.call('GET', f'repos/{self.org}/{slug}/teams') or []}
        if teams.get(slug) != 'push':
            problems.append(f'チーム {slug} に Write が付いていない')
        if problems:
            raise CommandError('確かめたら、整っていないところがありました。\n  - ' + '\n  - '.join(problems))
        self.stdout.write('確かめました: 公開・main のルール4つ・チームの Write')
