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

## Mock 与真实边界

- Coder 行为样例使用 `MockModelClient`，不代表真实模型效果。
- Git 发布测试执行真实 Git 命令，但仅推送到临时本地裸仓库，不代表 GitHub 发布已获批准。
- LocalSandboxBackend 真实执行本机 Python 进程，但不是操作系统隔离。

## 尚未验证

- SuperPOD Slurm + Apptainer 的挂载、禁网、凭据隔离、进程树回收和跨角色哨兵测试：`UNVERIFIED`。
- HKUST/HKGAI 真实 API：等待可信 endpoint、认证格式和模型名；密钥不得写入仓库。
- 与 B 的真实 Reviewer 返工闭环和 FENG dispatcher 的非 mock 集成。

## 阻塞依赖

1. FENG 提供真实 provider adapter 与 real-mode dispatcher/role worker 镜像入口。
2. B 提供真实 Reviewer 与 ArtifactRef 检查接口。
3. 学校平台提供 SuperPOD 账号、Slurm 作业和允许的 Apptainer 镜像位置。
