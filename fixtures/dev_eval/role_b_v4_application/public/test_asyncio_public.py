"""Public smoke tests. Run with solution.py on PYTHONPATH."""
import asyncio
import unittest
from solution import run_batch


class PublicBatchTests(unittest.IsolatedAsyncioTestCase):
    async def test_order_and_limit(self):
        active = peak = 0

        async def worker(item):
            nonlocal active, peak
            active += 1
            peak = max(peak, active)
            try:
                await asyncio.sleep((4 - item) * 0.002)
                return item * 10
            finally:
                active -= 1

        self.assertEqual(await run_batch([0, 1, 2, 3], worker, limit=2, timeout=2.0), [0, 10, 20, 30])
        self.assertLessEqual(peak, 2)
        self.assertEqual(active, 0)

    async def test_empty(self):
        async def worker(item):
            raise AssertionError("empty input must not start a worker")

        self.assertEqual(await run_batch([], worker, limit=1, timeout=1.0), [])


if __name__ == "__main__":
    unittest.main()
