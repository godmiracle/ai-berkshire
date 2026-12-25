# 本机批量更新投资研究（Codex CLI）

本工具默认只预览，不消耗模型额度、不运行网络请求、不修改报告。仅扫描 `localReports/<目录>/*.md` 有限标题/明确代码字段，不读报告正文取代码。采用括号中的真实证券代码，合并同一代码和明确的 A/H 双上市，ETF 不把跟踪指数当成另一个标的。不确定的代码列为 REVIEW；请显式确认代码，勿猜测市场。美股请写 `AAPL.US`（或报告标题明确 NYSE/NASDAQ 等），港股写 `00700.HK`。现有目录别名不改。

从仓库根目录运行：

```bash
# 免费预览，检查队列、歧义和ETF；不调用Codex
python3 scripts/batch-investment-research.py
# 可选，仅预览明确标的，未找到目录的明确代码单独列入
python3 scripts/batch-investment-research.py --codes 600000.SH 00700.HK AAPL.US

# 明确开始，先执行第一项；完整队列写入本地状态
python3 scripts/batch-investment-research.py --run --limit 1
# 检查第一份实际报告、数据核验状态、模型用量后再继续
python3 scripts/batch-investment-research.py --run --resume <运行ID>
# 可在任何续跑中再次限量，或者显式重试失败/需审核/超时的标的
python3 scripts/batch-investment-research.py --run --resume <运行ID> --limit 2
python3 scripts/batch-investment-research.py --run --resume <运行ID> --retry
# 一次执行所有可确认标的（会消耗额度）
python3 scripts/batch-investment-research.py --run
# 单项超时默认30分钟，可指定秒数
python3 scripts/batch-investment-research.py --run --timeout 2400
```

每次只运行一个独立的 `codex exec` 会话，使用现有已登录账户、workspace-write 沙盒、never审批（不使用绕过沙盒选项）、实时网页搜索及关闭历史记忆读取。不自动下单、发布、提交、推送或刷新公开索引。CLI 可联网获取研究所需公开数据；真正执行才会调用服务和消耗额度，本地输出目录并非隐私隔离，也不代表研究输入不会被模型服务处理。仅适用用户已授权的本机研究。

执行指令调用当前仓库 `$investment-research` 完整研究流程及本地基线，ETF 改用基金/指数/持仓/费率/流动性/跟踪分析，企业自由现金流等非适用指标不伪造。结果只能写入对应的 `localReports/<目录>/<证券代码>-research-YYYYMMDD.md`；已有同日文件自动选独立 batch 后缀，绝不覆盖。双上市一个报告内比较。

每个任务的完成要求：CLI 退出成功、结构化最终状态精确匹配、新目标文件存在且非空、抽检工具 PASS 的实际 JSON 判决（正数通过项、无警告/失败/待补证）。这些是程序和研究代理输出核验，**并非独立人工核实或投资建议准确性担保**；不足列为 needs_review，勿把生成完成当作数据真实。检查实际报告和来源后再作投资判断。

运行ID及私有manifest在 `localReports/.batch-research/<运行ID>.json`，精简状态/可获取的token usage在同名 `.jsonl`。目录700、文件600，被Git忽略；不记录原始CLI消息、报告内容、凭据或完整 stderr。成功标的续跑跳过；失败默认跳过，`--retry` 显式重试且分配新文件，不覆盖残留。账号/认证/额度类阻塞或连续两次普通CLI失败会停止剩余队列。Ctrl-C/SIGTERM停止当前进程组，其他待办保留；若强制杀死程序遗留 `run.lock`，确认没有运行中进程后才人工删除该空锁目录，之后续跑。不要删除其他运行信息或用户报告。

本地离线验证：`python3 -B tests/test_batch_investment_research.py -v` 使用合成报告和 fake CLI，不调用模型或读取真实报告。
