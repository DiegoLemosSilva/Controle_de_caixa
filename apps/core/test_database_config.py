"""Testes da configuração do banco de dados (PostgreSQL e SQLite) sem conexão externa."""

import os
import subprocess
import sys
from django.test import SimpleTestCase


class DatabaseConfigurationTests(SimpleTestCase):
    def run_settings(self, database_url):
        env = os.environ.copy()
        env['DATABASE_URL'] = database_url
        return subprocess.run(
            [
                sys.executable, '-c',
                'from config.settings import DATABASES, MIDDLEWARE; '
                'db = DATABASES["default"]; '
                'print(db["ENGINE"]); '
                'print(db.get("USER", "")); '
                'print(db.get("OPTIONS", {})); '
                'print(MIDDLEWARE)',
            ],
            env=env, capture_output=True, text=True, timeout=30,
        )

    def test_postgres_url_preserves_tls_options(self):
        result = self.run_settings(
            'postgresql://user:password@example.invalid/db'
            '?sslmode=require&channel_binding=require',
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('django.db.backends.postgresql', result.stdout)
        self.assertIn("'sslmode': 'require'", result.stdout)
        self.assertIn("'channel_binding': 'require'", result.stdout)

    def test_database_url_user_is_used(self):
        result = self.run_settings('postgresql://app_user:pass@example.invalid/db')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('app_user', result.stdout)

    def test_postgres_requires_url(self):
        result = self.run_settings('')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('DATABASE_URL é obrigatória', result.stderr)

    def test_non_postgres_non_sqlite_url_is_rejected(self):
        result = self.run_settings('mysql://user:pass@example.invalid/db')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('DATABASE_URL deve apontar para um banco PostgreSQL', result.stderr)

    def test_sqlite_url_is_accepted_for_development(self):
        result = self.run_settings('sqlite:///db-teste-config.sqlite3')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('django.db.backends.sqlite3', result.stdout)

    def test_sqlite_memory_url_is_accepted(self):
        result = self.run_settings('sqlite://:memory:')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('django.db.backends.sqlite3', result.stdout)
