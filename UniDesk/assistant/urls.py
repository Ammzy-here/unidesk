from django.urls import path

from . import views

app_name = 'assistant'

urlpatterns = [
    path('', views.assistant_chat_view, name='chat'),
    path('api/message/', views.assistant_message_api, name='message_api'),
    path('clear/', views.assistant_clear_view, name='clear'),
]
