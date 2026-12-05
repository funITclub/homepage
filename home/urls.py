# home/urls.py

from django.urls import path

from . import views

app_name = 'home'

urlpatterns = [
    path('', views.IndexView.as_view(), name='index'),
    path('news/', views.NewsListView.as_view(), name='news_list'),
    path('wg/', views.WgListView.as_view(), name='wg_list'),
    path('works/', views.WorkListView.as_view(), name='work_list'),
    path('join/', views.JoinView.as_view(), name='join'),
    path('join/apply/', views.JoinApplyView.as_view(), name='join_apply'),
    path('join/apply/done/', views.JoinDoneView.as_view(), name='join_apply_done'),

    # お茶会。ナビには置かず、TOP のヒーローのカードから来る。
    path('tea/', views.TeaView.as_view(), name='tea'),
    path('tea/sent/', views.TeaSentView.as_view(), name='tea_sent'),

    # WG 立ち上げガイド（資料）。ナビには置かず、参加の完了画面とメールから案内する。
    path('guide/', views.GuideView.as_view(), name='guide'),
    path('guide/<slug:slug>/', views.GuideDocView.as_view(), name='guide_doc'),

    # リンク先（サブアプリの URL）が未設定の WG・成果物のためのプレースホルダ
    path('coming-soon/', views.ComingSoonView.as_view(), name='coming_soon'),
]
