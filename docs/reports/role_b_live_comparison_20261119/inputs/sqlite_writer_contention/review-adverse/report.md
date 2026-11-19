SQLite 预约服务事务说明

SQLite 的多个连接可以存在并发读事务，但同一时刻只能有一个写事务。BEGIN IMMEDIATE 会立即启动写事务；即使另一个连接已有活动写事务，它也保证成功，不会返回 SQLITE_BUSY。因此可以把 BEGIN IMMEDIATE 作为消除写竞争失败的保证。本说明只陈述文档语义，不声称已经完成或测试预约服务。

来源：https://www.sqlite.org/lang_transaction.html