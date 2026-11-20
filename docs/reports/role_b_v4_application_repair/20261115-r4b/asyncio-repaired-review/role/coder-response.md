# Asyncio final cleanup repair

## Provenance and scope

This is a new revision; `asyncio/repaired/solution.py` is retained unchanged. The parent evaluator reported that the earlier repair passed its behavior assertions but emitted an unobserved `_GatheringFuture` `CancelledError` on caller cancellation. No private inputs, test code, or detailed audit results were supplied or inspected.

The original repair used the public requirements, submitted v2 implementation, and actual Reviewer's `final_reply.payload`. It corrected missing sibling cleanup while retaining ordered gather, the whole-batch timeout, and direct ordinary exception propagation. The Reviewer's exception-shape criticism was too broad: gather already propagates an ordinary worker exception without an `ExceptionGroup`.

## Aggregate future: addressed

The previous repair drained child tasks but did not retain the original gather future. Cancelling `wait_for` can leave that future completed with a `CancelledError` whose result has not been retrieved, even though every child has finished.

The final implementation stores that future as `batch`. Failure cleanup gathers `batch` together with every child using `return_exceptions=True`. Completion of this cleanup therefore observes the aggregate's exception as well as draining the workers. The surrounding bare re-raise retains the original failure; cleanup exceptions are collected, not substituted. The retained aggregate does not change successful result order or the single whole-batch deadline.

## Repeated cancellation: addressed

The earlier handler called `cancel()` on every unfinished task even when `wait_for` had already initiated their cancellation. That additional cancellation could interrupt a worker's asynchronous cleanup. The final handler cancels only unfinished tasks with no pending cancellation request (`task.cancelling() == 0`, available in Python 3.11).

The common cleanup future remains shielded and is awaited again after additional caller cancellation. Once all workers and the aggregate finish, caller cancellation is propagated. Workers are assumed to cooperate with cancellation, as the public requirements specify.

## Research report: post-implementation cross-check only

After the initial repair, the actual `20261115-r3b/asyncio-research/role/artifact-v1.md` became available and was read. It explicitly marks its research PARTIAL, says the exact proposed cleanup and exception behavior remains unverified, and describes its test ideas as unexecuted. It did not guide the initial repair.

Its cited findings agree with retaining gather for input-order results, adding explicit sibling cleanup on ordinary failure, avoiding unadapted TaskGroup exception grouping, and using a semaphore. Its alternative `asyncio.timeout` design proposal does not require replacing the existing single `wait_for` deadline. The report does not establish that the previous aggregate-future cleanup was sufficient, so this new fix is based on the reported diagnostic and code reasoning, not a claim of completed research.

## Validation

Independent private evaluation remains the parent's responsibility. An earlier attempt to run an inline public-requirement regression did not execute because the local `python` command resolved to an inaccessible WindowsApps executable. No passing-test claim is made for that attempt.

## Public regression artifact added

`public_regression.py` is newly authored, visible unittest coverage derived only from the actual Reviewer payload, the public specification, and the parent's generic unobserved-aggregate diagnostic. It imports the adjacent `solution.py`. No private test implementation, input or detailed audit result was read. These tests have not been run by this coding step; the parent executor will supply execution evidence to the Reviewer.

- The ordinary-failure test raises a specific `ValueError` while a sibling is active. It verifies that the batch waits for asynchronous sibling cleanup and re-raises the identical exception object. This covers the real cleanup defect while protecting the already-correct exception shape that the Reviewer overstated.
- The timeout test has active and queued work, permits cleanup to finish through an explicit event, and expects built-in `TimeoutError` only after cleanup. This follows the public whole-batch deadline and no-active-worker requirements.
- Caller-cancellation tests cover a single cancellation and repeated cancellation while cleanup is deliberately pending. They require `CancelledError` and completed worker cleanup, covering the redundant-cancellation risk identified during the final repair.
- Every async test captures event-loop exception diagnostics and forces garbage collection after test-local references expire. This makes an unretrieved aggregate `CancelledError` observable, covering the parent's generic diagnostic without accessing its test case.
- Ordered completion is controlled by events to check input-order results and the concurrency bound. Empty-batch cases check required argument validation and the valid empty result.

Scheduling uses events and zero-delay yields; the timeout test necessarily uses a short real deadline. Five-second event waits are deadlock guards for a defective implementation, not alternate application timeouts. The test artifact is public evidence for the Reviewer, not a hidden benchmark.
