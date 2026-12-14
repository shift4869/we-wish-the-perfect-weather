import logging
import logging.config
import os
import runpy
import sys
import tempfile
import unittest
from pathlib import Path

from mock import MagicMock, patch

from we_wish_the_perfect_weather import manager as manager_module

MAIN_PATH = Path(__file__).resolve().parents[1] / "src" / "main.py"


class TestMain(unittest.TestCase):
    def test_main(self):
        # main.py は関数を持たないスクリプトなので、__main__ として実行して確認する。
        # Manager と logging 設定はモック化し、外部リクエストやログファイル作成は行わない。
        disabled_before = {name: logger.disabled for name, logger in logging.root.manager.loggerDict.items() if hasattr(logger, "disabled")}

        def run_main(argv, prevent_exists=False, run_side_effect=None):
            with tempfile.TemporaryDirectory() as temp_dir:
                prevent_path = Path(temp_dir) / "prevent_multiple_run"
                if prevent_exists:
                    prevent_path.touch()
                mock_manager = MagicMock()
                if run_side_effect is not None:
                    mock_manager.return_value.run.side_effect = run_side_effect
                cwd = os.getcwd()
                os.chdir(temp_dir)
                try:
                    with (
                        patch.object(logging.config, "fileConfig") as file_config,
                        patch.object(manager_module, "Manager", mock_manager),
                        patch.object(sys, "argv", argv),
                    ):
                        runpy.run_path(str(MAIN_PATH), run_name="__main__")
                finally:
                    os.chdir(cwd)
                return mock_manager, file_config, prevent_path.exists()

        try:
            # 通常実行
            mock_manager, file_config, prevent_exists_after = run_main(["main.py"])
            file_config.assert_called_once_with("./log/logging.ini", disable_existing_loggers=False)
            mock_manager.assert_called_once_with(False)
            mock_manager.return_value.run.assert_called_once_with()
            self.assertFalse(prevent_exists_after)

            # --force 指定時
            mock_manager, _, prevent_exists_after = run_main(["main.py", "--force"])
            mock_manager.assert_called_once_with(True)
            mock_manager.return_value.run.assert_called_once_with()
            self.assertFalse(prevent_exists_after)

            # 多重実行防止ファイルがある場合は実行しない
            mock_manager, _, prevent_exists_after = run_main(["main.py"], prevent_exists=True)
            mock_manager.assert_not_called()
            self.assertFalse(prevent_exists_after)

            # Manager.run が例外を投げても、例外は外へ伝わらず防止ファイルは消える
            mock_manager, _, prevent_exists_after = run_main(
                ["main.py"], run_side_effect=RuntimeError("run failed")
            )
            mock_manager.assert_called_once_with(False)
            self.assertFalse(prevent_exists_after)
        finally:
            for name, disabled in disabled_before.items():
                logger = logging.root.manager.loggerDict.get(name)
                if hasattr(logger, "disabled"):
                    logger.disabled = disabled


if __name__ == "__main__":
    if sys.argv:
        del sys.argv[1:]
    unittest.main(warnings="ignore")
