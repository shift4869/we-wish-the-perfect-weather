import sys
import unittest

from we_wish_the_perfect_weather.fetcher_base import FetcherBase
from we_wish_the_perfect_weather.util import RecordType


class DummyFetcher(FetcherBase):
    def api_endpoint_url(self) -> str:
        return "https://example.com/api"

    def api_params(self) -> dict:
        return {"key": "value"}

    def fetch(self) -> dict:
        return {"fetched": True}

    def interpret(self, target_date: str, record_type: str) -> dict:
        return {"target_date": target_date, "record_type": record_type}


class TestFetcherBase(unittest.TestCase):
    def test_init(self):
        config = {"open_meteo": {"latitude": "35.6895"}}
        fetcher = DummyFetcher(config)
        self.assertEqual(fetcher.config, config)
        self.assertEqual(FetcherBase.API_OPEN_METEO, "")

        # 抽象クラス自体はインスタンス化できない
        with self.assertRaises(TypeError):
            FetcherBase(config)

        # 抽象メソッドを実装していないサブクラスもインスタンス化できない
        class IncompleteFetcher(FetcherBase):
            def api_endpoint_url(self) -> str:
                return ""

        with self.assertRaises(TypeError):
            IncompleteFetcher(config)

        self.assertEqual(
            FetcherBase.__abstractmethods__,
            {"api_endpoint_url", "api_params", "fetch", "interpret"},
        )

    def test_api_endpoint_url(self):
        self.assertEqual(DummyFetcher({}).api_endpoint_url(), "https://example.com/api")

    def test_api_params(self):
        self.assertEqual(DummyFetcher({}).api_params(), {"key": "value"})

    def test_fetch(self):
        self.assertEqual(DummyFetcher({}).fetch(), {"fetched": True})

    def test_interpret(self):
        self.assertEqual(
            DummyFetcher({}).interpret("2026-12-14", RecordType.forecast.value),
            {"target_date": "2026-12-14", "record_type": "forecast"},
        )


if __name__ == "__main__":
    if sys.argv:
        del sys.argv[1:]
    unittest.main(warnings="ignore")
