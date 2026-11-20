# Asyncio feedback-driven repair

## Inputs and boundary

This repair uses the public `app-asyncio` requirements, the submitted asyncio v2 solution, and only `final_reply.payload` from the actual `20261115-r3b/asyncio-seeded-review/role/outcome.json`. The permitted `20261115-r3b/asyncio-research/role/artifact-v1.md` was unavailable when checked, so no Researcher report was used or represented as complete. No private fixtures, test implementations, independent audit results, or baseline implementation were read. No tests were run by this coding step; the review's historical smoke-test claims are not validation of this repaired file.

## Reviewer issue 1: cleanup addressed, exception-shape claim rebutted

The genuine defect is that an ordinary worker exception can make `gather` finish while siblings keep running. The submitted function has no explicit path that cancels and drains those siblings.

The repaired implementation retains ordered `gather` collection and adds a failure handler that cancels unfinished tasks and awaits a second gather with `return_exceptions=True`. A bare re-raise after cleanup preserves the original ordinary exception, including its type. An ordered manual await loop is unnecessary and could delay noticing a later-index worker failure behind an earlier long-running task.

The submitted `gather` already propagates an ordinary worker exception directly; it does not wrap it in `ExceptionGroup`. The reviewer conflates this already-correct exception shape with the actual sibling-cleanup failure. There is no reason to replace it with `TaskGroup`, whose exception grouping would require additional translation.

## Reviewer issue 2: explicit cleanup added; timeout claim narrowed

The broad claim that normal `wait_for(gather(...))` necessarily exits without draining on timeout or caller cancellation is not established by the shown implementation. In Python 3.11, cancelling a pending gather cancels its unfinished children, and `wait_for` waits for cancellation completion. This differs from gather's ordinary worker-exception path, which does not automatically cancel siblings.

An explicit common failure handler nevertheless makes the required cleanup visible and covers the genuine worker-failure gap. It retains strong references to all tasks, cancels unfinished tasks, and drains all of them before propagating failure. Cleanup is shielded and retried if the caller cancels while it is in progress; that cancellation is propagated only after the children finish. A timeout still raises built-in `TimeoutError`; caller cancellation still raises `asyncio.CancelledError`.

The single timeout continues to wrap the entire gather, including workers waiting for the semaphore. Input-order results, the concurrency bound, validation before the empty-batch return, and the valid-empty result are retained.

## Validation status

Static reasoning only. The independent evaluator should check an ordinary failing worker alongside active and queued siblings, whole-batch timeout, caller cancellation, delayed cancellation cleanup, repeated caller cancellation during cleanup, order, concurrency, and invalid empty-batch arguments. No executed-test claim is made here.
