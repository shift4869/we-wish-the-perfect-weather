import sys
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

# パッケージがインストールされていない環境でも、リポジトリ直下から
# `python -m unittest` で実行できるように src を import パスへ追加する。
SRC_DIR = Path(__file__).resolve().parents[1] / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from we_wish_the_perfect_weather import util  # noqa: E402
from we_wish_the_perfect_weather.util import (  # noqa: E402
    RecordType,
    Result,
    datetime_to_date,
    datetime_to_yyyymmdd,
    find_values,
    get_now,
    get_tomorrow,
    get_yesterday,
    is_morning,
    to_builtin,
)


class FakeDateTime(datetime):
    """datetime.now() を固定するためのテスト用サブクラス。"""

    fixed_now = datetime(2026, 12, 14, 7, 30, 0)

    @classmethod
    def now(cls, tz=None):
        return cls(
            cls.fixed_now.year,
            cls.fixed_now.month,
            cls.fixed_now.day,
            cls.fixed_now.hour,
            cls.fixed_now.minute,
            cls.fixed_now.second,
            tzinfo=tz,
        )


class TestEnums(unittest.TestCase):
    def test_result_members_are_distinct(self):
        self.assertIsNot(Result.success, Result.failed)
        self.assertEqual({member.name for member in Result}, {"success", "failed"})

    def test_record_type_values(self):
        self.assertEqual(RecordType.actual.value, "actual")
        # 実装側の綴り（forcast）をそのまま固定する。
        self.assertEqual(RecordType.forcast.value, "forcast")


class TestFindValues(unittest.TestCase):
    def test_finds_values_in_nested_dict_and_list(self):
        obj = {
            "temperature": 20,
            "detail": {"temperature": 21, "humidity": 50},
            "history": [{"temperature": 19}, {"humidity": 45, "temperature": 18}],
        }
        self.assertEqual(find_values(obj, "temperature"), [20, 21, 19, 18])

    def test_returns_empty_list_when_key_is_not_found(self):
        self.assertEqual(find_values({"a": {"b": 1}}, "missing"), [])

    def test_returns_empty_list_for_non_container(self):
        self.assertEqual(find_values(123, "a"), [])
        self.assertEqual(find_values("text", "a"), [])
        self.assertEqual(find_values(None, "a"), [])
        self.assertEqual(find_values({}, "a"), [])
        self.assertEqual(find_values([], "a"), [])

    def test_predict_one_returns_single_value(self):
        obj = {"outer": {"target": "value"}}
        self.assertEqual(find_values(obj, "target", is_predict_one=True), "value")

    def test_predict_one_raises_when_not_found(self):
        with self.assertRaisesRegex(ValueError, "is not found"):
            find_values({"a": 1}, "target", is_predict_one=True)

    def test_predict_one_raises_when_multiple_found(self):
        obj = {"a": {"target": 1}, "b": {"target": 2}}
        with self.assertRaisesRegex(ValueError, "are multiple found"):
            find_values(obj, "target", is_predict_one=True)

    def test_key_white_list_limits_traversal(self):
        obj = {"keep": {"target": 1}, "skip": {"target": 2}}
        self.assertEqual(find_values(obj, "target", key_white_list=["keep"]), [1])

    def test_key_black_list_skips_traversal(self):
        obj = {"keep": {"target": 1}, "skip": {"target": 2}}
        self.assertEqual(find_values(obj, "target", key_black_list=["skip"]), [1])

    def test_finds_key_inside_matched_value(self):
        obj = {"target": {"target": "inner"}}
        self.assertEqual(find_values(obj, "target"), [{"target": "inner"}, "inner"])


class TestDateTimeHelpers(unittest.TestCase):
    def test_get_now(self):
        with patch.object(util, "datetime", FakeDateTime):
            self.assertEqual(get_now(), "2026-12-14 07:30:00")

    def test_get_tomorrow(self):
        with patch.object(util, "datetime", FakeDateTime):
            self.assertEqual(get_tomorrow(), "2026-12-15 07:30:00")

    def test_get_yesterday(self):
        with patch.object(util, "datetime", FakeDateTime):
            self.assertEqual(get_yesterday(), "2026-12-13 07:30:00")

    def test_datetime_to_date(self):
        self.assertEqual(datetime_to_date("2026-12-14 07:30:00"), "2026-12-14")

    def test_datetime_to_date_raises_for_invalid_format(self):
        with self.assertRaises(ValueError):
            datetime_to_date("2026/12/14 07:30:00")
        with self.assertRaises(ValueError):
            datetime_to_date("2026-12-14")

    def test_datetime_to_yyyymmdd(self):
        self.assertEqual(datetime_to_yyyymmdd("2026-12-14 07:30:00"), "20261214")

    def test_datetime_to_yyyymmdd_raises_for_invalid_format(self):
        with self.assertRaises(ValueError):
            datetime_to_yyyymmdd("not a datetime")

    def test_is_morning(self):
        for hour, expected in [(0, True), (7, True), (11, True), (12, False), (23, False)]:
            with self.subTest(hour=hour):
                FakeDateTime.fixed_now = datetime(2026, 12, 14, hour, 0, 0)
                with patch.object(util, "datetime", FakeDateTime):
                    self.assertEqual(is_morning(), expected)
        FakeDateTime.fixed_now = datetime(2026, 12, 14, 7, 30, 0)


class TestToBuiltin(unittest.TestCase):
    def test_primitives_are_returned_as_is(self):
        self.assertEqual(to_builtin(1), 1)
        self.assertEqual(to_builtin(1.5), 1.5)
        self.assertEqual(to_builtin("text"), "text")
        self.assertIsNone(to_builtin(None))
        self.assertTrue(to_builtin(True))

    def test_dict_values_are_converted_recursively(self):
        self.assertEqual(
            to_builtin({"a": (1, 2), "b": {"c": {3}}}),
            {"a": [1, 2], "b": {"c": [3]}},
        )

    def test_list_tuple_and_set_become_lists(self):
        self.assertEqual(to_builtin([1, (2, 3)]), [1, [2, 3]])
        self.assertEqual(to_builtin((1, 2)), [1, 2])
        self.assertEqual(sorted(to_builtin({1, 2})), [1, 2])

    def test_numpy_array_and_scalars(self):
        try:
            import numpy as np
        except ImportError:
            self.skipTest("numpy is not installed")

        self.assertEqual(to_builtin(np.array([1, 2, 3])), [1, 2, 3])
        self.assertEqual(to_builtin(np.array([[1.5], [2.5]])), [[1.5], [2.5]])

        int_value = to_builtin(np.int64(42))
        self.assertEqual(int_value, 42)
        self.assertIsInstance(int_value, int)

        float_value = to_builtin(np.float64(1.25))
        self.assertEqual(float_value, 1.25)
        self.assertIsInstance(float_value, float)

    def test_numpy_values_nested_in_containers(self):
        try:
            import numpy as np
        except ImportError:
            self.skipTest("numpy is not installed")

        self.assertEqual(
            to_builtin({"values": np.array([1, 2]), "count": np.int64(2)}),
            {"values": [1, 2], "count": 2},
        )


if __name__ == "__main__":
    unittest.main()
