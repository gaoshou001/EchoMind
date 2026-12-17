# Render 部署：原 Vue 页面 + 完整 Python Agent/RAG

如果需要免费托管原 Vue 演示，请改用 [`render-free.yaml`](render-free.yaml)，步骤见 [免费部署说明](RENDER_FREE_DEPLOYMENT.md)。下文的 `render.yaml` 会创建付费服务。

此方案部署原 `EchoMindFrontend` Vue 页面和 `api.main:app` FastAPI 后端，保留 Redis 会话记忆、ChromaDB 知识库与长期记忆、Skills、MCP、监控和评测接口。模型通过 API 调用，不部署本地大语言模型。Chroma 的小型 ONNX 文本向量模型仍在 API 容器内运行，与原版一致。

## 资源和费用

仓库根目录 `render.yaml` 会创建下面 4 个服务，后端服务同在 Singapore 区域：

| 服务 | 用途 | 初始规格 | 按整月运行估算 |
| --- | --- | --- | --- |
| echomind-frontend | Vue 静态站点，公网入口 | Static Site | 免费额度内 $0 |
| echomind-api | FastAPI / Agent / 向量生成 | 0.5 CPU / 512 MB | $7 |
| echomind-chroma | 私网 ChromaDB | 0.5 CPU / 512 MB + 1 GB 磁盘 | $7.25 |
| echomind-redis | 私网 Redis 兼容 Key Value | 256 MB，持久化开启 | $10 |
| API 数据盘 | 评测基线 | 1 GB | $0.25 |

合计约 **$24.50/月**，不包含模型 API、税费及超额流量/构建费用。小流量演示先使用此规格；API 需要更高并发、运行大量评测或出现 OOM 时，可将 API 升级至 1 CPU / 2 GB（$25/月），合计约 **$42.50/月**。以创建页面显示的实际费用为准。个人使用可选择 Hobby 工作区；工作区订阅与各服务算力费用分开。

价格核对日期：2026-12-17。参考：[Render 价格](https://render.com/pricing)。Chroma 与 Redis 都不开放公网入口。Redis 会话仍按应用原有 TTL 过期，不是永久会话归档。

## 1. 用 Blueprint 创建整个项目

1. 打开 [Render Dashboard](https://dashboard.render.com/)，点击 **New → Blueprint**。
2. 选择 `gaoshou001/EchoMind` 仓库；分支为 `main`。
3. Blueprint 文件路径使用默认的 **render.yaml**。实例名称可以填写 `echomind-demo`。
4. Render 应识别到上述 4 个服务。确认也有权限读取 `gaoshou001/EchoMindFrontend`。
5. 填写两个秘密配置输入：
   - `ANTHROPIC_API_KEY`：本机 `.env` 中的真实 DeepSeek API Key。
   - `ANTHROPIC_MODEL`：本机 `.env` 中已经验证可用的模型 ID。不要填写聊天产品名称。
6. 当前配置针对 DeepSeek 的 Anthropic 兼容接口，`ANTHROPIC_BASE_URL` 已设为 `https://api.deepseek.com/anthropic`。若换服务商，需同步修改接口地址。
7. 查看价格明细，确认后点击 **Deploy Blueprint / Apply**。付费服务可能需要先绑定付款方式。

密钥只在 Render 的配置页面填写，不要放进 Vue 环境变量或 GitHub。Blueprint 自动生成一个独立的 `ECHOMIND_ADMIN_TOKEN`；它是项目访问令牌，和模型 Key 用途不同。

不要另外逐个创建同名服务，否则可能与 Blueprint 资源冲突。如果已经创建了服务，先核对现有名称与 Blueprint 中的名称。

Blueprint 会自动连接 Redis 私网 URL、Chroma 私网主机名，以及前端所需的后端 HTTPS URL。启动脚本使用 `$PORT`，等待数据服务就绪，并使用 production 鉴权。

## 2. 验证服务并配置网页权限

1. 等待 Redis 和 Chroma 就绪、API 和前端显示 **Live**。首次 API 镜像构建需安装 Python 依赖并下载约 79 MB 向量模型，耗时取决于构建环境。
2. 打开 API 服务页面提供的 `https://实际API域名/health`，应返回 `status: ok`。不要把这个 API 地址当作前端演示地址。
3. 在 API 服务 **Environment** 中复制自动生成的 `ECHOMIND_ADMIN_TOKEN`。
4. 打开前端服务的公网 URL，选择 **Python**。点击右上角连接配置，粘贴到 **API 访问 Token（启用鉴权时填写，仅本页保存）**，保存。
5. 输入一句简短问题，检查收到真实模型答复；切换知识库、监控和 Skills 页面核对数据。

管理员令牌仅保存在页面内存，刷新页面需要重新填写。不要将它发给普通访客。页面本身公开可浏览；模型聊天和数据接口需要项目访问令牌。

当前只部署 Python 后端，Java 标签仍保留原页面设计；选择 Java 将无法连接，除非另行部署对应 Java 项目。

## 3. 导入云端知识库

云端新建的 Chroma 数据库初始为空。生产模式不会自动注入本机演示数据，也不会上传你的本地数据库。

使用管理员令牌，在原 Vue 页面的 **知识库** 导入需要展示的 `.md`、`.txt` 或 `.json` 文件。可先选择仓库 `demo_knowledge/` 中的虚构业务示例。云端导入内容和长期记忆存放在 Chroma 持久化磁盘，评测基线单独保存在 API 数据盘。

## 4. 让其他人试用

前端公网 URL 可以直接分享。若要让评审实际聊天，给每位评审生成独立的随机项目 Token，使用原有 `ECHOMIND_API_TOKENS` 配置映射到不同 `user_id`，角色为 `user`。不要共享管理员 Token。

可在本机运行 `python scripts/create_review_tokens.py --reviewers 3`。脚本生成 `.env.render.tokens.json`，不在终端打印令牌，且该文件被 `.gitignore` 忽略。将文件内容作为 API 服务环境变量 `ECHOMIND_API_TOKENS` 的值保存并重新部署；然后使用该文件中的新管理员令牌。此配置存在时优先于 Blueprint 自动生成的 `ECHOMIND_ADMIN_TOKEN`。

将对应评审 Token 私下交给评审，让对方在网页“连接配置”中填写。`user` 权限允许聊天、检索和查看 Skills/知识库统计；知识库写入、监控、工具追踪和评测保持管理员权限。后台完整能力仍可由你使用。不要仅依赖前端 userId 字段隔离访客，服务端以 Token 身份为准。

本配置尚未加入匿名访问和模型用量限额；面向不特定公众开放聊天前，需要另行配置访客身份与服务端限流。当前适合通过独立 Token 邀请评审试用。

## 故障定位

部署后可运行 `python scripts/check_render.py --url https://实际API域名 --live` 自测。先在本机环境变量设置项目管理员 Token（或使用 `--env-file` 指向忽略的本地配置文件）。此命令会发起两次真实模型请求，验证健康检查、鉴权、监控/Skills、会话记忆、重复请求去重和工具追踪；不打印令牌或对话内容。

- 构建误选 Gradio：原 API 的依赖文件为 `requirements-backend.txt`。Blueprint 使用 Docker，不使用根目录 Gradio 的 `app.py` 启动。
- `401`：确认网页填的是项目 Token；模型 Key 填在 Render 后端环境变量。两者不能互换。
- 模型调用失败：在 API Logs 检查模型 HTTP 状态，核对 Key、模型 ID、接口地址和模型账户余额。
- `Waiting for Redis / Chroma`：确认三个后端服务在同一工作区和区域，Chroma 服务已监听 8000，REDIS_URL 和 CHROMA_HOST 来自 Blueprint。
- `137` / `OOM`：提升对应服务的内存；修改 Blueprint 的规格后再同步，防止后续同步恢复旧规格。
- 前端仍请求 `/api/python`：确认使用最新前端提交，`VITE_PYTHON_API_URL` 已映射到 API 的 `RENDER_EXTERNAL_URL`，然后重新部署前端。若手动保存过连接地址，网页设置优先，需要同步修改。
- MCP Host 校验：启动脚本自动允许 API 实际 Render 域名；从自定义域名或其他网页调用 MCP 时，再补充 `MCP_ALLOWED_HOSTS` / `MCP_ALLOWED_ORIGINS`。
- 重新部署 API 会终止尚未完成的评测任务；知识库和已落盘基线保留。

应用的监控页面与 `/metrics` 接口保留；独立 Prometheus 时序采集容器不包含在这 4 个服务中，如需长期监控历史可另外添加采集服务。

参考：[Blueprint 配置](https://render.com/docs/blueprint-spec)、[持久化磁盘](https://render.com/docs/disks)、[Key Value](https://render.com/docs/key-value)。
