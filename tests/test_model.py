import sys
import unittest

from sqlalchemy import Boolean, Float, Integer, String, create_engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from we_wish_the_perfect_weather.model import Base, Weather


def make_kwargs(**overrides):
    kwargs = {
        "target_date": "2026-12-14",
        "record_type": "actual",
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
    kwargs.update(overrides)
    return kwargs


def make_weather(**overrides):
    return Weather(**make_kwargs(**overrides))


class TestWeatherInit(unittest.TestCase):
    def test_attributes_are_stored(self):
        weather = make_weather()
        self.assertIsNone(weather.id)
        for key, value in make_kwargs().items():
            with self.subTest(key=key):
                self.assertEqual(getattr(weather, key), value)

    def test_type_validation(self):
        invalid_cases = [
            ("target_date", 20261214),
            ("record_type", None),
            ("is_perfect", 1),
            ("is_perfect", "True"),
            ("maximum_temperature", 24),
            ("minimum_temperature", "18.0"),
            ("maximum_humidity", 65.0),
            ("minimum_humidity", "45"),
            ("maximum_precipitation_probability", 10.0),
            ("maximum_precipitation", 0),
            ("maximum_wind_speed", "2.5"),
            ("maximum_pollen_count", 3.0),
            ("registered_at", None),
        ]
        for key, invalid_value in invalid_cases:
            with self.subTest(key=key, invalid_value=invalid_value):
                with self.assertRaisesRegex(TypeError, f"{key} must be"):
                    make_weather(**{key: invalid_value})


class TestWeatherReprEqAndDict(unittest.TestCase):
    def test_repr_contains_class_name_and_fields(self):
        text = repr(make_weather())
        self.assertTrue(text.startswith("<Weather("))
        self.assertTrue(text.endswith(")>"))
        self.assertIn("target_date=2026-12-14", text)
        self.assertIn("record_type=actual", text)
        self.assertIn("is_perfect=True", text)
        self.assertNotIn("_sa_instance_state", text)

    def test_eq_depends_only_on_target_date_and_record_type(self):
        self.assertEqual(make_weather(), make_weather(maximum_temperature=30.0, is_perfect=False))
        self.assertNotEqual(make_weather(), make_weather(target_date="2026-12-15"))
        self.assertNotEqual(make_weather(), make_weather(record_type="forcast"))

    def test_eq_with_other_type_is_false(self):
        self.assertFalse(make_weather() == "2026-12-14")
        self.assertFalse(make_weather() == None)  # noqa: E711

    def test_to_dict(self):
        expected = {"id": None, **make_kwargs()}
        self.assertEqual(make_weather().to_dict(), expected)


class TestWeatherCreate(unittest.TestCase):
    def test_create_from_dict(self):
        weather = Weather.create(make_kwargs())
        self.assertIsInstance(weather, Weather)
        self.assertEqual(weather.to_dict(), {"id": None, **make_kwargs()})

    def test_create_ignores_extra_keys(self):
        weather = Weather.create({**make_kwargs(), "extra": "ignored"})
        self.assertEqual(weather.target_date, "2026-12-14")

    def test_create_raises_for_missing_key(self):
        kwargs = make_kwargs()
        del kwargs["maximum_temperature"]
        with self.assertRaisesRegex(ValueError, "Weather create failed"):
            Weather.create(kwargs)

    def test_create_raises_for_empty_or_non_dict(self):
        with self.assertRaisesRegex(ValueError, "Weather create failed"):
            Weather.create({})
        with self.assertRaisesRegex(ValueError, "Weather create failed"):
            Weather.create(None)

    def test_create_propagates_type_error(self):
        with self.assertRaisesRegex(TypeError, "maximum_temperature must be float"):
            Weather.create(make_kwargs(maximum_temperature=24))


class TestWeatherTableDefinition(unittest.TestCase):
    def test_table_name_and_columns(self):
        self.assertEqual(Weather.__tablename__, "Weather")
        self.assertEqual(
            list(Weather.__table__.columns.keys()),
            [
                "id",
                "target_date",
                "record_type",
                "is_perfect",
                "maximum_temperature",
                "minimum_temperature",
                "maximum_humidity",
                "minimum_humidity",
                "maximum_precipitation_probability",
                "maximum_precipitation",
                "maximum_wind_speed",
                "maximum_pollen_count",
                "registered_at",
            ],
        )

    def test_primary_key(self):
        self.assertEqual([column.name for column in Weather.__table__.primary_key.columns], ["id"])
        self.assertTrue(Weather.__table__.c.id.autoincrement)

    def test_column_types(self):
        columns = Weather.__table__.c
        self.assertIsInstance(columns.target_date.type, String)
        self.assertEqual(columns.target_date.type.length, 32)
        self.assertIsInstance(columns.record_type.type, String)
        self.assertEqual(columns.record_type.type.length, 256)
        self.assertIsInstance(columns.is_perfect.type, Boolean)
        self.assertIsInstance(columns.maximum_temperature.type, Float)
        self.assertIsInstance(columns.maximum_humidity.type, Integer)
        self.assertIsInstance(columns.registered_at.type, String)
        self.assertEqual(columns.registered_at.type.length, 32)

    def test_nullable(self):
        columns = Weather.__table__.c
        # target_date と registered_at は nullable=False が指定されていない。
        self.assertTrue(columns.target_date.nullable)
        self.assertTrue(columns.registered_at.nullable)
        for name in [
            "record_type",
            "is_perfect",
            "maximum_temperature",
            "minimum_temperature",
            "maximum_humidity",
            "minimum_humidity",
            "maximum_precipitation_probability",
            "maximum_precipitation",
            "maximum_wind_speed",
            "maximum_pollen_count",
        ]:
            with self.subTest(name=name):
                self.assertFalse(columns[name].nullable)


class TestWeatherDatabaseRoundTrip(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)

    def tearDown(self):
        self.engine.dispose()

    def test_insert_and_query(self):
        with Session(self.engine) as session:
            weather = make_weather()
            session.add(weather)
            session.commit()

            self.assertIsNotNone(weather.id)
            fetched = session.query(Weather).one()
            self.assertEqual(fetched.to_dict(), {"id": weather.id, **make_kwargs()})
            self.assertIs(fetched.is_perfect, True)

    def test_id_is_autoincremented(self):
        with Session(self.engine) as session:
            first = make_weather()
            second = make_weather(target_date="2026-12-15", record_type="forcast")
            session.add_all([first, second])
            session.commit()
            self.assertEqual(second.id, first.id + 1)

    def test_not_null_constraint_is_enforced(self):
        with Session(self.engine) as session:
            weather = make_weather()
            # コンストラクタの型チェックを迂回して、DB側の制約を確認する。
            weather.record_type = None
            session.add(weather)
            with self.assertRaises(IntegrityError):
                session.commit()
            session.rollback()


if __name__ == "__main__":
    if sys.argv:
        del sys.argv[1:]
    unittest.main(warnings="ignore")
