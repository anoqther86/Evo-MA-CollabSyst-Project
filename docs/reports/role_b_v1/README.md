# Researcher / Reviewer v1 测试证据

本目录只发布开发测试及公开 IANA 示例的脱敏结果，不包含 API key/密文、原始私聊、私有记忆、完整运行目录或持久预算账本。它不是课程隐藏测试集评测报告。

`research-report.md` 使用 Git 属性保留原始字节及模型输出的 Markdown 行末换行空格，避免 Windows 换行转换改变产物 SHA256。

版本由包含本目录的 Git 提交识别，框架基线为 `18093a86ae3ed8b5b049fa7db90919d51ecaef04`。接口/安装/接入见 [v1 交接文档](../../modules/ROLE_B_V1_HANDOFF.md)。

| 文件 | 内容 |
| --- | --- |
| [manifest.json](manifest.json) | 环境、固定镜像摘要、测试计数及代码/测试/案例的文本摘要（换行统一为 LF） |
| [pytest-output.txt](pytest-output.txt) | 提交前完整离线测试：285 passed in 9.94s |
| [pytest-junit.xml](pytest-junit.xml) | 285 项测试的机器可读结果；仅移除主机 hostname，计数、测试项及耗时不变；失败、错误、跳过均为 0 |
| [live-summary.json](live-summary.json) | 实际官网 DeepSeek 五步流程、调用量、耗时、审查结论、用户确认的 CNY 0.07 费用 |
| [model-step-results.json](model-step-results.json) | 五次角色 worker 的真实输出，保留协议结果与 usage；不包含完整输入上下文或主机启动环境 |
| [research-report.md](research-report.md) | Researcher 实际生成并导出的 Markdown 文件，字节未改动，SHA256 与产物引用一致 |
| [source-metadata.json](source-metadata.json) | 真实 IANA 抓取的 URL、时间、hash、正文长度和截断状态；完整网页正文留在仓库外 |

## 测试条件

2026-11-14，WSL2 / Ubuntu 24.04、Apptainer 1.5.5、Python 3.11.18。pytest 在镜像已安装包上运行，测试目录只读挂载；没有将开发源码覆盖安装包。测试进程断网，未注入模型 key。测试使用固定回执/模拟 HTTP 验证行为，不产生付费 API 调用。

核心测试命令为：

```bash
python -I -m pytest -p no:cacheprovider /input/tests --junitxml=/work/pytest-junit.xml
```

本机镜像定义作为构建记录存于 [scripts/local/images](../../../scripts/local/images/README.md)。在其他 Linux/WSL 机器上，可按交接文档安装依赖和本包，再运行 `python -m pytest`；这能复现功能测试，但不等同于复现本机容器隔离配置。

## 真实与模拟的边界

真实模型记录来自 `deepseek-v4-pro`：Researcher 写文件、导出、提交，Reviewer 读取并给出 pass。初始来源是可信控制器已获取的 IANA 正文，因此这次流程不验证自主发现来源能力，也没有执行代码测试或 Git 工具。

模型调用 5 次，输入 19,821 token、输出 1,166 token，总计 20,987 token，流程耗时 18.36 秒。费用 CNY 0.07 为用户提供的实际记录，程序未读取账单。输出中的 Reviewer pass 是角色审查意见；独立评分仍为 ungraded，不据此计算课程完成率或记忆收益。没有为本次提交重新付费跑模型。

JUnit 时间戳保留 UTC；本机用户时区为 Asia/Shanghai。共享 XML 仅脱敏了主机 hostname，原始输出保留于本机仓库外。`manifest.json` 的代码摘要不包含本文件自身，避免自引用。实际 Git 提交是该版本的最终标识。
