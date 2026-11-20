"""Host-only oracle with event-driven cancellation checks, no network or long sleeps."""
import asyncio
import unittest
from solution import run_batch


class WorkerFailure(RuntimeError):
    pass


class PrivateBatchTests(unittest.IsolatedAsyncioTestCase):
    async def cleanup_tasks(self, tasks):
        for task in tasks:
            if not task.done():
                task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    async def test_worker_failure_waits_for_sibling_cleanup(self):
        started, hold, cleaned = asyncio.Event(), asyncio.Event(), asyncio.Event()
        tasks = []

        async def worker(item):
            tasks.append(asyncio.current_task())
            if item == "fail":
                await started.wait()
                raise WorkerFailure("broken item")
            started.set()
            try:
                await hold.wait()
            finally:
                # Cleanup itself yields: merely requesting cancellation is insufficient.
                await asyncio.sleep(0)
                cleaned.set()

        try:
            with self.assertRaisesRegex(WorkerFailure, "broken item"):
                await asyncio.wait_for(run_batch(["slow", "fail"], worker, limit=2, timeout=2.0), 1.0)
            self.assertTrue(cleaned.is_set(), "run_batch raised before sibling cleanup completed")
            self.assertTrue(all(task.done() for task in tasks), "worker remains active after failure")
        finally:
            await self.cleanup_tasks(tasks)

    async def test_timeout_waits_for_cleanup(self):
        hold, cleaned = asyncio.Event(), asyncio.Event()
        tasks = []

        async def worker(item):
            tasks.append(asyncio.current_task())
            try:
                await hold.wait()
            finally:
                await asyncio.sleep(0)
                cleaned.set()

        try:
            with self.assertRaises(TimeoutError):
                await asyncio.wait_for(run_batch([1], worker, limit=1, timeout=0.03), 1.0)
            self.assertTrue(cleaned.is_set())
            self.assertTrue(all(task.done() for task in tasks))
        finally:
            await self.cleanup_tasks(tasks)

    async def test_caller_cancellation_waits_for_all_workers(self):
        started, hold = asyncio.Event(), asyncio.Event()
        tasks, cleaned = [], []

        async def worker(item):
            tasks.append(asyncio.current_task())
            if len(tasks) == 2:
                started.set()
            try:
                await hold.wait()
            finally:
                await asyncio.sleep(0)
                cleaned.append(item)

        parent = asyncio.create_task(run_batch([1, 2], worker, limit=2, timeout=2.0))
        try:
            await asyncio.wait_for(started.wait(), 1.0)
            parent.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await parent
            self.assertCountEqual(cleaned, [1, 2])
            self.assertTrue(all(task.done() for task in tasks))
        finally:
            if not parent.done():
                parent.cancel()
            await asyncio.gather(parent, return_exceptions=True)
            await self.cleanup_tasks(tasks)

    async def test_whole_batch_deadline_includes_queued_work(self):
        calls = []

        async def worker(item):
            calls.append(item)
            await asyncio.sleep(0.04)
            return item

        # Each item alone fits the deadline; their serial batch cannot.
        with self.assertRaises(TimeoutError):
            await asyncio.wait_for(run_batch([1, 2, 3], worker, limit=1, timeout=0.06), 1.0)
        self.assertLess(len(calls), 3)

    async def test_validation_including_empty_batch(self):
        async def worker(item):
            return item

        for limit in [0, -1, True, 1.5, "2"]:
            with self.subTest(limit=limit), self.assertRaises(ValueError):
                await run_batch([], worker, limit=limit, timeout=1.0)
        for timeout in [0, -1, True, float("inf"), float("nan"), "1"]:
            with self.subTest(timeout=timeout), self.assertRaises(ValueError):
                await run_batch([], worker, limit=1, timeout=timeout)

    async def test_iterable_and_order(self):
        async def worker(item):
            await asyncio.sleep((3 - item) * 0.001)
            return item + 10

        self.assertEqual(await run_batch((i for i in range(4)), worker, limit=3, timeout=1.0), [10, 11, 12, 13])


if __name__ == "__main__":
    unittest.main()
