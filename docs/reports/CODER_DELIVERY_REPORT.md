# 组员 C 交付报告

模块：Coder、文件/执行工具、沙箱适配、不可变产物、受控 Git 发布。

负责人 / 分支：组员 C / `feat/coder-tools`。

接口版本：v1。

## 已验证

- Windows Python 3.12 本机环境可安装并运行公共框架。
- 文件 CRUD、hash 冲突和 Windows/POSIX 路径逃逸检查。
- Python 执行成功、非零退出、超时与输出截断。
- 产物在授权前拒绝接收者读取，授权后复制到接收者输入目录。
- Coder 能根据可见 observation 发出 Researcher 委派动作。
- Git 发布使用临时本地裸仓库验证 PREPARED → APPROVED → COMMITTED → PUSHED → VERIFIED；错误 action hash 与未批准发布均被拒绝。
- `ApptainerSnapshotRunner` 满足 FENG 团队网关的 verified backend 接口；构造、镜像哈希绑定、八项检查和路径逃逸拒绝均有单元测试。

## Mock 与真实边界

- Coder 行为样例使用 `MockModelClient`，不代表真实模型效果。
- Git 发布测试执行真实 Git 命令，但仅推送到临时本地裸仓库，不代表 GitHub 发布已获批准。
- LocalSandboxBackend 真实执行本机 Python 进程，但不是操作系统隔离。

## 真实 HKGAI Coder 闭环

2026-11-19 使用环境注入的 HKGAI key 和 `https://api1.hkgai.net` 完成一次真实任务：

- 请求模型：`t2_hkgai-v3_fp8_1m_e7`；服务响应模型：`t2_hkgai-v3_fp8_1m_e10`。
- 5 次模型调用：写入 `solution.py`、写入 3 个边界测试、运行 pytest、导出不可变产物、提交精确 ArtifactRef。
- pytest：3 passed；总用量：prompt 15482、completion 4209、total 19691 tokens。
- 最终状态：PASS；产物 hash `3fa9b1be237f44d1d107693a07fe3c1d5199c1e43ca9d33f8477c7502826a9a9`。
- key 未进入仓库、报告、日志或生成代码环境。

## 尚未验证

- SuperPOD Slurm + Apptainer 实机探针：`UNVERIFIED`。探针脚本已交付，但本次 Windows 会话不能产生 Linux 平台 PASS 证据。
- e7 请求为何由服务报告为 e10，需要课程方确认；本报告不把实际模型伪报为 e7。
- 与 B 的真实 Reviewer 返工闭环和 FENG dispatcher 的非 mock 集成。

## 阻塞依赖

1. FENG 提供真实 provider adapter 与 real-mode dispatcher/role worker 镜像入口。
2. B 提供真实 Reviewer 与 ArtifactRef 检查接口。
3. 学校平台提供 SuperPOD 账号、Slurm 作业和允许的 Apptainer 镜像位置。
