## Research findings

Promise.allSettled() 适合收集彼此独立、某项失败时仍希望获得其他项结果的异步任务：MDN 说明它通常用于多个异步任务不依赖彼此成功完成，或总是希望知道每个 promise 的结果。
Source: https://developer.mozilla.org/en-US/docs/Web/JavaScript/Reference/Global_Objects/Promise/allSettled

Promise.allSettled() 返回的 promise 在所有输入 promise 都 settle（fulfilled 或 rejected）后异步 fulfilled，不会因单个 promise 被拒绝而提前拒绝整个聚合操作。
Source: https://developer.mozilla.org/en-US/docs/Web/JavaScript/Reference/Global_Objects/Promise/allSettled

结果数组中的对象按传入 promise 的顺序排列，而不是按完成顺序排列。
Source: https://developer.mozilla.org/en-US/docs/Web/JavaScript/Reference/Global_Objects/Promise/allSettled

每个结果对象包含 status 字段，其值为 "fulfilled" 或 "rejected"，表示该 promise 的最终状态。
Source: https://developer.mozilla.org/en-US/docs/Web/JavaScript/Reference/Global_Objects/Promise/allSettled

value 字段仅在 status 为 "fulfilled" 时存在，表示 promise 完成时的值；reason 字段仅在 status 为 "rejected" 时存在，表示 promise 被拒绝的原因。
Source: https://developer.mozilla.org/en-US/docs/Web/JavaScript/Reference/Global_Objects/Promise/allSettled

当传入的 iterable 为空时，Promise.allSettled() 返回的 promise 是 already fulfilled；当 iterable 非空但其中没有 pending promise 时，返回的 promise 仍 asynchronously fulfilled，而不是 synchronously fulfilled。
Source: https://developer.mozilla.org/en-US/docs/Web/JavaScript/Reference/Global_Objects/Promise/allSettled

## Research handoff

Status: COMPLETE

## 证据

- **C1** (行 3) → S1
  - 原文: Return value A Promise that is: Already fulfilled , if the iterable passed is empty. Asynchronously fulfilled , when all promises in the given iterable have settled (either fulfilled or rejected). The fulfillment value is an array of objects, each describing the outcome of one promise in the iterable , in the order of the promises passed, regardless of completion order.
  - 条件: 来源为 MDN 对 Promise.allSettled 的说明；适用性判断基于该文档描述，未执行程序验证。
- **C2** (行 6) → S1
  - 原文: Return value A Promise that is: Already fulfilled , if the iterable passed is empty. Asynchronously fulfilled , when all promises in the given iterable have settled (either fulfilled or rejected). The fulfillment value is an array of objects, each describing the outcome of one promise in the iterable , in the order of the promises passed, regardless of completion order.
  - 条件: 来源为 MDN 对 Promise.allSettled 返回值的说明；未执行程序验证。
- **C3** (行 9) → S1
  - 原文: The fulfillment value is an array of objects, each describing the outcome of one promise in the iterable , in the order of the promises passed, regardless of completion order. Each outcome object has the following properties: status A string, either "fulfilled" or "rejected" , indicating the eventual state of the promise. value Only present if status is "fulfilled" .
  - 条件: 来源为 MDN 对 Promise.allSettled 返回值的说明；未执行程序验证。
- **C4** (行 12) → S1
  - 原文: The fulfillment value is an array of objects, each describing the outcome of one promise in the iterable , in the order of the promises passed, regardless of completion order. Each outcome object has the following properties: status A string, either "fulfilled" or "rejected" , indicating the eventual state of the promise. value Only present if status is "fulfilled" .
  - 条件: 来源为 MDN 对 Promise.allSettled 结果对象属性的说明；未执行程序验证。
- **C5** (行 15) → S1
  - 原文: The value that the promise was fulfilled with. reason Only present if status is "rejected" . The reason that the promise was rejected with.
  - 条件: 来源为 MDN 对 Promise.allSettled 结果对象属性的说明；未执行程序验证。
- **C6** (行 18) → S1
  - 原文: The reason that the promise was rejected with. If the iterable passed is non-empty but contains no pending promises, the returned promise is still asynchronously (instead of synchronously) fulfilled. Description The Promise.allSettled() method is one of the promise concurrency methods.
  - 条件: 来源为 MDN 对 Promise.allSettled 返回值的说明；未执行程序验证。

- S1: <https://developer.mozilla.org/en-US/docs/Web/JavaScript/Reference/Global_Objects/Promise/allSettled>; 事件: `fetch-event-1`; 来源类型: `live_primary_reference_fulltext_snapshot`

原文匹配只核验出处，不证明语义支持。
