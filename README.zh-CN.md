<div align="center">
  <h1>Repo Intelligence</h1>
  <p><strong>理解任意代码库，每条结论都可回到源码核验。</strong></p>
  <p>面向代码仓库的本地证据优先代码理解工作台。<br>基于固定 Commit 探索语义架构与调用链、阅读结构化 Wiki，并将每一处引用定位到精确行号与 SHA-256 哈希。</p>
  <p><strong>本地优先 · Python 3.12+ &amp; Node.js 22+ · FastAPI + Next.js · MIT 协议 · 无遥测上报</strong></p>
  <p><a href="README.md">English</a> · <strong>简体中文</strong></p>
  <p>
    <a href="#为什么选择-repo-intelligence">核心价值</a> ·
    <a href="#快速开始">快速开始</a> ·
    <a href="#模型配置">模型配置</a> ·
    <a href="#架构与目录">架构与目录</a> ·
    <a href="#本地优先与明确边界">边界与安全</a>
  </p>
</div>

## 为什么选择 Repo Intelligence

当高层次的代码解释能够随时回溯到已提交源码时，才真正值得信任。Repo Intelligence 在本地工作台中结合确定性的多语言结构解析与有证据约束的模型生成。

| 你关心的问题 | Repo Intelligence 提供的能力 |
| --- | --- |
| **“这个仓库的整体架构是什么？”** | 生成语义架构图谱，将真实文件成员归类到职责组件，并聚合代码依赖边与覆盖边界。 |
| **“从这个函数出发的执行链是什么？”** | 支持从任意入口函数进行跨文件调用链追踪（可限定组件），显式展示深度/节点预算与未解析边界。 |
| **“Wiki 或问答的结论可靠吗？”** | 所有引用均校验固定 Commit 下的文件路径、行范围与 SHA-256 哈希；模型解释统一标为推断。 |
| **“某项功能在仓库的哪里实现？”** | 融合 FAISS 向量检索、BM25 关键词检索与依赖图扩展，并提供本地向量缓存。 |
| **“两次 Commit 之间到底改了什么？”** | 基于文件哈希与结构指纹增量复用解析与向量；Diff 视图将 Git 代码变化与解析能力升级分离展示。 |
| **“任务能中断恢复或导出吗？”** | SQLite 持久化任务检查点（支持取消、重试与单实例续跑），并支持导出含文档、图谱、源码与证据的 ZIP 知识包。 |

## 快速开始

**环境要求：** Node.js 22+、Python 3.12+、Git。

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
npm ci
cp .env.example .env
npm run dev
```

也可直接运行 `./dev` 启动。启动后访问：

- **工作台：** `http://127.0.0.1:3007`
- **API 文档：** `http://127.0.0.1:8007/docs`

按 `Ctrl+C` 停止服务。两个启动入口均会自动编译内置解析器内核。

### 导入仓库

在工作台点击“导入仓库”后，支持导入：

- **本地 Git 仓库：** 支持手填路径，或在 macOS 下点击“选择文件夹”通过系统目录窗口浏览任意可读 Git 仓库（含 `.git` 为文件的 worktree）。默认不限制目录位置，仅在显式配置 `REPO_ALLOWED_ROOT` 时限定根目录范围。
- **公开远程仓库：** 支持 GitHub、GitLab、Bitbucket 的公开 HTTPS 仓库地址。

## 模型配置

仅读取项目 `.env`（或 `REPO_ENV_FILE` 指定路径）及进程环境变量（环境变量优先）。配置、模型权重与 SQLite/FAISS 数据均不纳入 Git。

### 本地 Codex CLI + FastEmbed（默认示例）

```dotenv
REPO_LLM_PROVIDER=codex-cli
REPO_LLM_MODEL=codex:your-model
REPO_EMBEDDING_PROVIDER=fastembed
REPO_EMBEDDING_MODEL=intfloat/multilingual-e5-small
```

- **Codex CLI：** 复用本机已登录状态，在空临时目录中以受限只读模式运行（关闭原生 shell、应用、浏览器与插件工具）；源码读取完全经由工作台提供的有预算只读工具完成。
- **问答与分析模型独立选择：** 支持在“仓库问答”与“导入/重新分析”时单独选择模型。候选来自默认模型、`REPO_LLM_MODELS` 逗号列表或本机 `CODEX_HOME`（默认 `~/.codex`）可见缓存；所选分析模型会随任务持久化。
- **FastEmbed：** 在本地 CPU 上运行 `intfloat/multilingual-e5-small`（首次运行自动下载约 465 MB 官方 ONNX 与 tokenizer 至 `var/models`），Embedding 过程不向外发送源码。

### OpenAI 兼容 HTTP

生成模型与 Embedding 服务可分开配置：

```dotenv
REPO_LLM_PROVIDER=openai
REPO_LLM_BASE_URL=https://your-provider.example/v1
REPO_LLM_MODEL=your-chat-model
REPO_LLM_API_KEY=configure-locally
REPO_EMBEDDING_PROVIDER=openai
REPO_EMBEDDING_BASE_URL=https://your-provider.example/v1
REPO_EMBEDDING_MODEL=your-embedding-model
REPO_EMBEDDING_API_KEY=configure-locally
```

对应调用 `/chat/completions` 与 `/embeddings`。未配置生成模型时工作台会切换至明确标注的结构模式，不把模板当作模型结果。切换 Embedding 模型后需重新生成快照，避免混用旧向量索引。

默认参数：Wiki 目录上限 **6 章**（`REPO_MAX_CHAPTERS`），单阶段工具轮数上限 **3 轮**（`REPO_MAX_TOOL_ROUNDS`，架构阶段至少允许 5 轮、24 次只读调用），单次模型超时 **240 秒**（`REPO_MODEL_TIMEOUT`）。

## 架构与目录

运行链路：**固定 Commit → 多语言 AST 与指纹提取 → 混合检索索引 → 语义架构、Wiki 与流程生成 → 引用范围与哈希校验 → 不可变快照**。

```text
apps/api/                 FastAPI 接口、任务调度、SQLite 存储与快照发布
apps/web/                 Next.js、React Flow、TanStack Query 前端工作台
services/analyzer-ts/     Node/Tree-sitter 多语言解析与 TypeScript 补充解析
services/analyzer_py/     Python 作用域、导入与调用关系解析
services/intelligence/    模型调用、行号分块、混合检索、证据校验与文档工作流
vendor/                   本地封装的解析器内核与第三方开源许可证
packages/schemas/         OpenAPI 契约与生成类型
tests/                    后端契约、恢复、增量、国际化与导航测试
scripts/                  本地开发启动、Schema 导出与端到端模型校验脚本
docs/                     界面与架构设计说明
```

### 环境变量

| 变量 | 默认值 | 用途 |
| --- | --- | --- |
| `REPO_ALLOWED_ROOT` | 不限制 | 可选：显式限制允许导入的本地仓库根目录 |
| `REPO_DATA_DIR` | `var` | SQLite（`knowledge.sqlite3`）、FAISS 索引与本地模型缓存目录 |
| `REPO_NODE` | 启动脚本设置 | 解析器子进程使用的 Node.js 可执行文件路径 |
| `REPO_ENV_FILE` | 项目 `.env` | 自定义环境变量配置文件路径 |

<details>
  <summary><strong>开发与验证命令</strong></summary>

```sh
npm test
npm run test:navigation
npm run test:locale
npm run build
npm run typecheck
npm run schema
./node_modules/.bin/openapi-typescript packages/schemas/openapi.json -o apps/web/src/lib/schema.d.ts
```

配置好模型后，可运行内置的独立最小样本校验脚本验证真实端到端链路：

```sh
.venv/bin/python scripts/verify_models.py
```

</details>

## 本地优先与明确边界

- **仅限本地单机使用：** 当前为单机、单服务实例版本，默认绑定 `127.0.0.1`，不包含多用户鉴权、私有仓库凭据管理或隔离执行集群。**请勿在未配置鉴权的情况下通过反向代理将服务直接暴露到公网**；如需限制本地目录范围，请显式设置 `REPO_ALLOWED_ROOT`。
- **只读与静态边界：** 仅读取 Git 已提交的源码 blob，不执行目标仓库脚本，也不纳入未提交修改。引用校验用于确认固定 Commit 内的精确位置与 SHA-256 哈希，不代表运行时轨迹证明。
- **扫描与语言支持：** 单次扫描上限为 10,000 个文本文件、单文件 512 KB，自动跳过依赖、构建产物、环境文件与锁文件并记录原因。Python、TypeScript/JavaScript、C#、Go、Rust、Java 具备完整语法回归覆盖（TS/TSX 语法缺口或嵌入 NUL 由 TypeScript 编译器严格补充解析），其余语言依赖底层语法支持。
- **暂未纳入范围：** Concept Map、运行时 Trace、完整多轮会话与架构语义 Diff 属后续范围。更多设计细节见 [docs/DESIGN.md](docs/DESIGN.md)。

## 许可与致谢

本项目基于 **MIT 协议** 开源，详见 [LICENSE](LICENSE)。复用的第三方开源组件与代码归属说明见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
