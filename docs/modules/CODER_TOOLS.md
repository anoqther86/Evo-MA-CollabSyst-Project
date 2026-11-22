# Coder、工具、产物与发布模块

负责人：组员 C。分支：`feat/coder-tools`。接口版本：`schema_version="1"`。

## 能力边界

- `CoderAgent` 通过公共 `ModelClient` 产生单步动作；offer、tool、delegate、submit 和 fail 均由公共契约校验。
- `WorkspaceFiles` 提供带 SHA-256 乐观并发检查的 create/read/update/delete，并拒绝绝对路径、`..`、反斜杠逃逸、符号链接和 `.git`。
- `LocalSandboxBackend` 只用于本机开发验证，固定执行 Python/pytest、限制参数、超时和输出大小；所有回执标记 `isolation=unverified_local`。
- `ApptainerSnapshotRunner` 实现最终团队网关要求的 `run_snapshot(request, files)`；仅在 Linux、镜像哈希匹配且八项平台探针全部 PASS 时构造成功。
- `FileArtifactStore` 冻结内容与 manifest，接收者必须先获得显式 grant，随后只物化授权副本。
- `GitPublisher` 从指定 base SHA 克隆干净工作树，生成完整 diff 和 action hash；批准必须匹配 hash，发布使用真实受信任身份、普通 commit/push，并核验远端 ref。

## 本地 Python 3.12 运行

```powershell
$env:PYTHONUTF8='1'
.\.venv-py312\Scripts\python.exe -m pytest -q
```

运行单个 Coder 固定模型样例：

```powershell
.\.venv-py312\Scripts\python.exe -m evo_ma agent-test `
  --agent coder `
  --case fixtures\dev\coder\delegate_research.json `
  --mock `
  --implementation evo_ma.agents.coder:CoderAgent
```

`model_responses` 是固定 JSON，不会联网或消耗模型额度。真实运行必须由可信启动配置提供 DeepSeek/HKGAI endpoint、模型名和 key；key 只放环境变量。

真实 HKGAI Coder 闭环使用：

```powershell
$env:EVO_LLM_API_KEY='<从安全环境注入>'
$env:EVO_LLM_BASE_URL='https://api1.hkgai.net'
$env:EVO_MODEL='t2_hkgai-v3_fp8_1m_e7'
$env:EVO_DATA_DIR='<仓库外运行目录>'
.\.venv-py312\Scripts\python.exe scripts\run_hkgai_coder_e2e.py
```

脚本不会输出或保存 key。2026-11-19 的真实运行中，服务把请求的 e7 模型报告为 e10；报告必须同时保留 requested/reported model。

## 目标平台验证

在获准的 SuperPOD Slurm 作业中运行：

```bash
bash scripts/superpod/verify_c_sandbox.sh docs/reports/coder_superpod_evidence.txt
python scripts/superpod/verify_apptainer_runner.py \
  --image "$EVO_IMAGE_PATH" \
  --output "$EVO_DATA_DIR/apptainer-verification.json"
```

本机 Windows 结果不能替代 Apptainer 隔离证据。未实际取得 SuperPOD 作业、镜像和挂载策略时，报告必须保持 `UNVERIFIED`。

## 已知限制

- Apptainer runner 与 FENG 的注入接口已实现；最终镜像仍需在学校 Slurm 计算节点运行八项探针。
- HKGAI `api1.hkgai.net` 已验证 Bearer 认证和 `/v1/chat/completions` JSON 输出；服务端模型映射仍需课程方确认。
- LocalSandboxBackend 会在进程结束后截断捕获输出，不能作为对抗恶意程序的生产隔离。
