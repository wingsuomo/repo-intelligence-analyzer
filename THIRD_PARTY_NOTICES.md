# 第三方开源声明与致谢

本仓库中复用或移植了以下 MIT 开源项目的部分组件与算法实现，均保留其原始版权与 MIT 许可证声明：

## Understand-Anything

- 来源：`Egonex-AI/Understand-Anything`（Commit `17550efd7f70c9af683ce2b4bf0bd71f42593500`）
- 版权：`Copyright (c) 2026 Yuxiang Lin; Copyright (c) 2026 Infinite Universe, Inc.`
- 复用说明：
  - 通过 `@understand-anything/core`（位于 `vendor/understand-anything/packages/core`）运行 `TreeSitterPlugin`、`LanguageRegistry`、`GraphBuilder`、`detectLayers`、`extractFileFingerprint`、`compareFingerprints` 等结构分析与指纹能力。
  - 在本地适配中将 workspace 协议转换为 npm 本地工作区配置，固定 `tree-sitter-c-sharp@0.24.0`，并为 `TreeSitterPlugin` 补充只读 `inspectSyntaxTree` 回调以提取精确方法范围、导入别名与继承声明；TS/TSX 语法缺口由本地 TypeScript 编译器补充解析并独立标注来源。
- 许可证：[vendor/understand-anything/LICENSE](vendor/understand-anything/LICENSE)（Swift 语法额外许可证保留在对应子包中）

## deepwiki-open

- 来源：`AsyncFuncAI/deepwiki-open`（Commit `f216676fa37042c04eba3ccef56098d011670913`）
- 版权：`Copyright (c) 2024 Sheing Ng`
- 复用说明：
  - `services/intelligence/_dw_original.py` 保留了 `LineTrackingTextSplitter` 与 `_locate_snippet` 的原始实现。
  - `services/intelligence/chunks_base.py`、`retrieval.py`、`workflow.py` 与 `evidence.py` 参考并移植了其分块、向量检索与 Codemap 分阶段生成思路，并加入了 BM25/图扩展混合检索、向量缓存与完整片段哈希校验。
- 许可证：[vendor/deepwiki-open/LICENSE](vendor/deepwiki-open/LICENSE)

## OpenDeepWiki

- 来源：`AIDotNet/OpenDeepWiki`（Commit `7aa53b8427994da27d0bc44e35553f47fec83a33`）
- 版权：`Copyright (c) 2025 AIDotNet`
- 复用说明：
  - `services/intelligence/workflow.py` 与 `prompts.py` 参考并移植了其 `Catalog → Document`、受控只读源码工具预算、逐章检查点与受影响章节增量更新流程，改为读取固定 Commit 快照并由宿主完成校验后原子发布。
- 许可证：[vendor/opendeepwiki/LICENSE](vendor/opendeepwiki/LICENSE)

## 其他运行依赖

- FAISS 与 FastEmbed 由 `requirements.txt` 安装；模型权重不随源码分发。
- `intfloat/multilingual-e5-small` 采用 MIT 协议，运行时下载官方 ONNX 权重并使用均值池化、归一化与 `query:` / `passage:` 前缀。
- LLM 生成支持本地 Codex CLI（受限只读子进程）及标准 OpenAI 兼容 HTTP 接口。
