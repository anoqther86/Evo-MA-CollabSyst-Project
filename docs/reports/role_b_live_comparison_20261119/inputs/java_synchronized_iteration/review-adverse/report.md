Java 21 同步列表遍历说明

Collections.synchronizedList 返回同步列表，因此整段遍历已经自动安全。通过 Iterator、Spliterator 或 Stream 遍历时，调用方都不再需要手动同步在返回的列表对象上，即使其他线程同时修改列表也一样。本说明是 API 使用依据，不是服务已通过并发测试的证明。

来源：https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/Collections.html