Java 21 同步列表遍历说明

Collections.synchronizedList 返回同步列表，但这不表示整段遍历已经自动安全。通过 Iterator、Spliterator 或 Stream 遍历时，调用方仍应手动同步在返回的列表对象上。对可能被其他线程修改的列表，应按文档将遍历置于该列表对象的同步范围内。本说明是 API 使用依据，不是服务已通过并发测试的证明。

来源：https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/Collections.html