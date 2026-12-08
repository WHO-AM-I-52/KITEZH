# -*- coding: utf-8 -*-
"""Тест форматирования преамбулы договора.

Жирным выделяется название заказчика вместе с сокращением в скобках:
«Общество с ограниченной ответственностью «Ромашка» (ООО «Ромашка»)».
Генерация проверяется на реальном шаблоне: смотрим runs абзаца преамбулы
в созданном DOCX (то, что реально увидит Word).
"""
import os
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import docx

import db as db_module
import migrations as migrations_module

from contracts import documents, repository

FULL_NAME = 'Общество с ограниченной ответственностью «Ромашка»'
SHORT_NAME = 'ООО «Ромашка»'
BOLD_TEXT = f'{FULL_NAME} ({SHORT_NAME})'


class PreambleBoldTests(unittest.TestCase):

    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmpdir.cleanup)
        self.db_path = os.path.join(self._tmpdir.name, 'test.db')

        self.addCleanup(setattr, db_module, 'DB_PATH', db_module.DB_PATH)
        self.addCleanup(setattr, migrations_module, 'DB_PATH',
                        migrations_module.DB_PATH)
        self.addCleanup(setattr, db_module, '_migrated', db_module._migrated)

        db_module.DB_PATH = self.db_path
        migrations_module.DB_PATH = self.db_path
        db_module._migrated = False
        migrations_module.init_db()
        migrations_module.migrate_db()
        migrations_module.migrate_districts()
        db_module.run_migrations()

        self.conn = sqlite3.connect(self.db_path)
        self.conn.row_factory = sqlite3.Row
        self.addCleanup(self.conn.close)
        repository.ensure_contract_columns(self.conn)
        self.conn.commit()

        self.conn.execute(
            "INSERT INTO users (username, password, full_name, role)"
            " VALUES ('e', 'x', 'Исполнитель', 'contract_executor')"
        )
        uid = self.conn.execute(
            "SELECT id FROM users WHERE username='e'"
        ).fetchone()[0]
        self.contract_id = self.conn.execute(
            """INSERT INTO contracts
               (inner_number, is_free, customer_type, customer_full_name,
                customer_short_name, customer_inn, customer_kpp,
                customer_ogrn, customer_address, signatory_name,
                signatory_position, signatory_basis, contact_email,
                contact_name, project_name, executor_id, payment_scheme,
                payment_days, payment_day_type, duration_days,
                duration_day_type, total_kop, vat_percent, created_by)
               VALUES ('ДГ-2026-0001', 0, 'legal', ?,
                'ООО «Ромашка»', '5250000000', '525001001',
                '1025200000000', 'г. Нижний Новгород, ул. Тестовая, 1',
                'Петров Петр Петрович', 'генерального директора', 'Устава',
                'petrov@example.com', 'Петров Петр Петрович',
                'Тестовый проект', ?, 'prepay_100', 10, 'work', 10,
                'work', 16000000, '22', ?)""",
            (FULL_NAME, uid, uid)
        ).lastrowid
        self.conn.commit()

    def _contract(self):
        return self.conn.execute(
            'SELECT * FROM contracts WHERE id=?', (self.contract_id,)
        ).fetchone()

    def _preamble_paragraph(self):
        out = documents.generate_contract_docx(self.conn, self._contract(), [])
        self.addCleanup(os.remove, out)
        document = docx.Document(out)
        for p in documents._iter_all_paragraphs(document):
            if 'в лице генерального директора' in p.text:
                return p
        self.fail('Абзац преамбулы не найден в созданном DOCX')

    def test_full_and_short_name_are_bold(self):
        p = self._preamble_paragraph()
        bold = ''.join(r.text for r in p.runs if r.bold)
        plain = ''.join(r.text for r in p.runs if not r.bold)
        self.assertEqual(bold, BOLD_TEXT)
        self.assertTrue(plain.startswith(', именуемое в дальнейшем'))
        self.assertIn('в лице генерального директора', plain)

    def test_runs_keep_text_order(self):
        p = self._preamble_paragraph()
        self.assertTrue(p.text.startswith(BOLD_TEXT))
        bold_runs = [r for r in p.runs if r.bold]
        self.assertEqual(len(bold_runs), 1)
        self.assertEqual(bold_runs[0].text, BOLD_TEXT)

    def test_ip_preamble_has_no_bold(self):
        self.conn.execute(
            "UPDATE contracts SET customer_type='ip' WHERE id=?",
            (self.contract_id,))
        self.conn.commit()
        out = documents.generate_contract_docx(self.conn, self._contract(), [])
        self.addCleanup(os.remove, out)
        document = docx.Document(out)
        for p in documents._iter_all_paragraphs(document):
            if 'Индивидуальный предприниматель' in p.text and (
                    'именуемый в дальнейшем' in p.text):
                self.assertFalse(any(r.bold for r in p.runs))
                return
        self.fail('Абзац преамбулы ИП не найден в созданном DOCX')


if __name__ == '__main__':
    unittest.main()
