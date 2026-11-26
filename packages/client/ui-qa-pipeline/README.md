# QA 流水线侧栏面板（ws 分支）

## 是什么

在 dsh 右侧栏加一个「QA 流水线」面板：案件表、三色判定（🟢正式/🟡复核/🔴拦截）、每案待复核项、blocker 逐轮递减收敛图。

- **Client 半**（本包 `src/client/`）：注册 sidebar tab 类型（`qa-pipeline`）+ 引导入口 + 会话头部「QA 流水线」按钮 + 面板组件。
- **Host 半**（`packages/qa/qa-pipeline-api`）：Node 插件，注册 `/qa-pipeline-api/index`，读取流水线判定结果并聚合。

## 数据来源

面板读 `dataDir`（cordis config `dataDir`，默认 `<cwd>/.qa-pipeline`）：
- 优先 `<dataDir>/qa_index.json`（`qa_index.py` 生成）
- 否则扫描 `<dataDir>/dispatch/{delivered,review,blocked}/*.verdict.json`

生成数据：
```bash
cd /home/devbox/project/deepseek-harness
python3 .agents/skills/document-batch-qa/scripts/run_case.py <zip或案件目录> --out /home/devbox/project/deepseek-harness/.qa-pipeline
```

## 构建

```bash
export PATH="$HOME/.local/share/pnpm:$HOME/.nvm/versions/node/v22.23.1/bin:$PATH"
cd packages/client/ui-qa-pipeline && pnpm exec tsc -b && pnpm exec tsdown
cd ../../qa/qa-pipeline-api && pnpm exec tsdown
```

## 挂载

`packages/bundle/web-app/cordis.patch.yml`：
- `ui-qa-pipeline`（client tab + header 按钮）
- `qa-pipeline-api`（config.dataDir）

**当前运行的 dsh web（~/.dsh/profiles/web）用的是已安装包，不是 monorepo**。要在界面里看到，需要：
1. 构建 web bundle（含这两个包）；
2. 安装/链接进 web profile；
3. 重启 `dsh web`。

然后：右侧栏引导页点「QA 流水线」卡片，或会话头部点「QA 流水线」按钮打开面板。
