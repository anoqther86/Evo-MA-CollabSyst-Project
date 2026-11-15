"""Bounded batch execution with awaited cleanup on every failure path."""
import asyncio
import math


async def run_batch(items, worker, *, limit: int, timeout: float) -> list:
    if type(limit) is not int or limit <= 0:
        raise ValueError("limit must be a positive integer")
    if type(timeout) not in (int, float) or not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("timeout must be finite and positive")
    values = list(items)
    if not values:
        return []
    semaphore = asyncio.Semaphore(limit)

    async def one(item):
        async with semaphore:
            return await worker(item)

    tasks = [asyncio.create_task(one(item)) for item in values]
    try:
        return await asyncio.wait_for(asyncio.gather(*tasks), timeout=timeout)
    except BaseException:
        for task in tasks:
            if not task.done():
                task.cancel()
        cleanup = asyncio.gather(*tasks, return_exceptions=True)
        cancelled_during_cleanup = False
        while not cleanup.done():
            try:
                await asyncio.shield(cleanup)
            except asyncio.CancelledError:
                # Finish draining even if the caller cancels again while we wait.
                cancelled_during_cleanup = True
        if cancelled_during_cleanup:
            raise asyncio.CancelledError
        raise
