import asyncio
import importlib
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch


class ScreenshotTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        package = types.ModuleType("_cqsat_test")
        package.__path__ = [str(Path(__file__).resolve().parents[1] / "cqsat")]
        driver = MagicMock()
        driver.on_bot_connect.side_effect = lambda callback: callback
        with patch("nonebot.get_driver", return_value=driver), \
                patch.dict(sys.modules, {"_cqsat_test": package, "_cqsat_test.log": MagicMock()}):
            self.paths = importlib.import_module("_cqsat_test.path")
            self.utils = importlib.import_module("_cqsat_test.utils")
        self.browser = MagicMock(close=AsyncMock())
        self.page = MagicMock(goto=AsyncMock())
        self.page.locator.return_value.screenshot = AsyncMock()
        self.browser.new_page = AsyncMock(return_value=self.page)
        self.driver = MagicMock()
        self.launch = AsyncMock(return_value=self.browser)
        self.driver.__aenter__.return_value.chromium.launch = self.launch
        self.utils.async_playwright = MagicMock(return_value=self.driver)

    async def test_reconnects_do_not_launch_browsers(self):
        with patch.object(self.paths, "plugin_init", AsyncMock()) as init, \
                patch("playwright.async_api.async_playwright") as start:
            for _ in range(10):
                await self.paths._()
            self.assertEqual(init.await_count, 10)
            start.assert_not_called()
            self.utils.async_playwright.assert_not_called()
            self.assertFalse(hasattr(self.paths, "_browser"))

    async def test_success_releases_driver_and_browser(self):
        await self.utils.shoot_scr("about:blank", proxy="http://localhost:8123")
        self.browser.new_page.assert_awaited_once_with(locale="zh-CN", proxy={"server": "http://localhost:8123"})
        self.page.locator.return_value.screenshot.assert_awaited_once_with(path="out.png")
        self.browser.close.assert_awaited_once()
        self.driver.__aexit__.assert_awaited_once()

    async def test_failure_or_cancellation_releases_resources(self):
        for error in (RuntimeError, asyncio.CancelledError):
            self.page.goto.side_effect = error()
            with self.assertRaises(error):
                await self.utils.shoot_scr("about:blank")
        self.assertEqual(self.browser.close.await_count, 2)
        self.assertEqual(self.driver.__aexit__.await_count, 2)

    async def test_failed_launch_stops_driver(self):
        self.launch.side_effect = RuntimeError()
        with self.assertRaises(RuntimeError):
            await self.utils.shoot_scr("about:blank")
        self.driver.__aexit__.assert_awaited_once()

    async def test_concurrent_screenshots_run_one_at_a_time(self):
        active = peak = 0

        async def launch():
            nonlocal active, peak
            active += 1
            peak = max(active, peak)
            await asyncio.sleep(0)
            return self.browser

        async def close():
            nonlocal active
            active -= 1

        self.launch.side_effect = launch
        self.browser.close.side_effect = close
        await asyncio.gather(*(self.utils.shoot_scr("about:blank") for _ in range(4)))
        self.assertEqual((peak, active), (1, 0))
        self.assertEqual(self.driver.__aexit__.await_count, 4)
