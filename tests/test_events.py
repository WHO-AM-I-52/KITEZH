import os
import sqlite3
import unittest

import events


class EventsFlagTests(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(':memory:')
        self.conn.execute(
            'CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)'
        )

    def tearDown(self):
        self.conn.close()

    def test_disabled_by_default(self):
        self.assertFalse(events.is_enabled('new_year', self.conn))

    def test_enable_and_disable(self):
        events.set_enabled(self.conn, 'new_year', True)
        self.assertTrue(events.is_enabled('new_year', self.conn))
        events.set_enabled(self.conn, 'new_year', False)
        self.assertFalse(events.is_enabled('new_year', self.conn))

    def test_unknown_event(self):
        self.assertFalse(events.is_enabled('nope', self.conn))
        with self.assertRaises(KeyError):
            events.set_enabled(self.conn, 'nope', True)

    def test_assets_exist(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        for meta in events.EVENTS.values():
            for key in ('css', 'js'):
                path = os.path.join(root, 'static', meta[key])
                self.assertTrue(os.path.isfile(path), path)


if __name__ == '__main__':
    unittest.main()
