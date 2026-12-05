import json
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from portal.models import ServiceCategory, UniversityFAQ
from .models import ChatConversation, ChatMessage
from .services import ask_unidesk_ai

SUGGESTED_QUESTIONS = [
    'How do I apply for a transcript?',
    'How do I submit a complaint?',
    'Which documents are required for degree issuance?',
    'How can I track my application?',
    'Which department handles examination issues?',
]


def _get_or_create_conversation(request) -> ChatConversation:
    if request.user.is_authenticated:
        conv = ChatConversation.objects.filter(user=request.user, is_active=True).first()
        if not conv:
            conv = ChatConversation.objects.create(user=request.user, is_active=True)
        return conv

    if not request.session.session_key:
        request.session.create()
    sess_key = request.session.session_key
    conv = ChatConversation.objects.filter(
        user__isnull=True, session_key=sess_key, is_active=True
    ).first()
    if not conv:
        conv = ChatConversation.objects.create(session_key=sess_key, is_active=True)
    return conv


def category_url(slug, is_complaint):
    route = 'portal:submit_complaint' if is_complaint else 'portal:submit_application'
    return reverse(route, query={'service': slug})


def assistant_chat_view(request):
    conversation = _get_or_create_conversation(request)
    chat_messages = list(conversation.messages.all())
    slugs = {msg.suggested_category_slug for msg in chat_messages if msg.suggested_category_slug}
    categories = ServiceCategory.objects.filter(is_active=True, slug__in=slugs)
    links = {
        cat.slug: category_url(cat.slug, cat.request_kind == ServiceCategory.RequestKind.COMPLAINT)
        for cat in categories
    }
    for msg in chat_messages:
        msg.form_url = links.get(msg.suggested_category_slug, '')
    faqs = UniversityFAQ.objects.filter(is_active=True).select_related('related_department')[:8]
    return render(
        request,
        'assistant/chat.html',
        {
            'conversation': conversation,
            'chat_messages': chat_messages,
            'suggested_questions': SUGGESTED_QUESTIONS,
            'faqs': faqs,
        },
    )


@require_POST
def assistant_message_api(request):
    if request.content_type == 'application/json':
        try:
            payload = json.loads(request.body)
        except (ValueError, UnicodeDecodeError):
            return JsonResponse({'error': 'Enter a valid JSON message.'}, status=400)
        message = payload.get('message') if isinstance(payload, dict) else None
    else:
        message = request.POST.get('message')
    if not isinstance(message, str):
        return JsonResponse({'error': 'The message must be text.'}, status=400)
    user_message = message.strip()

    if not user_message:
        return JsonResponse({'error': 'Please enter a question for UniDesk AI.'}, status=400)
    if len(user_message) > 2000:
        return JsonResponse({'error': 'Message is too long (max 2000 characters).'}, status=400)

    conversation = _get_or_create_conversation(request)
    recent_turns = [
        (msg.get_sender_display(), msg.content)
        for msg in conversation.messages.order_by('-created_at')[:8]
    ][::-1]

    ChatMessage.objects.create(
        conversation=conversation,
        sender=ChatMessage.Sender.USER,
        content=user_message,
    )

    reply = ask_unidesk_ai(
        user_message=user_message,
        previous_interaction_id=conversation.last_interaction_id,
        recent_turns=recent_turns,
    )

    if reply.interaction_id:
        conversation.last_interaction_id = reply.interaction_id
        conversation.save(update_fields=['last_interaction_id', 'updated_at'])

    ChatMessage.objects.create(
        conversation=conversation,
        sender=ChatMessage.Sender.ASSISTANT,
        content=reply.text,
        suggested_category_slug=reply.suggested_category_slug,
        is_fallback=reply.is_fallback,
    )

    action_url = ''
    if reply.suggested_category_slug:
        action_url = category_url(reply.suggested_category_slug, reply.suggested_is_complaint)

    return JsonResponse(
        {
            'reply': reply.text,
            'suggested_category_name': reply.suggested_category_name,
            'suggested_category_url': action_url,
            'is_fallback': reply.is_fallback,
            'notice': reply.notice,
        }
    )


@require_POST
def assistant_clear_view(request):
    conversation = _get_or_create_conversation(request)
    conversation.is_active = False
    conversation.save(update_fields=['is_active', 'updated_at'])
    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        return JsonResponse({'cleared': True})
    return redirect('assistant:chat')
