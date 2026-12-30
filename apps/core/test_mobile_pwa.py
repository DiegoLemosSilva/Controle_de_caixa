"""Testes sem banco para navegação móvel e recursos públicos do PWA."""

import json
import struct
from pathlib import Path
from types import SimpleNamespace

from django.contrib.staticfiles import finders
from django.template.loader import render_to_string
from django.test import SimpleTestCase
from django.urls import reverse

from apps.revenues.forms import RevenueForm


class MobileNavigationTests(SimpleTestCase):
    def test_mobile_navigation_respects_operator_menu(self):
        user = SimpleNamespace(is_authenticated=True)
        operator = render_to_string('base.html', {'user': user, 'is_operator': True})
        manager = render_to_string('base.html', {'user': user, 'is_operator': False})
        self.assertIn('aria-label="Atalhos principais"', operator)
        self.assertIn(reverse('revenues:dashboard'), operator)
        self.assertNotIn(reverse('payables:payable_list'), operator)
        self.assertIn(reverse('payables:payable_list'), manager)

        def bottom_nav(html):
            start = html.index('aria-label="Atalhos principais"')
            return html[start:html.index('</nav>', start)]

        self.assertNotIn(reverse('payables:payable_list'), bottom_nav(operator))
        self.assertIn(reverse('payables:payable_list'), bottom_nav(manager))
        self.assertIn('Contas', bottom_nav(manager))
        fiado_url = reverse('receivables:fiado_list')
        self.assertIn(fiado_url, bottom_nav(manager))
        self.assertIn('Fiado', bottom_nav(manager))
        self.assertNotIn(fiado_url, bottom_nav(operator))

    def test_anonymous_has_no_mobile_navigation(self):
        html = render_to_string('base.html', {'user': SimpleNamespace(is_authenticated=False)})
        self.assertNotIn('aria-label="Atalhos principais"', html)


class MobileRevenueTests(SimpleTestCase):
    def test_gross_amount_uses_numeric_input_with_minimum(self):
        widget = RevenueForm.base_fields['gross_amount'].widget
        self.assertEqual(widget.attrs['step'], '0.01')
        self.assertEqual(str(widget.attrs['min']), '0.01')


class PWAAssetsTests(SimpleTestCase):
    def test_service_worker_served_at_root_without_authentication(self):
        response = self.client.get(reverse('service_worker'))
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response['Content-Type'].startswith('application/javascript'))
        self.assertIn('no-cache', response['Cache-Control'])
        body = b''.join(response.streaming_content).decode('utf-8')
        self.assertIn("request.method !== 'GET'", body)
        self.assertIn("request.mode === 'navigate'", body)
        self.assertIn("cache.add(OFFLINE_URL)", body)
        self.assertNotIn('cache.put(', body)

    def test_manifest_icons_exist_with_expected_dimensions(self):
        manifest = json.loads(Path(finders.find('pwa/manifest.json')).read_text(encoding='utf-8'))
        self.assertEqual(manifest['start_url'], '/')
        for icon in manifest['icons']:
            path = finders.find(icon['src'].split('?')[0].removeprefix('/static/'))
            self.assertIsNotNone(path)
            data = Path(path).read_bytes()
            self.assertEqual(data[:8], b'\x89PNG\r\n\x1a\n')
            width, height = struct.unpack('!II', data[16:24])
            self.assertEqual(f'{width}x{height}', icon['sizes'])
        self.assertIsNotNone(finders.find('icons/icon-180.png'))
        self.assertIsNotNone(finders.find('pwa/offline.html'))
