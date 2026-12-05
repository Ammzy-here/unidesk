import json
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from portal.management.commands.seed_unidesk import (
    DEPARTMENTS_DATA,
    FAQS_DATA,
    SERVICES_DATA,
)
from portal.models import Department, ServiceCategory, UniversityFAQ


class UniDeskAssistantTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        dept_map = {}
        for name, code, dtype, desc, email in DEPARTMENTS_DATA:
            dept_map[code] = Department.objects.create(
                name=name, code=code, department_type=dtype, description=desc, contact_email=email
            )
        from django.utils.text import slugify
        for idx, (name, cat_type, req_kind, dept_code, tpl_key, icon, docs_hint, desc) in enumerate(SERVICES_DATA, start=1):
            ServiceCategory.objects.create(
                name=name,
                slug=slugify(name),
                category_type=cat_type,
                request_kind=req_kind,
                suggested_department=dept_map[dept_code],
                form_template_key=tpl_key,
                icon_name=icon,
                required_documents_hint=docs_hint,
                description=desc,
                display_order=idx,
            )
        for q, a, dcode in FAQS_DATA:
            UniversityFAQ.objects.create(
                question=q, answer=a, related_department=dept_map[dcode], is_demo_data=True
            )

    @override_settings(GEMINI_API_KEY='')
    def test_assistant_graceful_fallback_without_api_key(self):
        client = Client()
        resp = client.post(
            reverse('assistant:message_api'),
            data=json.dumps({'message': 'How can I request my university transcript?'}),
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data['is_fallback'])
        self.assertIn('Official Transcript Request', data['reply'])
        self.assertEqual(data['suggested_category_name'], 'Official Transcript Request')

    @override_settings(GEMINI_API_KEY='test-valid-key', GEMINI_MODEL='gemini-4-hydrogen')
    @patch('assistant.services.genai.Client')
    def test_assistant_calls_official_interactions_sdk(self, mock_client_cls):
        fake_interaction = SimpleNamespace(
            id='int_12345',
            output_text='To request your transcript, open Submit Application and select Official Transcript Request.',
        )
        fake_client = MagicMock()
        fake_client.__enter__.return_value = fake_client
        fake_client.interactions.create.return_value = fake_interaction
        mock_client_cls.return_value = fake_client

        client = Client()
        resp = client.post(
            reverse('assistant:message_api'),
            data=json.dumps({'message': 'How can I request my university transcript?'}),
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertFalse(data['is_fallback'])
        self.assertIn('Official Transcript Request', data['reply'])
        self.assertEqual(data['suggested_category_name'], 'Official Transcript Request')

        # Second turn should pass previous_interaction_id and re-pass system_instruction
        client.post(
            reverse('assistant:message_api'),
            data=json.dumps({'message': 'What does Under Review mean?'}),
            content_type='application/json',
        )
        self.assertEqual(fake_client.interactions.create.call_count, 2)
        second_kwargs = fake_client.interactions.create.call_args_list[1].kwargs
        self.assertEqual(second_kwargs['previous_interaction_id'], 'int_12345')
        self.assertIn('system_instruction', second_kwargs)
        self.assertEqual(second_kwargs['model'], 'gemini-4-hydrogen')

    @override_settings(GEMINI_API_KEY='bad-key', GEMINI_MODEL='gemini-4-hydrogen')
    @patch('assistant.services.genai.Client')
    def test_assistant_handles_rate_limit_gracefully(self, mock_client_cls):
        class FakeRateLimit(Exception):
            status_code = 429

        fake_client = MagicMock()
        fake_client.__enter__.return_value = fake_client
        fake_client.interactions.create.side_effect = FakeRateLimit('Quota exceeded')
        mock_client_cls.return_value = fake_client

        client = Client()
        resp = client.post(
            reverse('assistant:message_api'),
            data=json.dumps({'message': 'Which department handles examination issues?'}),
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data['is_fallback'])
        self.assertIn('rate limit', data['notice'].lower())

    def test_invalid_message_types_return_bad_request(self):
        for data in ('[]', 'null', '{"message":42}', '{"message":""}', '{'):
            with self.subTest(data=data):
                response = self.client.post(reverse('assistant:message_api'), data=data,
                                            content_type='application/json')
                self.assertEqual(response.status_code, 400)
                self.assertIn('error', response.json())

    @override_settings(GEMINI_API_KEY='')
    def test_complaint_link_survives_refresh(self):
        response = self.client.post(reverse('assistant:message_api'),
                                    {'message': 'I need to submit a complaint'})
        url = response.json()['suggested_category_url']
        self.assertTrue(url.startswith(reverse('portal:submit_complaint') + '?'))
        self.assertContains(self.client.get(reverse('assistant:chat')), f'href="{url}"')

    @override_settings(GEMINI_API_KEY='test-valid-key', GEMINI_MODEL='gemini-4-hydrogen')
    @patch('assistant.services.genai.Client')
    def test_assistant_falls_back_to_flash_lite_on_503(self, mock_client_cls):
        class FakeUnavailable(Exception):
            status_code = 503

        fake_interaction = SimpleNamespace(
            id='int_fallback_1',
            output_text='You can submit an Official Transcript Request from your dashboard.',
        )
        fake_client = MagicMock()
        fake_client.__enter__.return_value = fake_client
        fake_client.interactions.create.side_effect = [
            FakeUnavailable('Service unavailable'),
            fake_interaction,
        ]
        mock_client_cls.return_value = fake_client

        resp = self.client.post(
            reverse('assistant:message_api'),
            data=json.dumps({'message': 'How do I request a transcript?'}),
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertFalse(data['is_fallback'])
        self.assertEqual(data['notice'], '')
        self.assertEqual(
            [c.kwargs['model'] for c in fake_client.interactions.create.call_args_list],
            ['gemini-4-hydrogen', 'gemini-3.5-flash-lite'],
        )

    def test_detect_relevant_category_prefers_specific_issue_over_degree_keyword(self):
        from assistant.services import detect_relevant_category

        cat = detect_relevant_category(
            'I am in a BS degree program and have a broken classroom projector',
            'Please submit a complaint.',
        )
        self.assertIsNotNone(cat)
        self.assertEqual(cat.name, 'Classroom or Facility Complaint')
