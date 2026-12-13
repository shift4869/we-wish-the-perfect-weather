import sys
import tempfile
import unittest
from pathlib import Path

from sqlalchemy import inspect

from we_wish_the_perfect_weather.db_controller_base import DBControllerBase
from we_wish_the_perfect_weather.util import RecordType


class DummyDBController(DBControllerBase):
    def __init__(self, db_fullpath):
        super().__init__(db_fullpath)
        self.calls = []

    def upsert(self, params: dict) -> None:
        self.calls.append(("upsert", params))

    def select(self, limit=300) -> list[dict]:
        self.calls.append(("select", limit))
        return [{"id": 1}]

    def is_perfect(self, target_date: str, record_type: str) -> bool:
        self.calls.append(("is_perfect", target_date, record_type))
        return True


class TestDBControllerBase(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = str(Path(self.temp_dir.name) / "test.db")
        self.controller = DummyDBController(self.db_path)

    def tearDown(self):
        self.controller.engine.dispose()
        self.temp_dir.cleanup()

    def test_init(self):
        self.assertEqual(self.controller.dbname, self.db_path)
        self.assertTrue(Path(self.db_path).exists())
        self.assertIn("Weather", inspect(self.controller.engine).get_table_names())

        # 抽象クラス自体はインスタンス化できない
        with self.assertRaises(TypeError):
            DBControllerBase(self.db_path)

        # 抽象メソッドを実装していないサブクラスもインスタンス化できない
        class IncompleteDBController(DBControllerBase):
            def upsert(self, params: dict) -> None:
                pass

        with self.assertRaises(TypeError):
            IncompleteDBController(self.db_path)

        self.assertEqual(DBControllerBase.__abstractmethods__, {"upsert", "select", "is_perfect"})

    def test_upsert(self):
        params = {"target_date": "2026-12-14", "record_type": RecordType.actual.value}
        self.assertIsNone(self.controller.upsert(params))
        self.assertEqual(self.controller.calls, [("upsert", params)])

    def test_select(self):
        self.assertEqual(self.controller.select(), [{"id": 1}])
        self.assertEqual(self.controller.select(limit=10), [{"id": 1}])
        self.assertEqual(self.controller.calls, [("select", 300), ("select", 10)])

    def test_is_perfect(self):
        self.assertTrue(self.controller.is_perfect("2026-12-14", RecordType.actual.value))
        self.assertEqual(self.controller.calls, [("is_perfect", "2026-12-14", "actual")])


if __name__ == "__main__":
    if sys.argv:
        del sys.argv[1:]
    unittest.main(warnings="ignore")
