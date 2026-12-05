from django.conf import settings
from django.db import models


class ChatConversation(models.Model):
    """Stores a student's or visitor's conversation thread with UniDesk AI."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='ai_conversations',
    )
    session_key = models.CharField(max_length=64, blank=True, db_index=True)
    last_interaction_id = models.CharField(max_length=255, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-updated_at']

    def __str__(self) -> str:
        owner = self.user.username if self.user else f'guest:{self.session_key[:8]}'
        return f'UniDesk AI Chat ({owner})'


class ChatMessage(models.Model):
    """Single message turn inside a UniDesk AI conversation."""

    class Sender(models.TextChoices):
        USER = 'USER', 'Student'
        ASSISTANT = 'ASSISTANT', 'UniDesk AI'

    conversation = models.ForeignKey(
        ChatConversation,
        on_delete=models.CASCADE,
        related_name='messages',
    )
    sender = models.CharField(max_length=20, choices=Sender.choices)
    content = models.TextField()
    suggested_category_slug = models.CharField(max_length=140, blank=True)
    is_fallback = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['created_at', 'id']

    def __str__(self) -> str:
        return f'{self.sender}: {self.content[:50]}'
