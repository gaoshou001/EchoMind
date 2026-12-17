# 免费托管原 Vue 页面

使用 `render-free.yaml`，不要选择原来的付费 `render.yaml`。这套配置只创建两个服务：

| 服务 | 类型 | 实例费用 |
| --- | --- | --- |
| echomind-demo-api | Docker Web Service，Free | $0/月 |
| echomind-demo-frontend | Vue Static Site | $0/月，免费用量内 |

保留原 Vue 界面、真实模型对话、四种业务角色、只读工具调用、预置知识检索、Skills 展示、当前进程运行统计和当前访客的工具追踪。检索使用 BM25 文本关键词，意图使用规则路由；不加载本地模型，不连接 Redis 或 Chroma。关闭知识写入、Skills 热加载、批量评测和 Java 切换。人工交接只生成建议，不会执行退款或创建真实工单。

这是演示部署，不是原完整后端的等价替代。会话只保存在进程内存中：最多保留最近 12 条消息/16,000 字符，每个访客最多 4 段会话；闲置一小时、重启或休眠后可能失效。前端会重新建立访客身份，并提示新对话。预置知识从 Git 仓库加载，重启后仍在。

## 1. 在 Render 创建

1. 打开 https://dashboard.render.com/ ，点击 **New → Blueprint**。
2. 选择 `gaoshou001/EchoMind`，分支 `main`。
3. 将 **Blueprint Path** 从 `render.yaml` 改为 **`render-free.yaml`**。名称可填 `echomind-free-demo`。
4. 页面应只列出上述 **两个**服务。API 的实例必须是 **Free / $0**，前端是 Static Site；不应出现 Redis、Chroma 或磁盘。
5. 输入 `ANTHROPIC_API_KEY`：从你本机 `.env` 复制对应值，只填 Key 本身，不带变量名或引号。不要填到前端环境变量，也不要贴到聊天里。
6. 默认模型为 `deepseek-flash`，接口为 `https://api.deepseek.com/anthropic`。如账户不能用该模型，在 API 服务 Environment 中将 `ANTHROPIC_MODEL` 改为账户实际支持的模型。
7. 检查资源费用后点击 **Deploy Blueprint / Apply**。不要升级付费实例或工作区。
8. 等待两个服务均为 **Live**。打开 **echomind-demo-frontend** 的 HTTPS 地址，这是给别人看的网页；不需要额外创建前端服务。

如果此前已创建付费服务，新增免费 Blueprint **不会自动停止旧资源的计费**。确认旧资源没有需要保留的数据后，在 Render 分别处理旧服务及磁盘；不要仅删除 Blueprint 就以为资源已删除。

## 2. 页面无法选择 Blueprint Path 时，手动创建

先创建后端：**New → Web Service → gaoshou001/EchoMind**，填写：

| 设置 | 值 |
| --- | --- |
| Branch | main |
| Language / Runtime | Docker |
| Dockerfile Path | ./Dockerfile.free |
| Region | Singapore |
| Instance Type | Free |
| Health Check Path | /health |
| ANTHROPIC_API_KEY | 你自己的 Key |
| ANTHROPIC_MODEL | deepseek-flash |
| ANTHROPIC_BASE_URL | https://api.deepseek.com/anthropic |
| DEMO_LLM_TIMEOUT_S | 40 |
| DEMO_MAX_TURNS_PER_HOUR | 30 |
| DEMO_MAX_TURNS_PER_SESSION | 8 |

等后端 Live，复制后端的 HTTPS 根地址。然后 **New → Static Site → gaoshou001/EchoMindFrontend**：

| 设置 | 值 |
| --- | --- |
| Branch | main |
| Build Command | npm ci && npm run build |
| Publish Directory | dist |
| NODE_VERSION | 22 |
| VITE_DEFAULT_BACKEND | python |
| VITE_DEMO_MODE | true |
| VITE_PYTHON_API_URL | 后端 HTTPS 根地址，不带 /chat |

前端环境变量是构建时配置，改动后必须重新部署前端。

## 3. 验证并分享

1. 打开后端 `/health`，确认 `status` 为 `ok`、`mode` 为 `free_demo`、`model_configured` 为 `true`。
2. 打开前端 URL，等待右上角显示已连接。免费后端休眠后的唤醒通常约一分钟，页面已增加等待时间。
3. 在知识库页搜索“退款”，应出现预置资料；在对话页询问“登录接口报 401，应该怎么排查？”。
4. 再发一条追问，确认能承接本次对话。在运行详情查看工具与知识来源。
5. 使用另一个浏览器/隐私窗口打开前端，应有独立访客身份。无需管理员 Token，不要向访客提供模型 Key。
6. 分享 **前端 URL**。电脑关闭后仍由 Render 托管。

如果浏览器以前保存过本地 API 地址，在页面“连接配置”里改为新的后端 HTTPS 根地址。冷启动时若超时，稍后刷新一次；服务首次构建失败则检查 API 的 Logs。API 401/402 通常是模型 Key 或余额问题，429 可能是演示额度或模型限流。

可用 `python scripts/check_free_demo.py --url https://实际API地址 --live` 检查真实对话、两轮记忆、重复请求去重与来源。`--live` 会产生两轮模型调用费用；去掉则只验证不收费的接口。

## 4. 免费范围和调用限额

- Render 免费后端：512 MB RAM / 0.1 CPU；闲置 15 分钟后休眠；工作区每月共享 750 个免费运行小时。无持久磁盘。
- 静态站点和后端仍消耗平台的构建及流量额度。绑定付款方式的账户超出某些额度可能产生用量费用，注意 Render Billing 页面；不将“Free 实例”理解成所有用量都无限免费。
- 如果希望 Render 端绝不产生超额账单，不要在 Render 工作区添加付款方式；免费带宽额度超出时服务会暂停，构建额度超出时新构建会暂停。调用 DeepSeek 等外部模型服务仍需要另外控制其账单。
- DeepSeek 真实对话独立按量计费。公开演示默认全站每小时最多 30 轮、每访客每小时 8 轮、并发 2 轮；每轮最多 3 次模型请求、每次最多输出 1200 tokens。
- 限额存储在内存中，重启会重置；重新创建访客身份可绕过单访客限制，但不能绕过当前进程的全站限制。这不是严格的月度费用上限，请同时控制模型账户余额/预算。
- 公开页面的对话内容、有限历史和检索片段会发送到配置的模型 API。访客会话 Token 由服务端随机签发，只用于隔离内存会话；输入的用户 ID 不用于身份授权。

本地验证：已构建精简 Docker 镜像并限制在 512 MB RAM / 0.1 CPU 下，验证真实 DeepSeek 两轮对话、预置知识来源、同一请求 ID 去重和私有工具追踪；测试结束时容器内存约 45 MiB。Vue 免费模式正式构建、18 项前端测试、11 项免费 API 测试和 15 项原轻量引擎测试通过。该结果是本机容器自测；Render 实际部署后的公网地址仍需按上面的步骤验证。

资料： [Render 免费方案](https://render.com/docs/free)、[实例规格](https://render.com/docs/compute-plans)、[Blueprint 配置](https://render.com/docs/blueprint-spec)、[DeepSeek 模型价格](https://api-docs.deepseek.com/quick_start/pricing/)。核对日期：2026-12-17。

## 本地运行

PowerShell 中使用独立虚拟环境安装 `requirements-free.txt`，将模型配置设为环境变量，然后执行：

```powershell
python -m free_demo.api
```

默认监听 `127.0.0.1:10000`。不会自动读取 `.env`，也不会把本机配置打包进 Docker 镜像。可以用已忽略的环境文件启动镜像进行本地验证：

```powershell
docker build -f Dockerfile.free -t echomind-free-demo:local .
docker run --rm --memory=512m --cpus=0.1 -p 127.0.0.1:10000:10000 --env-file .env echomind-free-demo:local
```

Vue 项目设置 `VITE_DEMO_MODE=true`、`VITE_PYTHON_API_URL=http://127.0.0.1:10000` 后运行 `npm run dev`，或 `npm run build` / `npm run preview` 查看生产构建。
