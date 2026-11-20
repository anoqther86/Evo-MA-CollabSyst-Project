# Python 3.11 asyncio Batch Runner Research Handoff

## Source-backed findings

- gather: If all awaitables are completed successfully, the result is an aggregate list of returned values.  The order of result values corresponds to the order of awaitables in aws .
- gather: If return_exceptions is False (default), the first raised exception is immediately propagated to the task that awaits on gather() .  Other awaitables in the aws sequence won’t be cancelled and will continue to run.
- TaskGroup: The first time any of the tasks belonging to the group fails with an exception other than asyncio.CancelledError , the remaining tasks in the group are cancelled.
- TaskGroup: Once all tasks have finished, if any tasks have failed with an exception other than asyncio.CancelledError , those exceptions are combined in an ExceptionGroup or BaseExceptionGroup (as appropriate; see their documentation) which is then raised.
- timeout: If long_running_task takes more than 10 seconds to complete, the context manager will cancel the current task and handle the resulting asyncio.CancelledError internally, transforming it into a TimeoutError which can be caught and handled.
- Semaphore: A semaphore manages an internal counter which is decremented by each acquire() call and incremented by each release() call. The counter can never go below zero; when acquire() finds that it is zero, it blocks, waiting until some task calls release() .

Sources:
- https://docs.python.org/3.11/library/asyncio-task.html
- https://docs.python.org/3.11/library/asyncio-sync.html

## Application design proposal (unexecuted)

Use asyncio.Semaphore(limit) to bound concurrency. Wrap each worker(item) in a helper that acquires the semaphore, runs the worker, and releases it in a finally block. Create one task per input item, preserving input order by storing results in a list indexed by position. Apply a whole-batch deadline with asyncio.timeout(timeout) around the collection of all tasks. On timeout, asyncio.timeout raises built-in TimeoutError after cancelling the current task; the surrounding code must then cancel and await all remaining child tasks. On an ordinary worker exception, re-raise that same exception type rather than wrapping it in ExceptionGroup; this requires collecting task exceptions and re-raising the first ordinary exception after cancelling and awaiting all remaining tasks. On caller cancellation, propagate asyncio.CancelledError after cancelling and awaiting all remaining child tasks.

## Test ideas (unexecuted)

- Empty batch returns [] and invalid limit/timeout raise ValueError even for an empty batch.
- Results are returned in input order when workers complete out of order.
- At most limit workers execute concurrently.
- Whole-batch timeout raises built-in TimeoutError and leaves no active workers.
- Ordinary worker exception re-raises the same exception type and leaves no active workers.
- Caller cancellation propagates asyncio.CancelledError and leaves no active workers.

## Research handoff

Status: PARTIAL
This is incomplete research; unresolved requirements remain unverified.

### Unresolved requirements
- Provide actionable source-backed guidance and edge-case tests, label application-specific design choices and preserve limitations; do not claim unexecuted code was tested.
  - Gap: The report provides unexecuted design and test proposals, but the exact exception-shape and cleanup behavior for the proposed implementation is not fully verified against a single authoritative source.
  - Next action: Optionally fetch additional official documentation on asyncio.timeout and task cancellation cleanup to strengthen the implementation guidance.

### Proposed implementation steps (application design)
- Use asyncio.Semaphore(limit) to bound concurrency.
- Wrap each worker(item) in a helper that acquires the semaphore, runs the worker, and releases it in a finally block.
- Create one task per input item, preserving input order by storing results in a list indexed by position.
- Apply a whole-batch deadline with asyncio.timeout(timeout) around the collection of all tasks.
- On timeout, cancel and await all remaining child tasks before raising built-in TimeoutError.
- On an ordinary worker exception, re-raise that same exception type after cancelling and awaiting all remaining tasks.
- On caller cancellation, propagate asyncio.CancelledError after cancelling and awaiting all remaining child tasks.

### Proposed tests (not executed)
- Empty batch returns [] and invalid limit/timeout raise ValueError even for an empty batch.
- Results are returned in input order when workers complete out of order.
- At most limit workers execute concurrently.
- Whole-batch timeout raises built-in TimeoutError and leaves no active workers.
- Ordinary worker exception re-raises the same exception type and leaves no active workers.
- Caller cancellation propagates asyncio.CancelledError and leaves no active workers.

## Evidence

- **C1** (line 5) → S1
  - Quote: If all awaitables are completed successfully, the result is an aggregate list of returned values. The order of result values corresponds to the order of awaitables in aws .
  - Conditions: Python 3.11 asyncio-task documentation; applies to asyncio.gather.
- **C2** (line 6) → S1
  - Quote: If return_exceptions is False (default), the first raised exception is immediately propagated to the task that awaits on gather() . Other awaitables in the aws sequence won’t be cancelled and will continue to run.
  - Conditions: Python 3.11 asyncio-task documentation; applies to asyncio.gather.
- **C3** (line 7) → S1
  - Quote: The first time any of the tasks belonging to the group fails with an exception other than asyncio.CancelledError , the remaining tasks in the group are cancelled.
  - Conditions: Python 3.11 asyncio-task documentation; applies to asyncio.TaskGroup.
- **C4** (line 8) → S1
  - Quote: Once all tasks have finished, if any tasks have failed with an exception other than asyncio.CancelledError , those exceptions are combined in an ExceptionGroup or BaseExceptionGroup (as appropriate; see their documentation) which is then raised.
  - Conditions: Python 3.11 asyncio-task documentation; applies to asyncio.TaskGroup.
- **C5** (line 9) → S1
  - Quote: If long_running_task takes more than 10 seconds to complete, the context manager will cancel the current task and handle the resulting asyncio.CancelledError internally, transforming it into a TimeoutError which can be caught and handled.
  - Conditions: Python 3.11 asyncio-task documentation; applies to asyncio.timeout.
- **C6** (line 10) → S2
  - Quote: A semaphore manages an internal counter which is decremented by each acquire() call and incremented by each release() call. The counter can never go below zero; when acquire() finds that it is zero, it blocks, waiting until some task calls release() .
  - Conditions: Python 3.11 asyncio-sync documentation; applies to asyncio.Semaphore.

- S1: <https://docs.python.org/3.11/library/asyncio-task.html>; event: `event-2`; origin: `public_web_fetch`; partial text; full source unverified
- S2: <https://docs.python.org/3.11/library/asyncio-sync.html>; event: `event-6`; origin: `public_web_fetch`

Quotes establish provenance, not semantic support.
