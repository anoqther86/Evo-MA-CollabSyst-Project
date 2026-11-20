# 本机 v1 镜像构建记录

这里保存实际使用的两份 Apptainer 定义，便于 C 查看镜像依赖与固定入口，不包含镜像二进制或任何密钥：

1. `framework-python311.def`：从 Python 3.11 slim 基础镜像构建，安装框架基线的 `requirements.lock` 和包；其 `%files` 输入原先准备在 `/home/aurora/evocollab-sandbox/build/framework/`。
2. `role-b-python311.def`：以已构建的 `images/agent-python311.sif` 为 localimage，再安装本次 Role B 代码；输入位于 `build/role-b/`，只需 `src/` 与 `pyproject.toml`。

原机器使用 Ubuntu root 构建镜像，运行始终使用普通用户。此处保留的路径与 `scripts/local/run_role_b.py` 一致，是本机配置，不是跨机器一键安装器。其他机器须由可信开发者调整构建路径和启动器配置；不要把整个 HOME、仓库、凭据或运行数据加入镜像。

已验证 Role B 镜像 SHA256：`4afc893616d899e99cb640676681714f8ffd27da1daf49e70c4b520955241a12`，见 [测试证据](../../../docs/reports/role_b_v1/README.md)。基础镜像标签可能变化，重新构建不保证字节级相同，必须记录新的镜像摘要及实际 Python/依赖版本。

这两份定义描述镜像内容；隔离参数、只读输入、禁网代码执行和 cgroup 限制属于启动器/后端的职责，不能从成功构建镜像推断隔离已经通过。队友优先按 [v1 交接说明](../../../docs/modules/ROLE_B_V1_HANDOFF.md) 跑普通离线功能测试，再与 C 的正式 SandboxBackend 集成。
