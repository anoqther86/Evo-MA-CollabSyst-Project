"""Public regressions derived from reviewer feedback and the batch contract."""
import asyncio
import gc
import unittest

from solution import run_batch


class BatchRegressionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.loop = asyncio.get_running_loop()
        self.previous_handler = self.loop.get_exception_handler()
        self.loop_errors = []
        self.loop.set_exception_handler(lambda loop, context: self.loop_errors.append(context))

    async def asyncTearDown(self):
        try:
            # Reclaim terminal futures after each test's local references expire.
            await asyncio.sleep(0)
            gc.collect()
            await asyncio.sleep(0)
            self.assertEqual(
                [context.get("message") for context in self.loop_errors], [],
                "No task or aggregate exception should be left unobserved",
            )
        finally:
            self.loop.set_exception_handler(self.previous_handler)

    async def wait_event(self, event):
        # This is a test deadlock guard, not the application's batch deadline.
        await asyncio.wait_for(event.wait(), timeout=5)

    async def settle(self, batch, workers, release):
        # Ensure a failing assertion does not leak the regression's own workers.
        release.set()
        for task in [batch, *workers]:
            if not task.done() and task.cancelling() == 0:
                task.cancel()
        await asyncio.gather(batch, *workers, return_exceptions=True)

    async def test_input_order_and_concurrency_bound(self):
        entered = [asyncio.Event() for _ in range(4)]
        release = [asyncio.Event() for _ in range(4)]
        active = set()
        peak = 0
        completed = []

        async def worker(item):
            nonlocal peak
            active.add(item)
            peak = max(peak, len(active))
            entered[item].set()
            try:
                await release[item].wait()
                completed.append(item)
                return f"result-{item}"
            finally:
                active.remove(item)

        batch = asyncio.create_task(run_batch(range(4), worker, limit=2, timeout=30))
        try:
            await self.wait_event(entered[0])
            await self.wait_event(entered[1])
            release[1].set()
            await self.wait_event(entered[2])
            release[2].set()
            await self.wait_event(entered[3])
            release[3].set()
            await asyncio.sleep(0)
            release[0].set()
            self.assertEqual(await batch, [f"result-{item}" for item in range(4)])
            self.assertEqual(completed, [1, 2, 3, 0])
            self.assertEqual(peak, 2)
            self.assertFalse(active)
        finally:
            for gate in release:
                gate.set()
            await asyncio.gather(batch, return_exceptions=True)

    async def test_worker_failure_preserves_exception_and_awaits_sibling_cleanup(self):
        peer_started = asyncio.Event()
        cleaning = asyncio.Event()
        release = asyncio.Event()
        workers = set()
        active = set()
        cleaned = []
        failure = ValueError("public regression worker failure")

        async def worker(item):
            workers.add(asyncio.current_task())
            active.add(item)
            try:
                if item == 0:
                    await peer_started.wait()
                    raise failure
                peer_started.set()
                await asyncio.Future()
            finally:
                if item == 1:
                    cleaning.set()
                    await release.wait()
                    cleaned.append(item)
                active.remove(item)

        batch = asyncio.create_task(run_batch([0, 1], worker, limit=2, timeout=30))
        try:
            await self.wait_event(cleaning)
            self.assertFalse(batch.done(), "The batch must await sibling cleanup")
            release.set()
            with self.assertRaises(ValueError) as raised:
                await batch
            self.assertIs(raised.exception, failure)
            self.assertEqual(cleaned, [1])
            self.assertFalse(active)
        finally:
            await self.settle(batch, workers, release)

    async def test_whole_batch_timeout_cancels_queued_and_active_work(self):
        entered = asyncio.Event()
        cleaning = asyncio.Event()
        release = asyncio.Event()
        workers = set()
        active = set()
        seen = []
        cleaned = []

        async def worker(item):
            workers.add(asyncio.current_task())
            active.add(item)
            seen.append(item)
            entered.set()
            try:
                await asyncio.Future()
            finally:
                cleaning.set()
                await release.wait()
                cleaned.append(item)
                active.remove(item)

        batch = asyncio.create_task(run_batch([0, 1], worker, limit=1, timeout=0.05))
        try:
            await self.wait_event(entered)
            await self.wait_event(cleaning)
            self.assertFalse(batch.done(), "Timeout must wait for worker cleanup")
            release.set()
            with self.assertRaises(TimeoutError):
                await batch
            self.assertEqual(seen, [0])
            self.assertEqual(cleaned, [0])
            self.assertFalse(active)
        finally:
            await self.settle(batch, workers, release)

    async def cancellation_scenario(self, repeated):
        entered = asyncio.Event()
        cleaning = asyncio.Event()
        release = asyncio.Event()
        workers = set()
        active = set()
        cleaned = []

        async def worker(item):
            workers.add(asyncio.current_task())
            active.add(item)
            entered.set()
            try:
                await asyncio.Future()
            finally:
                cleaning.set()
                await release.wait()
                cleaned.append(item)
                active.remove(item)

        batch = asyncio.create_task(run_batch([0, 1], worker, limit=1, timeout=30))
        try:
            await self.wait_event(entered)
            batch.cancel()
            await self.wait_event(cleaning)
            if repeated:
                batch.cancel()
                await asyncio.sleep(0)
                batch.cancel()
                await asyncio.sleep(0)
            self.assertFalse(batch.done(), "Cancellation must wait for worker cleanup")
            release.set()
            with self.assertRaises(asyncio.CancelledError):
                await batch
            self.assertEqual(cleaned, [0])
            self.assertFalse(active)
        finally:
            await self.settle(batch, workers, release)

    async def test_caller_cancellation_retrieves_the_aggregate_exception(self):
        await self.cancellation_scenario(repeated=False)
        # asyncTearDown also checks the event-loop exception handler after GC.

    async def test_repeated_caller_cancellation_preserves_worker_cleanup(self):
        await self.cancellation_scenario(repeated=True)

    async def test_empty_batch_still_validates_arguments(self):
        async def unused_worker(item):
            self.fail("An empty batch must not start a worker")

        self.assertEqual(await run_batch([], unused_worker, limit=1, timeout=1), [])
        for limit in [True, False, 0, -1, 1.0]:
            with self.subTest(limit=limit), self.assertRaises(ValueError):
                await run_batch([], unused_worker, limit=limit, timeout=1)
        for timeout in [True, False, 0, -1, "1", float("inf"), float("nan")]:
            with self.subTest(timeout=timeout), self.assertRaises(ValueError):
                await run_batch([], unused_worker, limit=1, timeout=timeout)


if __name__ == "__main__":
    unittest.main()
