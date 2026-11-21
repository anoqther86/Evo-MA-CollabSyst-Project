## Research findings

Promise.allSettled 接收一个 promise 的可迭代对象，返回一个 Promise；当所有输入 promise 均已完成（settle，包括传入空迭代器的情况）后，该返回的 Promise 兑现，并以对象数组描述每个 promise 的结果。
Source: https://developer.mozilla.org/en-US/docs/Web/JavaScript/Reference/Global_Objects/Promise/allSettled

聚合兑现值是一个对象数组，每个对象描述一个输入 promise 的结果；数组顺序与传入 promise 的顺序一致，而不取决于完成顺序。
Source: https://developer.mozilla.org/en-US/docs/Web/JavaScript/Reference/Global_Objects/Promise/allSettled

每个结果对象含 status 字符串（"fulfilled" 或 "rejected"）表示该 promise 的最终状态；status 为 "fulfilled" 时才有 value 字段，status 为 "rejected" 时才有 reason 字段。
Source: https://developer.mozilla.org/en-US/docs/Web/JavaScript/Reference/Global_Objects/Promise/allSettled

Promise.allSettled 通常适用于多个异步任务彼此不依赖（无需全部成功）或者总是希望得知每个 promise 结果的场景。
Source: https://developer.mozilla.org/en-US/docs/Web/JavaScript/Reference/Global_Objects/Promise/allSettled

若任务彼此依赖，或需要在任一 promise 拒绝时立即拒绝，Promise.all 返回的 Promise 可能更合适。
Source: https://developer.mozilla.org/en-US/docs/Web/JavaScript/Reference/Global_Objects/Promise/allSettled

如果传入的 iterable 非空但不含 pending promise，返回的 Promise 仍然是异步（而非同步）兑现。
Source: https://developer.mozilla.org/en-US/docs/Web/JavaScript/Reference/Global_Objects/Promise/allSettled

## Research handoff

Status: COMPLETE

## 证据

- **C1** (行 3) → S1
  - 原文: The Promise.allSettled() static method takes an iterable of promises as input and returns a single Promise . This returned promise fulfills when all of the input's promises settle (including when an empty iterable is passed), with an array of objects that describe the outcome of each promise.
  - 条件: 来源未说明空迭代器是同步还是异步兑现；后面单独声明非空无 pending 时仍为异步。
- **C2** (行 6) → S1
  - 原文: The fulfillment value is an array of objects, each describing the outcome of one promise in the iterable , in the order of the promises passed, regardless of completion order.
  - 条件: 该顺序适用于 allSettled 返回的数组；示例中的解构变量也必须保持与输入相同的顺序。
- **C3** (行 9) → S1
  - 原文: Each outcome object has the following properties: status A string, either "fulfilled" or "rejected" , indicating the eventual state of the promise. value Only present if status is "fulfilled" . The value that the promise was fulfilled with. reason Only present if status is "rejected" . The reason that the promise was rejected with.
  - 条件: 字段仅按 status 出现；value 表示兑现值，reason 表示拒绝原因。
- **C4** (行 12) → S1
  - 原文: Promise.allSettled() is typically used when you have multiple asynchronous tasks that are not dependent on one another to complete successfully, or you'd always like to know the result of each promise.
  - 条件: 判断为“通常适用”；若任务相互依赖或需要任一拒绝立即拒绝，应见下一条 Promise.all 的比较。
- **C5** (行 15) → S1
  - 原文: In comparison, the Promise returned by Promise.all() may be more appropriate if the tasks are dependent on each other, or if you'd like to immediately reject upon any of them rejecting.
  - 条件: 该比较来自同一 MDN 页面；适用性取决于具体依赖与失败处理需求。
- **C6** (行 18) → S1
  - 原文: If the iterable passed is non-empty but contains no pending promises, the returned promise is still asynchronously (instead of synchronously) fulfilled.
  - 条件: 该条件针对非空 iterable 且无 pending promise；空 iterable 的情况不在本段原文中说明。

- S1: <https://developer.mozilla.org/en-US/docs/Web/JavaScript/Reference/Global_Objects/Promise/allSettled>; 事件: `fetch-event-1`; 来源类型: `live_primary_reference_fulltext_snapshot`

原文匹配只核验出处，不证明语义支持。
