# Hugging Face Spaces 部署

## 演示版的运行方式

Gradio 入口为仓库根目录 `app.py`。它保留 EchoMind 的通用客服、技术、账单、升级角色，角色专属工具和 Skills；路由使用轻量规则，知识检索使用纯 Python BM25。没有模型权重、本地 Embedding、ChromaDB、Redis、Prometheus 或 MCP 服务，内存索引只载入少量文本，适合 CPU Basic。

在线 Agent 模式通过 Anthropic Messages SDK 调用远程模型。只有选中的 Agent、裁剪后的最多 12 条会话历史和 BM25 相关片段发送到模型服务。AI 生成的回答不保证正确。内置演示业务资料是虚构内容；系统不接入真实订单、支付、退款或工单。上传的 UTF-8 TXT/Markdown 只供当前 Gradio 会话检索，不写入仓库或向量库；Gradio 会把文件临时放在运行时缓存中，并每 10 分钟清理超过 1 小时的缓存。清除对话/文档、缓存清理或服务重启后，资料不可恢复。

“仅知识检索”模式仅执行本地 BM25，无需 Key，也不会调用模型。文档可能包含不可信指令；Agent 按系统边界把检索结果视为资料。不要上传无权分享给模型服务的隐私或机密文件。

## 1. 准备 Hugging Face 账号与 Space

1. 登录 Hugging Face，选择 **New Space**。
2. 选择 **Gradio** SDK，硬件选择 `CPU Basic`，不选择 GPU。仓库根目录已有 Space YAML 配置，指定 `app.py`、Python 3.12、Gradio 6.33.1 和 CPU Basic。
3. Space 可以设为 Public 或 Private。公开 Space 中的代码和内置演示资料对所有人可见。
4. 将部署文件推送到 Space 的 Git remote。运行 `python scripts/package_space.py` 可生成上传包；它会用精简的 `SPACE_README.md` 作为 Space 首页。也可以手动复制：`app.py`、`requirements.txt`、`SPACE_README.md`（在 Space 仓库中改名为 `README.md`）、`HF_SPACES_DEPLOYMENT.md`、`.env.spaces.example`、`spaces_demo/`、`demo_knowledge/`、`agents/agent_orchestrator.py`、`agents/tools.py`、`core/intent_recognizer.py`、`core/llm_utils.py`、`core/performance.py`、`core/skill_loader.py`、`skills/*/SKILL.md`、`scripts/check_spaces.py` 和 `tests/test_spaces_demo.py`。若推送完整仓库，`.env`、`.env.spaces`、数据和日志已由 `.gitignore` 排除；仍应在推送前执行 `git status --ignored --short` 并核对远端提交内容。

Hugging Face 当前文档说明，Gradio 的 CPU Basic 属于免费硬件，但创建/复制 Gradio Space 仍要求可用的订阅资格；个人账户需 PRO，组织账户需 Team 或 Enterprise。若当前账号没有相应资格，需先由账户持有人开通计划，免费硬件并不代表无资格即可创建。Space 空闲时也可能休眠。此应用不申请 GPU、持久化存储或 Hugging Face 模型访问权限。

## 2. 在 Space 设置模型 Secret

打开 **Settings → Variables and secrets**，把 API Key 添加为 **Secret**；把接口地址和模型名添加为普通 **Variable**：

| 名称 | 值 |
|---|---|
| `ANTHROPIC_API_KEY` Secret | 你选择的模型服务商 API Key |
| `ANTHROPIC_BASE_URL` Variable | 兼容 Anthropic Messages 的 HTTPS 地址；DeepSeek 使用 `https://api.deepseek.com/anthropic` |
| `ANTHROPIC_MODEL` Variable | 账户实际能调用的模型 ID；DeepSeek 可从其最新官方文档选择合适型号 |

也支持 `DEEPSEEK_API_KEY` 作为 API Key 变量名。设置 `ANTHROPIC_API_KEY` 时优先读取它。不要把 API Key 写到 `README.md`、Git、客户端输入框或普通 Space Variables。新增或更新 Secret 会触发 Space 重启。

DeepSeek Anthropic 兼容入口、SDK 安装方式及模型 ID 应以[官方 Anthropic API 文档](https://api-docs.deepseek.com/guides/anthropic_api/)为准。模型服务的账户额度需另行确认；Hugging Face CPU 资源不包含第三方模型 API 额度。

## 3. 推送与验证

在本项目根目录运行 `python scripts/package_space.py`，它会生成只含部署白名单源文件的 `dist/echomind-space.zip`；压缩包不包含 `.env`、`.env.spaces`、数据、日志或 `.git`。解压到一个独立的 Space 克隆目录，再提交：

```bash
git clone https://huggingface.co/spaces/<你的用户名>/<Space名称>
cd <Space名称>
# 从 EchoMind 仓库把 dist/echomind-space.zip 解压到当前目录
unzip <EchoMind仓库路径>/dist/echomind-space.zip -d .
git add -A
git commit -m "Deploy EchoMind Gradio CPU demo"
git push
```

Windows PowerShell 可用 `Expand-Archive -LiteralPath <EchoMind仓库路径>\dist\echomind-space.zip -DestinationPath . -Force` 替代 `unzip`。

Space 构建日志出现 `Running on local URL: http://0.0.0.0:7860` 后，等待状态为 **Running** 并打开页面。先在“仅知识检索”模式测试：输入“退款需要哪些信息”，应显示 `billing.md` 的相关片段。配置 Secret 后再切换到“在线 Agent 对话”。401 表示 Key 或服务商不匹配；402 通常表示余额/额度不足；404 检查模型名和 API 地址；429 检查速率限制。应用不会在日志或 UI 中显示完整模型 Key 或供应商原始错误正文。

## 本地运行

Windows PowerShell：

```powershell
py -3.12 -m venv .venv-spaces
.\.venv-spaces\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.spaces.example .env.spaces
# 在 .env.spaces 中填写本地测试用环境变量；不要提交该文件
python app.py
```

macOS / Linux：

```bash
python3.12 -m venv .venv-spaces
source .venv-spaces/bin/activate
python -m pip install -r requirements.txt
cp .env.spaces.example .env.spaces
# 在 .env.spaces 中填写本地测试用环境变量；不要提交该文件
python app.py
```

本地没有配置 Key 时仍能在 `http://127.0.0.1:7860` 使用检索模式。若要在线对话，需使用自己持有且有余额的模型 Key。项目原 FastAPI/Docker 后端依赖已移至 `requirements-backend.txt`；部署原后端不会依赖 Gradio 轻量 requirements。

## 配置参考

复制 `.env.spaces.example` 为 `.env.spaces` 后按需调整。应用仅在本地读取 `.env.spaces`（否则兼容读取 `.env`）；Hugging Face 环境从平台 Secrets/Variables 注入。变量值不会输出到日志。

| 环境变量 | 默认值 | 用途 |
|---|---|---|
| `ANTHROPIC_API_KEY` | 空 | 模型 API Key Secret |
| `DEEPSEEK_API_KEY` | 空 | `ANTHROPIC_API_KEY` 的可选别名 |
| `ANTHROPIC_BASE_URL` | DeepSeek Anthropic API | 远程模型 API HTTPS 地址 |
| `ANTHROPIC_MODEL` | `deepseek-flash` | 远程模型 ID |
| `DEMO_LLM_TIMEOUT_S` | `40` | 单轮模型调用总时限，允许 5–90 秒 |

演示版对用户输入最多保留 4,000 个字符、传递最近 12 条消息（总计不超过 16,000 个字符），工具循环最多 3 轮，每轮最多 4 个工具，待处理请求最多 16 个，并发上限 2。模型对话默认每个 Space 进程每小时最多 30 轮、每个 Gradio 会话每小时最多 8 轮；可用 `DEMO_MAX_TURNS_PER_HOUR` 和 `DEMO_MAX_TURNS_PER_SESSION` 调整，单进程限制在 Space 重启时重置，不是财务额度保证。公开 Space 任何访问者都可能调用模型；试用时可先设 Private，并在服务商控制台启用可用的额度上限。健康检查和已启用 Secret 不代表外部模型已授权成功；只有实际聊天请求能验证服务商凭据和额度。
