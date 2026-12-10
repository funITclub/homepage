from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('console', '0004_suspiciousaccess'),
    ]

    operations = [
        migrations.AddField(
            model_name='suspiciousaccess',
            name='status',
            field=models.PositiveSmallIntegerField(blank=True, null=True, verbose_name='返した状態コード'),
        ),
        migrations.AddField(
            model_name='suspiciousaccess',
            name='size',
            field=models.PositiveIntegerField(blank=True, null=True, verbose_name='返したバイト数'),
        ),
        migrations.AddField(
            model_name='pendingview',
            name='size',
            field=models.PositiveIntegerField(blank=True, null=True, verbose_name='返したバイト数'),
        ),
    ]
