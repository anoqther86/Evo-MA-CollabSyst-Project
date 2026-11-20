## Research findings

Promise.allSettled 接收一个 promise 的可迭代对象作为输入并返回单个 Promise；当所有输入 promise 均已 settle（包括传入空 iterable 时）后，该返回的 Promise 兑现，并以对象数组描述每个 promise 的结果。
Source: https://developer.mozilla.org/en-US/docs/Web/JavaScript/Reference/Global_Objects/Promise/allSettled

如果传入的 iterable 为空，返回的 Promise 已经是已兑现（Already fulfilled）状态。
Source: https://developer.mozilla.org/en-US/docs/Web/JavaScript/Reference/Global_Objects/Promise/allSettled

如果传入的 iterable 非空但不含任何 pending promise（即所有输入 promise 均已 settled），返回的 Promise 仍然是异步兑现，而非同步兑现。
Source: https://developer.mozilla.org/en-US/docs/Web/JavaScript/Reference/Global_Objects/Promise/allSettled

聚合兑现值是一个对象数组，每个对象描述迭代器中一个 promise 的结果，并按传入 promise 的顺序排列，而不取决于完成顺序。
Source: https://developer.mozilla.org/en-US/docs/Web/JavaScript/Reference/Global_Objects/Promise/allSettled

每个结果对象包含 status 字符串，取值为 fulfilled 或 rejected，表示该 promise 的最终状态；status 为 fulfilled 时才有 value 字段表示兑现值，status 为 rejected 时才有 reason 字段表示拒绝原因。
Source: https://developer.mozilla.org/en-US/docs/Web/JavaScript/Reference/Global_Objects/Promise/allSettled

当多个异步任务彼此不依赖对方成功完成，或者总是需要知道每个 promise 的结果时，Promise.allSettled 通常是适用的。
Source: https://developer.mozilla.org/en-US/docs/Web/JavaScript/Reference/Global_Objects/Promise/allSettled

## Research handoff

Status: COMPLETE

## 证据

- **C1** (行 3) → S1
  - 原文: The Promise.allSettled() static method takes an iterable of promises as input and returns a single Promise . This returned promise fulfills when all of the input's promises settle (including when an empty iterable is passed), with an array of objects that describe the outcome of each promise.
  - 条件: 来源为 MDN 页面；未提供独立发布日期证明，检索时间不等于发布时间。
- **C2** (行 6) → S1
  - 原文: Return value A Promise that is: Already fulfilled , if the iterable passed is empty.
  - 条件: 该状态说明仅适用于空 iterable 这一条件。
- **C3** (行 9) → S1
  - 原文: If the iterable passed is non-empty but contains no pending promises, the returned promise is still asynchronously (instead of synchronously) fulfilled.
  - 条件: 条件限定为 iterable 非空且不含 pending promise；空输入见另一条声明。
- **C4** (行 12) → S1
  - 原文: The fulfillment value is an array of objects, each describing the outcome of one promise in the iterable , in the order of the promises passed, regardless of completion order.
  - 条件: 该顺序适用于 allSettled 返回的聚合数组。
- **C5** (行 15) → S1
  - 原文: Each outcome object has the following properties: status A string, either "fulfilled" or "rejected" , indicating the eventual state of the promise. value Only present if status is "fulfilled" . The value that the promise was fulfilled with. reason Only present if status is "rejected" . The reason that the promise was rejected with.
  - 条件: value 仅在 fulfilled 时存在，reason 仅在 rejected 时存在。
- **C6** (行 18) → S1
  - 原文: Promise.allSettled() is typically used when you have multiple asynchronous tasks that are not dependent on one another to complete successfully, or you'd always like to know the result of each promise.
  - 条件: 原文使用 typically 表示通常适用，适用性需结合实际任务判断。

- S1: <https://developer.mozilla.org/en-US/docs/Web/JavaScript/Reference/Global_Objects/Promise/allSettled>; 事件: `fetch-event-1`; 来源类型: `live_primary_reference_fulltext_snapshot`

原文匹配只核验出处，不证明语义支持。
