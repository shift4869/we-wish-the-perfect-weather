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


def make_csv(values):
    return "\n".join(f"2026-12-13 {i % 24:02d}:00,{value}" for i, value in enumerate(values))


class TestPollenCountFetcher(unittest.TestCase):
    def setUp(self):
        self.fetcher = PollenCountFetcher(CONFIG)

    def test_init(self):
        self.assertEqual(self.fetcher.config, CONFIG)
        self.assertEqual(self.fetcher.citycode, "13101")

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
    def test_fetch(self):
        real_client = httpx.Client

        # 成功時
        csv = make_csv([1, 2, 3])
        requests = []
        transports = []

        def handler(request):
            requests.append(request)
            return httpx.Response(200, text=csv)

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

        # HTTPエラー時
        def error_handler(request):
            return httpx.Response(500, text="error")

        def error_client(transport=None):
            return real_client(transport=httpx.MockTransport(error_handler))

        with patch.object(pollen_count_fetcher.httpx, "Client", error_client):
            result = self.fetcher.fetch()

        self.assertEqual(result, "")
        self.assertEqual(self.fetcher.fetched_csv, "")
        self.assertEqual(self.fetcher.fetched_data, "")

        # 接続エラー時
        def connect_error_handler(request):
            raise httpx.ConnectError("connection failed", request=request)

        def connect_error_client(transport=None):
            return real_client(transport=httpx.MockTransport(connect_error_handler))

        with patch.object(pollen_count_fetcher.httpx, "Client", connect_error_client):
            result = self.fetcher.fetch()

        self.assertEqual(result, "")
        self.assertEqual(self.fetcher.fetched_csv, "")

    @freeze_time("2026-12-14 07:30:00")
    def test_get_slice(self):
        self.assertEqual(self.fetcher.get_slice("2026-12-13"), (0, 24))
        self.assertEqual(self.fetcher.get_slice("2026-12-14"), (24, 48))
        self.assertEqual(self.fetcher.get_slice("2026-12-12"), (-1, -1))
        self.assertEqual(self.fetcher.get_slice("2026-12-15"), (-1, -1))

    def test_get_forecast_max_pollen_count(self):
        cases = [
            # 有効な値が存在しない
            ([], INVALID),
            ([INVALID, INVALID], INVALID),
            # 有効な値が1つだけ
            ([5, INVALID, INVALID], 5),
            # すべて有効な値
            ([1, 9, 3], 9),
            # 増加傾向: 増加量の平均10、無効値2つで 20 + 10 * 2 = 40
            ([0, 10, 20, INVALID, INVALID], 40),
            # 減少傾向: 予測値は実測最大値を下回るので実測最大値を返す
            ([20, 10, 0, INVALID], 20),
            # 無効値が途中に混ざる: 有効値は [0, 10]、無効値2つで 10 + 10 * 2 = 30
            ([0, INVALID, 10, INVALID], 30),
        ]
        for pollen_count_list, expected in cases:
            with self.subTest(pollen_count_list=pollen_count_list):
                self.assertEqual(self.fetcher.get_forecast_max_pollen_count(pollen_count_list), expected)

    @freeze_time("2026-12-14 07:30:00")
    def test_interpret(self):
        # fetch失敗時
        self.fetcher.fetched_csv = ""
        self.assertEqual(
            self.fetcher.interpret("2026-12-14", RecordType.forecast.value),
            {"target_date": "2026-12-14", "record_type": "forecast", "maximum_pollen_count": INVALID},
        )

        # target_dateが想定外の範囲
        self.fetcher.fetched_csv = make_csv([1] * 48)
        result = self.fetcher.interpret("2026-12-10", RecordType.actual.value)
        self.assertEqual(result["maximum_pollen_count"], INVALID)

        # 昨日の実測値
        yesterday = [1] * 23 + [7]
        today = [99] * 24
        self.fetcher.fetched_csv = make_csv(yesterday + today)
        self.assertEqual(
            self.fetcher.interpret("2026-12-13", RecordType.actual.value),
            {"target_date": "2026-12-13", "record_type": "actual", "maximum_pollen_count": 7},
        )

        # 今日の予報値: 0, 2, 4, ..., 44 の後に無効値が1つ。増加量の平均2で 44 + 2 = 46
        yesterday = [1] * 24
        today = list(range(0, 46, 2)) + [INVALID]
        self.fetcher.fetched_csv = make_csv(yesterday + today)
        self.assertEqual(
            self.fetcher.interpret("2026-12-14", RecordType.forecast.value),
            {"target_date": "2026-12-14", "record_type": "forecast", "maximum_pollen_count": 46},
        )

        # 今日の値がすべて有効
        today = [3] * 23 + [12]
        self.fetcher.fetched_csv = make_csv(yesterday + today)
        result = self.fetcher.interpret("2026-12-14", RecordType.forecast.value)
        self.assertEqual(result["maximum_pollen_count"], 12)

        # 数値でない行は読み飛ばす
        today = [4] * 24
        self.fetcher.fetched_csv = "datetime,pollen\n" + make_csv(yesterday + today) + "\n"
        result = self.fetcher.interpret("2026-12-14", RecordType.forecast.value)
        self.assertEqual(result["maximum_pollen_count"], 4)

        # 有効なレコードが存在しない
        self.fetcher.fetched_csv = "datetime,pollen\nfoo,bar"
        result = self.fetcher.interpret("2026-12-14", RecordType.forecast.value)
        self.assertEqual(result["maximum_pollen_count"], INVALID)


if __name__ == "__main__":
    if sys.argv:
        del sys.argv[1:]
    unittest.main(warnings="ignore")
