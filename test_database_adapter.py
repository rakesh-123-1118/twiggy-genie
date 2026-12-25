import unittest
from contextlib import contextmanager

import core


class FakeCursor:
    def __init__(self, rows=None, rowcount=-1):
        self.description = object() if rows is not None else None
        self.rows = list(rows or [])
        self.rowcount = rowcount

    def fetchall(self):
        return self.rows


class FakeConnection:
    def __init__(self):
        self.calls = []

    def execute(self, query, parameters=()):
        self.calls.append((query, parameters))
        if query.startswith("SELECT"):
            return FakeCursor([{"profile": "{}", "cart": "{}"}], 1)
        return FakeCursor(rowcount=1)


class FakePool:
    def __init__(self):
        self.connection_instance = FakeConnection()

    @contextmanager
    def connection(self):
        yield self.connection_instance


class PostgresDatabaseTests(unittest.TestCase):
    def setUp(self):
        self.db = core.PostgresDatabase.__new__(core.PostgresDatabase)
        self.db.pool = FakePool()

    def test_execute_translates_placeholders_and_returns_mapping_rows(self):
        result = self.db.execute(
            'SELECT profile,cart FROM users WHERE id=? AND "user"=?',
            (7, 9),
        )

        self.assertEqual(
            self.db.pool.connection_instance.calls,
            [('SELECT profile,cart FROM users WHERE id=%s AND "user"=%s', (7, 9))],
        )
        self.assertEqual(result.fetchone(), {"profile": "{}", "cart": "{}"})
        self.assertIsNone(result.fetchone())

    def test_execute_preserves_update_rowcount(self):
        result = self.db.execute("UPDATE confirms SET used=1 WHERE id=?", ("confirmation",))

        self.assertEqual(result.rowcount, 1)

    def test_executescript_runs_each_statement(self):
        self.db.executescript("CREATE TABLE first_table(id INT); CREATE TABLE second_table(id INT);")

        self.assertEqual(
            [query for query, _ in self.db.pool.connection_instance.calls],
            ["CREATE TABLE first_table(id INT)", " CREATE TABLE second_table(id INT)"],
        )


if __name__ == "__main__":
    unittest.main()
