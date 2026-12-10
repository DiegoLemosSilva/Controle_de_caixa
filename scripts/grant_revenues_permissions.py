"""
Script de manutenção: concede ao papel da aplicação (caixa_app_...) as
permissões necessárias nas tabelas revenues_* e receivables_* (e nas
sequências de ID), criadas pelas migrações com a credencial
administrativa (owner). Sem este grant, o papel da aplicação recebe
"permission denied for table ...".

Lê DATABASE_ADMIN_URL do ambiente ou do .env e imprime apenas o banco e
o usuário conectados (nunca a URL ou a senha).
"""

import os

import psycopg
from dotenv import dotenv_values

APP_ROLE = 'caixa_app_1ea77360ff659009'
TABLE_PREFIXES = ('revenues_', 'receivables_')

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
env_values = dotenv_values(os.path.join(BASE_DIR, '.env'))

admin_url = (
    os.environ.get('DATABASE_ADMIN_URL')
    or env_values.get('DATABASE_ADMIN_URL')
    or ''
).strip().strip("'\"")

if not admin_url:
    raise SystemExit(
        'DATABASE_ADMIN_URL não encontrada (nem no ambiente, nem no .env). '
        'Defina-a antes de executar este script.'
    )

with psycopg.connect(admin_url) as conn:
    with conn.cursor() as cur:
        cur.execute('SELECT current_database(), current_user;')
        print('Conectado a:', cur.fetchone())

        cur.execute(
            'SELECT tablename FROM pg_tables WHERE schemaname = current_schema()'
        )
        tables = sorted(
            name for (name,) in cur.fetchall() if name.startswith(TABLE_PREFIXES)
        )
        cur.execute(
            'SELECT sequencename FROM pg_sequences WHERE schemaname = current_schema()'
        )
        sequences = sorted(
            name for (name,) in cur.fetchall() if name.startswith(TABLE_PREFIXES)
        )

        for table in tables:
            cur.execute(
                f'GRANT SELECT, INSERT, UPDATE, DELETE ON "{table}" TO "{APP_ROLE}";'
            )
            print('GRANT tabela:', table)
        for sequence in sequences:
            cur.execute(f'GRANT USAGE, SELECT ON SEQUENCE "{sequence}" TO "{APP_ROLE}";')
            print('GRANT sequência:', sequence)
    conn.commit()

print('Permissões concedidas com sucesso.')
