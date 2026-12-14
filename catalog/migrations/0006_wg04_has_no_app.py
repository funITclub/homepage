# 0005 は学習会をチーム（wg-benkyokai）で探して外したが、本番では1件も当たらず
# 「Webアプリを見る」が残った。WG の番号（WG-04）で外し直す。
# 当たった件数とチームの値を migrate の出力（App Service のログ）に出し、食い違いを確かめられるようにする。

from django.db import migrations


def wg04_has_no_app(apps, schema_editor):
    """学習会（WG-04）はテーマ別に学ぶ WG で、Webアプリを作らない。"""
    Wg = apps.get_model('catalog', 'Wg')
    rows = Wg.objects.filter(code='WG-04')
    for wg in rows:
        print(f'\n  WG-04 {wg.name}: GitHub のチーム={wg.github_team!r} Webアプリを作る={wg.has_app} → False')
    rows.update(has_app=False)


class Migration(migrations.Migration):

    dependencies = [
        ('catalog', '0005_wg_has_app'),
    ]

    operations = [
        migrations.RunPython(wg04_has_no_app, migrations.RunPython.noop),
    ]
