import sys
import unittest
from datetime import datetime

import numpy as np
from freezegun import freeze_time
from mock import MagicMock, patch

from we_wish_the_perfect_weather import open_meteo_fetcher
from we_wish_the_perfect_weather.open_meteo_fetcher import OpenMeteoFetcher
from we_wish_the_perfect_weather.util import RecordType

CONFIG = {"open_meteo": {"latitude": "35.6895", "longitude": "139.6917"}}


def make_fetcher():
    # キャッシュファイルを作らないよう、セッションとクライアントをモック化する。
    with (
        patch.object(open_meteo_fetcher.requests_cache, "CachedSession") as cached_session,
        patch.object(open_meteo_fetcher, "retry") as retry,
        patch.object(open_meteo_fetcher.openmeteo_requests, "Client") as client,
    ):
        fetcher = OpenMeteoFetcher(CONFIG)
        fetcher._mock_cached_session = cached_session
        fetcher._mock_retry = retry
        fetcher._mock_client = client
    return fetcher


class TestOpenMeteoFetcher(unittest.TestCase):
    def setUp(self):
        self.fetcher = make_fetcher()

    def test_init(self):
        self.assertEqual(self.fetcher.config, CONFIG)
        self.assertEqual(self.fetcher.latitude, "35.6895")
        self.assertEqual(self.fetcher.longitude, "139.6917")

        self.fetcher._mock_cached_session.assert_called_once_with(".cache", expire_after=3600)
        self.fetcher._mock_retry.assert_called_once_with(
            self.fetcher._mock_cached_session.return_value, retries=5, backoff_factor=0.2
        )
        self.fetcher._mock_client.assert_called_once_with(session=self.fetcher._mock_retry.return_value)
        self.assertEqual(self.fetcher.open_meteo, self.fetcher._mock_client.return_value)

        with self.assertRaises(KeyError):
            OpenMeteoFetcher({})
        with self.assertRaises(KeyError):
            OpenMeteoFetcher({"open_meteo": {}})

    def test_api_endpoint_url(self):
        self.assertEqual(self.fetcher.api_endpoint_url(), "https://api.open-meteo.com/v1/forecast")

    def test_api_params(self):
        self.assertEqual(
            self.fetcher.api_params(),
            {
                "latitude": 35.6895,
                "longitude": 139.6917,
                "hourly": [
                    "temperature_2m",
                    "relative_humidity_2m",
                    "precipitation",
                    "precipitation_probability",
                    "wind_speed_10m",
                ],
                "timezone": "Asia/Tokyo",
                "past_days": 1,
                "forecast_days": 2,
            },
        )

    def test_fetch(self):
        start = int(datetime(2026, 12, 13, 0, 0, 0).timestamp())
        hourly = MagicMock()
        values = [
            np.array([20.0, 21.0]),
            np.array([50.0, 55.0]),
            np.array([0.0, 0.5]),
            np.array([10.0, 20.0]),
            np.array([3.6, 7.2]),
        ]
        hourly.Variables.side_effect = lambda index: MagicMock(ValuesAsNumpy=lambda: values[index])
        hourly.Time.return_value = start
        hourly.TimeEnd.return_value = start + 7200
        hourly.Interval.return_value = 3600
        response = MagicMock()
        response.Hourly.return_value = hourly
        self.fetcher.open_meteo = MagicMock()
        self.fetcher.open_meteo.weather_api.return_value = [response]

        result = self.fetcher.fetch()

        self.fetcher.open_meteo.weather_api.assert_called_once_with(
            "https://api.open-meteo.com/v1/forecast", params=self.fetcher.api_params()
        )
        expected_date_list = [
            datetime.fromtimestamp(start).strftime("%Y-%m-%d %H:%M:%S"),
            datetime.fromtimestamp(start + 3600).strftime("%Y-%m-%d %H:%M:%S"),
        ]
        self.assertEqual(
            result,
            {
                "date_list": expected_date_list,
                "temperature_2m": [20.0, 21.0],
                "relative_humidity_2m": [50.0, 55.0],
                "precipitation": [0.0, 0.5],
                "precipitation_probability": [10.0, 20.0],
                "wind_speed_10m": [3.6, 7.2],
            },
        )
        self.assertEqual(self.fetcher.fetched_data, result)

    @freeze_time("2026-12-14 07:30:00")
    def test_get_slice(self):
        self.assertEqual(self.fetcher.get_slice("2026-12-13"), (0, 24))
        self.assertEqual(self.fetcher.get_slice("2026-12-14"), (24, 48))
        self.assertEqual(self.fetcher.get_slice("2026-12-12"), (-1, -1))
        self.assertEqual(self.fetcher.get_slice("2026-12-15"), (-1, -1))

    @freeze_time("2026-12-14 07:30:00")
    def test_interpret(self):
        yesterday_temperature = [10.0] * 23 + [15.0]
        today_temperature = [18.0] * 23 + [28.0]
        self.fetcher.fetched_data = {
            "temperature_2m": yesterday_temperature + today_temperature,
            "relative_humidity_2m": [40.0] * 47 + [70.0],
            "precipitation": [0.0] * 48,
            "precipitation_probability": [5.0] * 47 + [10.0],
            "wind_speed_10m": [3.6] * 47 + [10.8],
        }

        # 昨日の実測値
        result = self.fetcher.interpret("2026-12-13", RecordType.actual.value)
        self.assertEqual(result["target_date"], "2026-12-13")
        self.assertEqual(result["record_type"], "actual")
        self.assertEqual(result["maximum_temperature"], 15.0)
        self.assertEqual(result["minimum_temperature"], 10.0)

        # 今日の予報値。風速は km/h から m/s に変換される
        self.assertEqual(
            self.fetcher.interpret("2026-12-14", RecordType.forecast.value),
            {
                "target_date": "2026-12-14",
                "record_type": "forecast",
                "maximum_temperature": 28.0,
                "minimum_temperature": 18.0,
                "maximum_humidity": 70,
                "minimum_humidity": 40,
                "maximum_precipitation_probability": 10,
                "maximum_precipitation": 0.0,
                "maximum_wind_speed": 3.0,
            },
        )

        # 想定外の日付
        self.assertEqual(self.fetcher.interpret("2026-12-10", RecordType.actual.value), {})


if __name__ == "__main__":
    if sys.argv:
        del sys.argv[1:]
    unittest.main(warnings="ignore")
