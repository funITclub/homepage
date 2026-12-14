# edit/views.py
#
# 編集画面の共通部分。ログイン必須で、公開サイトとは相互にリンクしない。
# 各編集画面（news / catalog）はここの EditorMixin と base.html を使う。

from django import forms
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.urls import reverse_lazy
from django.views.generic import FormView, TemplateView

from catalog.models import Wg, Work
from home import tea
from home.models import TeaMeet, validate_meet_url
from news.models import News


class EditorMixin(LoginRequiredMixin):
    """編集画面のビュー共通。ログイン必須＋ナビの現在地。"""

    #: base.html のナビで現在地を示す識別子（news / wg / works）
    section = ''

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['section'] = self.section
        return context


class IndexView(EditorMixin, TemplateView):
    """編集のメニュー。各項目の登録件数を出す。"""

    template_name = 'edit/index.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['news_count'] = News.objects.count()
        context['wg_count'] = Wg.objects.count()
        context['work_count'] = Work.objects.count()
        context['tea_meet_count'] = TeaMeet.objects.exclude(url='').count()
        return context


class TeaMeetForm(forms.Form):
    """お茶会の Meet のリンク。第何土曜の回ごとに 1 欄（settings.TEA_WEEKS）。

    受付を締め切った回（locked：{第何土曜: 開始日時}）の欄は変えられない（disabled。送られても今の値のまま）。
    """

    def __init__(self, *args, locked=None, **kwargs):
        super().__init__(*args, **kwargs)
        locked = locked or {}
        for week in settings.TEA_WEEKS:
            field = forms.URLField(
                label=f'第{week}土曜の回',
                required=False,
                assume_scheme='https',
                validators=[validate_meet_url],
                widget=forms.URLInput(attrs={'placeholder': 'https://meet.google.com/xxx-xxxx-xxx'}),
            )
            if week in locked:
                field.disabled = True
                field.help_text = (f'{tea.format_session(locked[week])} の回は受付を締め切ったので、'
                                   '開催が終わるまで変えられません（参加した人に出したリンクと食い違わないように）。')
            self.fields[f'week{week}'] = field


class TeaMeetView(EditorMixin, FormView):
    """お茶会の Meet のリンクを変える（/edit/tea/）。受付を締め切った回の欄は変えられない。"""

    template_name = 'edit/tea.html'
    form_class = TeaMeetForm
    success_url = reverse_lazy('edit:tea')
    section = 'tea'

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs['locked'] = tea.locked_sessions()
        return kwargs

    def get_initial(self):
        return {f'week{meet.week}': meet.url for meet in TeaMeet.objects.all()}

    def form_valid(self, form):
        for name, field in form.fields.items():
            if field.disabled:
                continue
            TeaMeet.objects.update_or_create(week=int(name[len('week'):]),
                                             defaults={'url': form.cleaned_data[name]})
        messages.success(self.request, 'お茶会の Meet のリンクを保存しました。')
        return super().form_valid(form)
