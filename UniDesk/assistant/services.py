import logging
import re
from dataclasses import dataclass
from django.conf import settings
from django.db.models import Q
from google import genai
from google.genai import errors as genai_errors

from portal.models import Department, ServiceCategory, UniversityFAQ

logger = logging.getLogger(__name__)

UNIDESK_AI_BASE_INSTRUCTIONS = """You are UniDesk AI, a friendly and professional university student services assistant.

Your job is to guide students through university services, document applications, complaint procedures and application tracking.

Explain things using simple language and clear steps.

Help students identify the correct service category and the relevant university department.

Never invent university policies, fees, deadlines or required documents.

Use the university information and FAQ knowledge base when answering official procedural questions.

When official information is unavailable, tell the student to confirm with the responsible university department.

You may explain application procedures and help students draft complaint descriptions.

You must never independently approve, reject, modify or claim to submit an official student application.

Never reveal private student records, application details, staff-only information or internal notes.

You are a guidance assistant, not an official university decision-maker."""


@dataclass
class AssistantReply:
    text: str
    interaction_id: str = ''
    suggested_category_slug: str = ''
    suggested_category_name: str = ''
    suggested_is_complaint: bool = False
    is_fallback: bool = False
    notice: str = ''


def build_knowledge_context() -> str:
    """Assemble public UniversityFAQ, ServiceCategory, and Department guidance context."""
    departments = Department.objects.filter(is_active=True).order_by('department_type', 'name')
    categories = ServiceCategory.objects.filter(is_active=True).select_related('suggested_department')
    faqs = UniversityFAQ.objects.filter(is_active=True).select_related('related_department')

    lines = [
        '\n--- PORTAL NAVIGATION & PUBLIC KNOWLEDGE BASE ---',
        'Note: Items marked [DEMO/SAMPLE] are sample hackathon guidance; always advise students to verify official policies, fees, and deadlines with the responsible department.',
        '',
        'Active University Departments:',
    ]
    for dept in departments:
        email_part = f' (Contact: {dept.contact_email})' if dept.contact_email else ''
        lines.append(f'- {dept.name} [{dept.get_department_type_display()}]{email_part}: {dept.description or "University office"}')

    lines.append('')
    lines.append('Available Service & Complaint Categories on UniDesk:')
    for cat in categories:
        dept_name = cat.suggested_department.name if cat.suggested_department else 'Central Administration Routing'
        docs_hint = f' | Sample helpful docs: {cat.required_documents_hint}' if cat.required_documents_hint else ''
        lines.append(
            f'- {cat.name} (Group: {cat.get_category_type_display()}, Type: {cat.get_request_kind_display()}, '
            f'Typical Dept: {dept_name}{docs_hint})'
        )

    lines.append('')
    lines.append('University FAQs & Procedures:')
    for faq in faqs[:30]:
        tag = '[DEMO/SAMPLE]' if faq.is_demo_data else '[OFFICIAL]'
        dept_label = f' ({faq.related_department.name})' if faq.related_department else ''
        lines.append(f'- {tag}{dept_label} Q: {faq.question}\n  A: {faq.answer}')

    lines.append('')
    lines.append('Status Meanings on UniDesk:')
    lines.append('- Submitted / Received / Assigned: Request received and routed to the relevant office.')
    lines.append('- Under Review / Investigation in Progress: Staff are reviewing documents or investigating.')
    lines.append('- Additional Information Required: Student must open the tracking page and upload/provide missing details.')
    lines.append('- Forwarded for Approval: Sent internally to an authorized approver; no physical office visit needed.')
    lines.append('- Approved -> Processing -> Ready for Collection -> Completed (or Resolved / Closed for complaints).')
    return '\n'.join(lines)


def detect_relevant_category(message_text: str, reply_text: str = '') -> ServiceCategory | None:
    """Match the most relevant active ServiceCategory for quick one-click portal navigation."""
    active_cats = {cat.name.lower(): cat for cat in ServiceCategory.objects.filter(is_active=True)}
    if not active_cats:
        return None

    msg_lower = (message_text or '').lower()
    reply_lower = (reply_text or '').lower()

    # Prefer exact active category name matches in the user's message first, then in the reply.
    for haystack in (msg_lower, reply_lower):
        if not haystack:
            continue
        for cat_name_lower, cat in sorted(active_cats.items(), key=lambda item: len(item[0]), reverse=True):
            if cat_name_lower in haystack:
                return cat

    keyword_patterns = [
        (r'\btranscript\b', 'Official Transcript Request'),
        (r'\bdegree issuance\b', 'Degree Issuance Request'),
        (r'\bprovisional\b', 'Provisional Certificate Request'),
        (r'\bbonafide\b', 'Bonafide Certificate Request'),
        (r'\benrollment verification\b', 'Enrollment Verification'),
        (r'\bcharacter certificate\b', 'Character Certificate Request'),
        (r'\bdocument verification\b', 'Document Verification'),
        (r'\bpersonal information\b', 'Personal Information Correction'),
        (r'\bresult correction\b', 'Result Correction'),
        (r'\bmarks?\b', 'Marks Entry Complaint'),
        (r'\battendance\b', 'Attendance Issue'),
        (r'\bcourse registration\b', 'Course Registration Issue'),
        (r'\bclassroom\b|\bprojector\b|\bhvac\b|\bfacility\b', 'Classroom or Facility Complaint'),
        (r'\bportal\b|\blms\b', 'Student Portal Technical Issue'),
        (r'\bfaculty\b', 'Faculty-related Complaint'),
        (r'\bvoucher\b|\bchallan\b', 'Fee Voucher Issue'),
        (r'\bscholarship\b', 'Scholarship Complaint'),
        (r'\brefund\b', 'Fee Refund Request'),
        (r'\bfee payment\b', 'Fee Payment Complaint'),
        (r'\bexam(?:ination)?\b', 'Examination Issue'),
        (r'\bresult\b', 'Result Correction'),
        (r'\bfee\b', 'Fee Payment Complaint'),
        (r'\bdegree\b', 'Degree Issuance Request'),
        (r'\bcomplaint\b', 'General University Complaint'),
    ]
    for haystack in (msg_lower, reply_lower):
        if not haystack:
            continue
        for pattern, cat_name in keyword_patterns:
            if re.search(pattern, haystack):
                match = active_cats.get(cat_name.lower())
                if match:
                    return match
    return None


def _build_local_faq_fallback(user_message: str, notice: str) -> AssistantReply:
    """Provide helpful SQLite-backed FAQ & category guidance when Gemini is unavailable."""
    tokens = [t.strip('?.!,') for t in user_message.lower().split() if len(t.strip('?.!,')) >= 3]
    faqs = UniversityFAQ.objects.filter(is_active=True).select_related('related_department')
    scored_faqs = []
    for faq in faqs:
        haystack = f'{faq.question} {faq.answer}'.lower()
        score = sum(1 for tok in tokens if tok in haystack)
        if score > 0:
            scored_faqs.append((score, faq))
    scored_faqs.sort(key=lambda pair: pair[0], reverse=True)

    category = detect_relevant_category(user_message)
    parts = []
    if scored_faqs:
        parts.append('Here is relevant guidance from our university knowledge base (sample/demo reference):')
        for _, faq in scored_faqs[:3]:
            dept_text = f' ({faq.related_department.name})' if faq.related_department else ''
            parts.append(f'• **{faq.question}**{dept_text}\n  {faq.answer}')
    else:
        parts.append(
            'You can submit any service request or complaint directly through UniDesk, receive a unique '
            '`UNI-YYYY-NNNN` tracking number, and monitor internal departmental progress from your dashboard.'
        )

    if category:
        dept = category.suggested_department.name if category.suggested_department else 'Central Administration'
        parts.append(
            f'\n**Suggested Category:** {category.name} (typically handled by {dept}).'
        )
        if category.required_documents_hint:
            parts.append(f'**Sample Helpful Documents:** {category.required_documents_hint} — please confirm final requirements with {dept}.')

    parts.append(
        '\nTo track an existing request, open **Track My Application** after signing in and enter your reference number.'
    )

    return AssistantReply(
        text='\n'.join(parts),
        suggested_category_slug=category.slug if category else '',
        suggested_category_name=category.name if category else '',
        suggested_is_complaint=(
            category.request_kind == ServiceCategory.RequestKind.COMPLAINT if category else False
        ),
        is_fallback=True,
        notice=notice,
    )


def _extract_status_code(exc: Exception) -> int | None:
    return getattr(exc, 'status_code', None) or getattr(exc, 'code', None)


def _create_interaction(
    client,
    *,
    model_name: str,
    system_instruction: str,
    user_message: str,
    previous_interaction_id: str = '',
    recent_turns: list[tuple[str, str]] | None = None,
):
    kwargs = {
        'model': model_name,
        'system_instruction': system_instruction,
        'input': user_message,
    }
    if previous_interaction_id:
        kwargs['previous_interaction_id'] = previous_interaction_id

    try:
        return client.interactions.create(**kwargs)
    except Exception as chain_exc:
        # If previous_interaction_id is expired or rejected (e.g., 400/404), retry seamlessly with recent context.
        status_code = _extract_status_code(chain_exc)
        if previous_interaction_id and status_code in (400, 404):
            history_snippet = ''
            if recent_turns:
                formatted = '\n'.join(
                    f'{role}: {msg}' for role, msg in recent_turns[-4:]
                )
                history_snippet = f'Recent conversation:\n{formatted}\n\nStudent follow-up: '
            return client.interactions.create(
                model=model_name,
                system_instruction=system_instruction,
                input=f'{history_snippet}{user_message}',
            )
        raise


def ask_unidesk_ai(
    user_message: str,
    previous_interaction_id: str = '',
    recent_turns: list[tuple[str, str]] | None = None,
) -> AssistantReply:
    """Send a student query to Google Gemini using the official google-genai Interactions API."""
    api_key = getattr(settings, 'GEMINI_API_KEY', '').strip()
    model_name = getattr(settings, 'GEMINI_MODEL', 'gemini-4-hydrogen').strip() or 'gemini-4-hydrogen'

    if not api_key or api_key == 'your_provided_api_key':
        return _build_local_faq_fallback(
            user_message,
            notice='UniDesk AI is running in offline FAQ guidance mode because GEMINI_API_KEY is not configured yet.',
        )

    system_instruction = f'{UNIDESK_AI_BASE_INSTRUCTIONS}\n{build_knowledge_context()}'
    models_to_try = [model_name]
    if model_name != 'gemini-3.5-flash-lite':
        models_to_try.append('gemini-3.5-flash-lite')

    try:
        with genai.Client(api_key=api_key, http_options={'retry_options': {'attempts': 1}}) as client:
            interaction = None
            for candidate_model in models_to_try:
                try:
                    interaction = _create_interaction(
                        client,
                        model_name=candidate_model,
                        system_instruction=system_instruction,
                        user_message=user_message,
                        previous_interaction_id=previous_interaction_id,
                        recent_turns=recent_turns,
                    )
                    break
                except Exception as model_exc:
                    status_code = _extract_status_code(model_exc)
                    if status_code in (429, 500, 502, 503, 504) and candidate_model != models_to_try[-1]:
                        logger.info(
                            'Gemini model %s unavailable (%s); falling back to %s.',
                            candidate_model,
                            status_code,
                            models_to_try[-1],
                        )
                        continue
                    raise

            reply_text = (interaction.output_text or '').strip()
            if not reply_text:
                return _build_local_faq_fallback(
                    user_message,
                    notice='Gemini returned an empty response; showing FAQ guidance instead.',
                )

            category = detect_relevant_category(user_message, reply_text)
            return AssistantReply(
                text=reply_text,
                interaction_id=getattr(interaction, 'id', '') or '',
                suggested_category_slug=category.slug if category else '',
                suggested_category_name=category.name if category else '',
                suggested_is_complaint=(
                    category.request_kind == ServiceCategory.RequestKind.COMPLAINT if category else False
                ),
                is_fallback=False,
            )

    except genai_errors.APIError as exc:
        logger.warning('Gemini APIError (%s): %s', getattr(exc, 'code', None), exc)
        code = getattr(exc, 'code', None)
        if code == 429:
            notice = 'Gemini API rate limit reached temporarily. Showing UniDesk FAQ guidance while quota resets.'
        elif code in (401, 403):
            notice = 'Gemini API key authentication failed. Please check GEMINI_API_KEY in your server .env file.'
        else:
            notice = 'Gemini AI service is temporarily unavailable. Showing UniDesk FAQ guidance instead.'
        return _build_local_faq_fallback(user_message, notice=notice)

    except Exception as exc:
        status_code = _extract_status_code(exc)
        err_str = str(exc).lower()
        logger.warning('Gemini Interactions exception (%s): %s', status_code, exc)
        if status_code == 429 or 'rate' in err_str or 'quota' in err_str:
            notice = 'Gemini API rate limit reached temporarily. Showing UniDesk FAQ guidance while quota resets.'
        elif status_code in (401, 403) or 'api key' in err_str or 'unauthorized' in err_str:
            notice = 'Gemini API key appears invalid or unauthorized. Please verify GEMINI_API_KEY in .env.'
        else:
            notice = 'Unable to reach Gemini AI right now. Showing UniDesk FAQ guidance instead.'
        return _build_local_faq_fallback(user_message, notice=notice)
