import sys
import unittest

import httpx
from freezegun import freeze_time
from httpx_retries import RetryTransport
from mock import patch

from we_wish_the_perfect_weather import pollen_count_fetcher
from we_wish_the_perfect_weather.pollen_count_fetcher import PollenCountFetcher
from we_wish_the_perfect_weather.util import RecordType

CONFIG = {"pollen_count": {"citycode": "13101"}}
INVALID = PollenCountFetcher.INVALID_VALUE


def make_fetcher():
    return PollenCountFetcher(CONFIG)


def make_csv(values):
    return "\n".join(f"2026-12-13 {i % 24:02d}:00,{value}" for i, value in enumerate(values))


class TestPollenCountFetcher(unittest.TestCase):
    def setUp(self):
        self.fetcher = make_fetcher()

    def test_init_stores_config_and_citycode(self):
        self.assertEqual(self.fetcher.config, CONFIG)
        self.assertEqual(self.fetcher.citycode, "13101")

    def test_init_raises_for_missing_config(self):
        with self.assertRaises(KeyError):
            PollenCountFetcher({})
        with self.assertRaises(KeyError):
            PollenCountFetcher({"pollen_count": {}})

    def test_api_endpoint_url(self):
        self.assertEqual(self.fetcher.api_endpoint_url(), "https://wxtech.weathernews.com/opendata/v1/pollen")

    @freeze_time("2026-12-14 07:30:00")
    def test_api_params(self):
        self.assertEqual(
            self.fetcher.api_params(),
            {"citycode": "13101", "start": "20261213", "end": "20261214"},
        )

    @freeze_time("2026-12-14 07:30:00")
    def test_fetch_success(self):
        csv = make_csv([1, 2, 3])
        requests = []
        transports = []

        def handler(request):
            requests.append(request)
            return httpx.Response(200, text=csv)

        real_client = httpx.Client

        def fake_client(transport=None):
            transports.append(transport)
            # 実リクエストを飛ばさないよう、MockTransport に差し替える。
            return real_client(transport=httpx.MockTransport(handler))

        with patch.object(pollen_count_fetcher.httpx, "Client", fake_client):
            result = self.fetcher.fetch()

        self.assertEqual(result, csv)
        self.assertEqual(self.fetcher.fetched_csv, csv)
        self.assertEqual(self.fetcher.fetched_data, csv)
        self.assertEqual(len(requests), 1)
        self.assertEqual(str(requests[0].url.host), "wxtech.weathernews.com")
        self.assertEqual(requests[0].url.path, "/opendata/v1/pollen")
        self.assertEqual(dict(requests[0].url.params), {"citycode": "13101", "start": "20261213", "end": "20261214"})
        self.assertIsInstance(transports[0], RetryTransport)

    def test_fetch_http_error_returns_empty(self):
        real_client = httpx.Client

        def handler(request):
            return httpx.Response(500, text="error")

        def fake_client(transport=None):
            return real_client(transport=httpx.MockTransport(handler))

        with patch.object(pollen_count_fetcher.httpx, "Client", fake_client):
            result = self.fetcher.fetch()

        self.assertEqual(result, "")
        self.assertEqual(self.fetcher.fetched_csv, "")
        self.assertEqual(self.fetcher.fetched_data, "")

    def test_fetch_connection_error_returns_empty(self):
        real_client = httpx.Client

        def handler(request):
            raise httpx.ConnectError("connection failed", request=request)

        def fake_client(transport=None):
            return real_client(transport=httpx.MockTransport(handler))

        with patch.object(pollen_count_fetcher.httpx, "Client", fake_client):
            result = self.fetcher.fetch()

        self.assertEqual(result, "")
        self.assertEqual(self.fetcher.fetched_csv, "")

    @freeze_time("2026-12-14 07:30:00")
    def test_get_slice(self):
        self.assertEqual(self.fetcher.get_slice("2026-12-13"), (0, 24))
        self.assertEqual(self.fetcher.get_slice("2026-12-14"), (24, 48))
        self.assertEqual(self.fetcher.get_slice("2026-12-12"), (-1, -1))
        self.assertEqual(self.fetcher.get_slice("2026-12-15"), (-1, -1))

    def test_get_forecast_max_pollen_count_no_valid_values(self):
        self.assertEqual(self.fetcher.get_forecast_max_pollen_count([]), INVALID)
        self.assertEqual(self.fetcher.get_forecast_max_pollen_count([INVALID, INVALID]), INVALID)

    def test_get_forecast_max_pollen_count_single_valid_value(self):
        self.assertEqual(self.fetcher.get_forecast_max_pollen_count([5, INVALID, INVALID]), 5)

    def test_get_forecast_max_pollen_count_all_valid_values(self):
        self.assertEqual(self.fetcher.get_forecast_max_pollen_count([1, 9, 3]), 9)

    def test_get_forecast_max_pollen_count_increasing(self):
        # 増加量の平均は10、無効値が2つあるので 20 + 10 * 2 = 40 と予測する。
        self.assertEqual(self.fetcher.get_forecast_max_pollen_count([0, 10, 20, INVALID, INVALID]), 40)

    def test_get_forecast_max_pollen_count_decreasing(self):
        # 予測値は実測最大値を下回るので、実測最大値を返す。
        self.assertEqual(self.fetcher.get_forecast_max_pollen_count([20, 10, 0, INVALID]), 20)

    def test_get_forecast_max_pollen_count_invalid_value_in_middle(self):
        # 有効値は [0, 10]、無効値は2つ。10 + 10 * 2 = 30 と予測する。
        self.assertEqual(self.fetcher.get_forecast_max_pollen_count([0, INVALID, 10, INVALID]), 30)

    @freeze_time("2026-12-14 07:30:00")
    def test_interpret_fetch_failed(self):
        self.fetcher.fetched_csv = ""
        self.assertEqual(
            self.fetcher.interpret("2026-12-14", RecordType.forecast.value),
            {"target_date": "2026-12-14", "record_type": "forecast", "maximum_pollen_count": INVALID},
        )

    @freeze_time("2026-12-14 07:30:00")
    def test_interpret_target_date_out_of_range(self):
        self.fetcher.fetched_csv = make_csv([1] * 48)
        result = self.fetcher.interpret("2026-12-10", RecordType.actual.value)
        self.assertEqual(result["maximum_pollen_count"], INVALID)

    @freeze_time("2026-12-14 07:30:00")
    def test_interpret_yesterday_actual(self):
        yesterday = [1] * 23 + [7]
        today = [99] * 24
        self.fetcher.fetched_csv = make_csv(yesterday + today)
        self.assertEqual(
            self.fetcher.interpret("2026-12-13", RecordType.actual.value),
            {"target_date": "2026-12-13", "record_type": "actual", "maximum_pollen_count": 7},
        )

    @freeze_time("2026-12-14 07:30:00")
    def test_interpret_today_forecast(self):
        yesterday = [1] * 24
        # 今日は 0, 2, 4, ..., 44 の後に無効値が1つ。増加量の平均2で 44 + 2 = 46 と予測する。
        today = list(range(0, 46, 2)) + [INVALID]
        self.fetcher.fetched_csv = make_csv(yesterday + today)
        self.assertEqual(
            self.fetcher.interpret("2026-12-14", RecordType.forecast.value),
            {"target_date": "2026-12-14", "record_type": "forecast", "maximum_pollen_count": 46},
        )

    @freeze_time("2026-12-14 07:30:00")
    def test_interpret_today_all_valid(self):
        yesterday = [1] * 24
        today = [3] * 23 + [12]
        self.fetcher.fetched_csv = make_csv(yesterday + today)
        result = self.fetcher.interpret("2026-12-14", RecordType.forecast.value)
        self.assertEqual(result["maximum_pollen_count"], 12)

    @freeze_time("2026-12-14 07:30:00")
    def test_interpret_skips_non_numeric_lines(self):
        yesterday = [2] * 24
        today = [4] * 24
        self.fetcher.fetched_csv = "datetime,pollen\n" + make_csv(yesterday + today) + "\n"
        result = self.fetcher.interpret("2026-12-14", RecordType.forecast.value)
        self.assertEqual(result["maximum_pollen_count"], 4)

    @freeze_time("2026-12-14 07:30:00")
    def test_interpret_no_valid_records(self):
        self.fetcher.fetched_csv = "datetime,pollen\nfoo,bar"
        result = self.fetcher.interpret("2026-12-14", RecordType.forecast.value)
        self.assertEqual(result["maximum_pollen_count"], INVALID)


if __name__ == "__main__":
    if sys.argv:
        del sys.argv[1:]
    unittest.main(warnings="ignore")
