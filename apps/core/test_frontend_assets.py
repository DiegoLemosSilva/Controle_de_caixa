from pathlib import Path
import re
from types import SimpleNamespace

from django.conf import settings
from django.contrib.staticfiles import finders
from django.template.loader import get_template, render_to_string
from django.test import SimpleTestCase


class FrontendAssetsTests(SimpleTestCase):
    def test_migrated_templates_compile_and_reference_existing_assets(self):
        assets = {
            "revenues/revenue_list.html": ["js/revenues/revenue_form.js"],
            "revenues/machine_list.html": [],
            "revenues/machine_form.html": [],
            "customers/customer_list.html": ["js/customers/customer_list.js"],
            "planning/plan_dashboard.html": ["js/planning/plan_dashboard.js"],
            "ai_assistant/analysis_list.html": ["css/ai_assistant/analysis.css"],
        }
        for template_name, paths in assets.items():
            with self.subTest(template=template_name):
                get_template(template_name)
                source = (Path(settings.BASE_DIR) / "templates" / template_name).read_text(encoding="utf-8")
                for path in paths:
                    self.assertIn(path, source)
                    self.assertIsNotNone(finders.find(path), path)

    def test_no_inline_css_or_executable_javascript_in_templates(self):
        templates_dir = Path(settings.BASE_DIR) / "templates"
        inline_code = re.compile(r"<style\b|<script\s*>|\sstyle\s*=|\son[a-z]+\s*=", re.IGNORECASE)
        for template_path in templates_dir.rglob("*.html"):
            with self.subTest(template=str(template_path.relative_to(templates_dir))):
                self.assertIsNone(inline_code.search(template_path.read_text(encoding="utf-8")))

    def test_service_worker_registration_only_for_authenticated_users(self):
        for authenticated in (False, True):
            with self.subTest(authenticated=authenticated):
                html = render_to_string("base.html", {"user": SimpleNamespace(is_authenticated=authenticated)})
                self.assertEqual("/static/js/pwa-register.js" in html, authenticated)
                if authenticated:
                    self.assertIn('data-service-worker-url="/service-worker.js"', html)
        self.assertIsNotNone(finders.find("js/pwa-register.js"))
