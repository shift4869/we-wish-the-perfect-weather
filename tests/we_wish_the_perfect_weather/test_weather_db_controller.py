import sys
import tempfile
import unittest
from pathlib import Path

from sqlalchemy import inspect
from sqlalchemy.orm import Session

from we_wish_the_perfect_weather.model import Weather
from we_wish_the_perfect_weather.util import RecordType
from we_wish_the_perfect_weather.weather_db_controller import WeatherDBController


def make_params(**overrides):
    params = {
        "target_date": "2026-12-14",
        "record_type": RecordType.actual.value,
        "is_perfect": True,
        "maximum_temperature": 24.5,
        "minimum_temperature": 18.0,
        "maximum_humidity": 65,
        "minimum_humidity": 45,
        "maximum_precipitation_probability": 10,
        "maximum_precipitation": 0.0,
        "maximum_wind_speed": 2.5,
        "maximum_pollen_count": 3,
        "registered_at": "2026-12-14 07:30:00",
    }
    params.update(overrides)
    return params


class TestWeatherDBController(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = str(Path(self.temp_dir.name) / "test.db")
        self.controller = WeatherDBController(db_fullpath=self.db_path)

    def tearDown(self):
        self.controller.engine.dispose()
        self.temp_dir.cleanup()

    def test_init(self):
        self.assertEqual(self.controller.dbname, self.db_path)
        self.assertTrue(Path(self.db_path).exists())
        self.assertIn("Weather", inspect(self.controller.engine).get_table_names())

    def test_upsert(self):
        # INSERT
        self.controller.upsert(make_params())
        records = self.controller.select()
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["target_date"], "2026-12-14")
        self.assertEqual(records[0]["maximum_temperature"], 24.5)
        inserted_id = records[0]["id"]

        # 同じ target_date / record_type は UPDATE になる
        self.controller.upsert(make_params(maximum_temperature=30.0, is_perfect=False))
        records = self.controller.select()
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["id"], inserted_id)
        self.assertEqual(records[0]["maximum_temperature"], 30.0)
        self.assertFalse(records[0]["is_perfect"])

        # record_type が違えば別レコードになる
        self.controller.upsert(make_params(record_type=RecordType.forecast.value))
        self.assertEqual(len(self.controller.select()), 2)

        # target_date が違えば別レコードになる
        self.controller.upsert(make_params(target_date="2026-12-15"))
        self.assertEqual(len(self.controller.select()), 3)

    def test_select(self):
        self.assertEqual(self.controller.select(), [])

        self.controller.upsert(make_params(target_date="2026-12-12"))
        self.controller.upsert(make_params(target_date="2026-12-13"))
        self.controller.upsert(make_params(target_date="2026-12-14"))

        # idの降順で返る
        records = self.controller.select()
        self.assertEqual([r["target_date"] for r in records], ["2026-12-14", "2026-12-13", "2026-12-12"])

        # limitが効く
        records = self.controller.select(limit=2)
        self.assertEqual([r["target_date"] for r in records], ["2026-12-14", "2026-12-13"])

    def test_select_by_target_date(self):
        self.controller.upsert(make_params())
        self.controller.upsert(make_params(record_type=RecordType.forecast.value))
        self.controller.upsert(make_params(target_date="2026-12-15"))

        records = self.controller.select_by_target_date("2026-12-14", RecordType.actual.value)
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["record_type"], "actual")

        records = self.controller.select_by_target_date("2026-12-14", RecordType.forecast.value)
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["record_type"], "forecast")

        self.assertEqual(self.controller.select_by_target_date("2026-12-16", RecordType.actual.value), [])

    def test_is_perfect(self):
        self.controller.upsert(make_params(is_perfect=True))
        self.controller.upsert(make_params(target_date="2026-12-15", is_perfect=False))

        self.assertTrue(self.controller.is_perfect("2026-12-14", RecordType.actual.value))
        self.assertFalse(self.controller.is_perfect("2026-12-15", RecordType.actual.value))

        # レコードが存在しない場合
        self.assertFalse(self.controller.is_perfect("2026-12-16", RecordType.actual.value))
        self.assertFalse(self.controller.is_perfect("2026-12-14", RecordType.forecast.value))

        # 同じ target_date / record_type のレコードが複数ある場合
        with Session(self.controller.engine) as session:
            session.add(Weather.create(make_params()))
            session.commit()
        self.assertFalse(self.controller.is_perfect("2026-12-14", RecordType.actual.value))


if __name__ == "__main__":
    if sys.argv:
        del sys.argv[1:]
    unittest.main(warnings="ignore")
