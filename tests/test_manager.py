import sys
import tempfile
import unittest
from pathlib import Path

import httpx
import orjson
from freezegun import freeze_time
from mock import MagicMock, call, patch

from we_wish_the_perfect_weather import manager as manager_module
from we_wish_the_perfect_weather.manager import Manager
from we_wish_the_perfect_weather.util import RecordType, Result

CONFIG = {
    "open_meteo": {"latitude": "35.6895", "longitude": "139.6917"},
    "pollen_count": {"citycode": "13101"},
    "db": {"save_path": "db_dir", "save_file_name": "PW_DB.db"},
    "notification": {"perfect": True, "imperfect": True},
    "discord_webhook_url": {"is_post_discord_notify": True, "webhook_url": "https://discord.example.com/webhook"},
}


def make_info(**overrides):
    info = {
        "target_date": "2026-12-14",
        "record_type": RecordType.actual.value,
        "maximum_temperature": 24.5,
        "minimum_temperature": 18.0,
        "maximum_humidity": 65,
        "minimum_humidity": 45,
        "maximum_precipitation_probability": 10,
        "maximum_precipitation": 0.0,
        "maximum_wind_speed": 2.5,
        "maximum_pollen_count": 3,
    }
    info.update(overrides)
    return info


class TestManager(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        config_path = Path(self.temp_dir.name) / "config.json"
        config_path.write_bytes(orjson.dumps(CONFIG))
        template_path = Path(self.temp_dir.name) / "msg.html"
        template_path.write_text("target={{ record.target_date }} perfect={{ record.is_perfect }}")

        with (
            patch.object(Manager, "CONFIG_PATH", str(config_path)),
            patch.object(Manager, "MSG_TEMPLATE_PATH", str(template_path)),
            patch.object(manager_module, "OpenMeteoFetcher") as open_meteo_fetcher,
            patch.object(manager_module, "PollenCountFetcher") as pollen_count_fetcher,
            patch.object(manager_module, "WeatherDBController") as weather_db_controller,
            freeze_time("2026-12-14 07:30:00"),
        ):
            self.manager = Manager(is_force=False)
            self.mock_open_meteo_fetcher = open_meteo_fetcher
            self.mock_pollen_count_fetcher = pollen_count_fetcher
            self.mock_weather_db_controller = weather_db_controller

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_init(self):
        self.assertFalse(self.manager.is_force)
        self.assertEqual(self.manager.config, CONFIG)
        self.assertEqual(
            self.manager.fetcher_list,
            [self.mock_open_meteo_fetcher.return_value, self.mock_pollen_count_fetcher.return_value],
        )
        self.mock_open_meteo_fetcher.assert_called_once_with(CONFIG)
        self.mock_pollen_count_fetcher.assert_called_once_with(CONFIG)
        self.mock_weather_db_controller.assert_called_once_with(Path("db_dir") / "PW_DB.db")
        self.assertEqual(self.manager.weather_db, self.mock_weather_db_controller.return_value)
        self.assertEqual(
            self.manager.msg_template.render(record={"target_date": "2026-12-14", "is_perfect": True}),
            "target=2026-12-14 perfect=True",
        )
        self.assertEqual(self.manager.registered_at, "2026-12-14 07:30:00")

    def test_check_perfection(self):
        self.assertEqual(self.manager.check_perfection(make_info()), [True] * 8)

        # 境界値
        self.assertEqual(
            self.manager.check_perfection(
                make_info(
                    maximum_temperature=28,
                    minimum_temperature=18,
                    maximum_humidity=70,
                    minimum_humidity=40,
                    maximum_precipitation_probability=10,
                    maximum_precipitation=0,
                    maximum_wind_speed=3,
                    maximum_pollen_count=9,
                )
            ),
            [True] * 8,
        )

        # 各基準を1つずつ外す
        invalid_cases = [
            ({"maximum_temperature": 28.1}, 0),
            ({"maximum_temperature": 17.9}, 0),
            ({"minimum_temperature": 28.1}, 1),
            ({"minimum_temperature": 17.9}, 1),
            ({"maximum_humidity": 71}, 2),
            ({"minimum_humidity": 39}, 3),
            ({"maximum_precipitation_probability": 11}, 4),
            ({"maximum_precipitation": 0.1}, 5),
            ({"maximum_wind_speed": 3.1}, 6),
            ({"maximum_pollen_count": 10}, 7),
        ]
        for overrides, index in invalid_cases:
            with self.subTest(overrides=overrides):
                result = self.manager.check_perfection(make_info(**overrides))
                self.assertFalse(result[index])
                self.assertEqual(sum(result), 7)

        # 構造が不正な場合
        with self.assertRaisesRegex(ValueError, "info structure is invalid"):
            self.manager.check_perfection({})
        info = make_info()
        del info["maximum_temperature"]
        with self.assertRaisesRegex(ValueError, "info structure is invalid"):
            self.manager.check_perfection(info)

    def test_post_discord_notify(self):
        response = MagicMock()
        with patch.object(manager_module.httpx, "post", return_value=response) as post:
            result = self.manager.post_discord_notify("hello")

        self.assertEqual(result, Result.success)
        post.assert_called_once()
        args, kwargs = post.call_args
        self.assertEqual(args, ("https://discord.example.com/webhook",))
        self.assertEqual(kwargs["headers"], {"Content-Type": "application/json"})
        self.assertEqual(orjson.loads(kwargs["data"]), {"content": "```hello```"})
        response.raise_for_status.assert_called_once_with()

        # HTTPエラーはそのまま伝わる
        error_response = MagicMock()
        error_response.raise_for_status.side_effect = httpx.HTTPStatusError(
            "error", request=MagicMock(), response=MagicMock()
        )
        with patch.object(manager_module.httpx, "post", return_value=error_response):
            with self.assertRaises(httpx.HTTPStatusError):
                self.manager.post_discord_notify("hello")

    def test_make_natural_sentence(self):
        # 完璧な一日
        self.assertEqual(
            self.manager.make_natural_sentence(make_info(), RecordType.actual.value),
            "'完璧な一日'でした。",
        )
        self.assertEqual(
            self.manager.make_natural_sentence(
                make_info(record_type=RecordType.forecast.value), RecordType.forecast.value
            ),
            "'完璧な一日'になるでしょう。",
        )

        # 気温・湿度の異常
        self.assertEqual(
            self.manager.make_natural_sentence(make_info(maximum_temperature=30.0), RecordType.actual.value),
            "高温の異常気象でした。",
        )
        self.assertEqual(
            self.manager.make_natural_sentence(make_info(record_type=RecordType.forecast.value, minimum_temperature=10.0), RecordType.forecast.value),
            "低温の異常気象になるでしょう。",
        )
        self.assertEqual(
            self.manager.make_natural_sentence(
                make_info(maximum_temperature=30.0, minimum_temperature=10.0), RecordType.actual.value
            ),
            "高温かつ低温、の異常気象でした。",
        )
        self.assertEqual(
            self.manager.make_natural_sentence(make_info(maximum_humidity=80), RecordType.actual.value),
            "多湿の異常気象でした。",
        )
        self.assertEqual(
            self.manager.make_natural_sentence(
                make_info(maximum_humidity=80, minimum_humidity=30), RecordType.actual.value
            ),
            "、多湿かつ乾燥の異常気象でした。",
        )

        # 雨・風・花粉
        self.assertEqual(
            self.manager.make_natural_sentence(
                make_info(maximum_temperature=30.0, maximum_precipitation_probability=50),
                RecordType.actual.value,
            ),
            "高温で、雨が降った異常気象でした。",
        )
        self.assertEqual(
            self.manager.make_natural_sentence(
                make_info(record_type=RecordType.forecast.value, maximum_temperature=30.0, maximum_wind_speed=5.0),
                RecordType.forecast.value,
            ),
            "高温で、風が強い異常気象になるでしょう。",
        )
        self.assertEqual(
            self.manager.make_natural_sentence(
                make_info(maximum_temperature=30.0, maximum_pollen_count=20),
                RecordType.actual.value,
            ),
            "高温で、花粉が多かった異常気象でした。",
        )

        # 構造が不正な場合
        with self.assertRaisesRegex(ValueError, "info structure is invalid"):
            self.manager.make_natural_sentence({}, RecordType.actual.value)

    def test_register(self):
        open_meteo_info = {k: v for k, v in make_info().items() if k != "maximum_pollen_count"}
        pollen_info = {
            "target_date": "2026-12-14",
            "record_type": RecordType.actual.value,
            "maximum_pollen_count": 3,
        }
        self.manager.fetcher_list[0].interpret.return_value = open_meteo_info
        self.manager.fetcher_list[1].interpret.return_value = pollen_info

        # 完璧な一日で、通知が有効な場合
        with patch.object(self.manager, "post_discord_notify") as post_discord_notify:
            result = self.manager.register("2026-12-14", RecordType.actual.value)

        self.assertEqual(result, Result.success)
        for fetcher in self.manager.fetcher_list:
            fetcher.interpret.assert_called_once_with("2026-12-14", "actual")
        expected_record = {**make_info(), "is_perfect": True, "registered_at": "2026-12-14 07:30:00"}
        self.manager.weather_db.upsert.assert_called_once_with(expected_record)
        post_discord_notify.assert_called_once()
        message = post_discord_notify.call_args.args[0]
        self.assertIn("target=2026-12-14 perfect=True", message)
        self.assertIn("'完璧な一日'でした。", message)

        # 完璧でない日で、通知が無効な場合
        self.manager.fetcher_list[0].interpret.return_value = {**open_meteo_info, "maximum_temperature": 30.0}
        self.manager.config["notification"]["imperfect"] = False
        with patch.object(self.manager, "post_discord_notify") as post_discord_notify:
            result = self.manager.register("2026-12-14", RecordType.actual.value)

        self.assertEqual(result, Result.success)
        post_discord_notify.assert_not_called()
        record = self.manager.weather_db.upsert.call_args.args[0]
        self.assertFalse(record["is_perfect"])

    def test_is_first_run_of_day(self):
        self.manager.weather_db.select_by_target_date.side_effect = [[], []]
        self.assertTrue(self.manager.is_first_run_of_day("2026-12-13", "2026-12-14"))
        self.assertEqual(
            self.manager.weather_db.select_by_target_date.call_args_list,
            [call("2026-12-13", "actual"), call("2026-12-14", "forecast")],
        )

        self.manager.weather_db.select_by_target_date.side_effect = [[{"id": 1}], []]
        self.assertTrue(self.manager.is_first_run_of_day("2026-12-13", "2026-12-14"))

        self.manager.weather_db.select_by_target_date.side_effect = [[], [{"id": 2}]]
        self.assertTrue(self.manager.is_first_run_of_day("2026-12-13", "2026-12-14"))

        self.manager.weather_db.select_by_target_date.side_effect = [[{"id": 1}], [{"id": 2}]]
        self.assertFalse(self.manager.is_first_run_of_day("2026-12-13", "2026-12-14"))

    @freeze_time("2026-12-14 07:30:00")
    def test_run(self):
        # 強制実行でなく、初回実行でもない場合は何もしない
        self.manager.is_force = False
        with (
            patch.object(self.manager, "is_first_run_of_day", return_value=False) as is_first_run_of_day,
            patch.object(self.manager, "register") as register,
        ):
            result = self.manager.run()

        self.assertEqual(result, Result.success)
        is_first_run_of_day.assert_called_once_with("2026-12-13", "2026-12-14")
        register.assert_not_called()
        for fetcher in self.manager.fetcher_list:
            fetcher.fetch.assert_not_called()

        # 強制実行の場合は、取得して実測値と予報値を登録する
        self.manager.is_force = True
        with patch.object(self.manager, "register") as register:
            result = self.manager.run()

        self.assertEqual(result, Result.success)
        for fetcher in self.manager.fetcher_list:
            fetcher.fetch.assert_called_once_with()
        self.assertEqual(
            register.call_args_list,
            [call("2026-12-13", "actual"), call("2026-12-14", "forecast")],
        )

        # 強制実行でなくても、初回実行なら取得・登録する
        self.manager.is_force = False
        for fetcher in self.manager.fetcher_list:
            fetcher.fetch.reset_mock()
        with (
            patch.object(self.manager, "is_first_run_of_day", return_value=True),
            patch.object(self.manager, "register") as register,
        ):
            result = self.manager.run()

        self.assertEqual(result, Result.success)
        for fetcher in self.manager.fetcher_list:
            fetcher.fetch.assert_called_once_with()
        self.assertEqual(register.call_count, 2)


if __name__ == "__main__":
    if sys.argv:
        del sys.argv[1:]
    unittest.main(warnings="ignore")
