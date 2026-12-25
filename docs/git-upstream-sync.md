# 一键同步上游（自己的 fork）

从 `godmiracle/ai-berkshire` 下载自己的 fork，原作者仓库为 upstream。
同步使用 merge，保留双方提交，不 rebase/force-push，不自动提交个人报告。

```bash
# 已经在本仓库根目录，检查远程地址
git remote -v
# 确认后如尚无 upstream，仅首次添加：
git remote add upstream https://github.com/xbtlin/ai-berkshire.git

# 日常一键更新（默认不 push）
./scripts/sync-upstream.sh
```

`origin` 是自己的**公开** fork，`upstream` 是原作者。`localReports/` 是个人研究、草稿、底稿和非明确公开定稿的默认输出目录，**不是隐私隔离**。已提交到公开 fork 的内容能被公众访问。只在确认公开风险并明确授权指定报告时才同步自己 fork 的报告；不向原作者仓库推送，不自动提交/上传任何研究报告、持仓、凭据或素材。只有明确准备公开发布的指定最终报告才写入 `reports/`。公开索引只维护 `reports/`，不能包含 `localReports/`。

## 安全选项

```bash
./scripts/sync-upstream.sh --fetch-only       # 查看上游引用变化，工作区不动
./scripts/sync-upstream.sh --backup-dir /Volumes/T7/Backups/ai-berkshire  # 可选，仓库外本机 bundle
./scripts/sync-upstream.sh --push             # 仅已提交且安全的本地 main 推至 origin
./scripts/sync-upstream.sh --push --install-skills   # 同步、备份并更新技能，再推送
./scripts/sync-upstream.sh --install-skills --skill-backup-dir /Volumes/T7/Backups/CodexSkills
```

也可通过 `SYNC_BACKUP_DIR` 指定仓库外恢复目录，通过 `UPSTREAM_REMOTE` / `UPSTREAM_BRANCH` 覆盖上游远程及分支；仍只能从 fork 的 `main` 执行。默认先确认 origin 与 upstream 区分、当前 main 并无进行中的 merge/rebase/cherry-pick/冲突。不会自动强推、修改遥控配置或发布报告。远端分支引用若不能安全快进，停止而不是强制重写。

一次正常的合并流程：

1. Fetch 上游指定 ref。若已包含该提交，无需 merge、stash 或新的恢复引用，重复运行无多余提交。
2. 如确有新提交，先建立本机专属恢复 ref；上游历史如触及 `localReports/` 或新增/修改 Actions 工作流，停止等待核对（fork 的 Actions 仅手动）。否则临时 stash 未提交的修改（含 staged、unstaged、untracked），用新 stash 的精确 OID 另建恢复 ref，保留用户原有 stash。忽略文件维持原样且 merge 禁止覆盖忽略文件；不批量添加报告。
3. 可选 `--backup-dir` 在仓库外生成权限私有、可 `git bundle verify` 的本机包（可能含该仓库全部历史和临时变更，**勿上传/分享**）。本机恢复 refs 总是保留，bundle 是额外备份，不自动清理。
4. Merge 上游，成功后对精确 stash OID 执行 `git stash apply --index`，还原原始暂存区和工作区。只在完全成功后移除本次同 OID 对应的 stash 项，专属恢复 ref 仍保留，不动旧 stash。
5. 若新增/改动 Skill 缺 fork 输出约定或生成产物，保留合并结果并停止，人工审阅其实际输出语义及生成器后再运行本地生成/检查（不自动执行上游更新的程序）。原有工作流和公开案例保留。仅授权公开报告时才更新公开索引。
6. 默认不 push；显式 `--push` 也只推 HEAD 已提交的 main（绝不是 staged/untracked 或 stash/backup refs），要求 origin/main 是其祖先且无冲突。待推送历史哪怕在后续提交中已撤销，只要涉及新 `localReports/` 就拒绝，避免把个人内容泄露到公开历史。若确需同步指定个人报告，另行审核内容与公开风险、独立确认后操作。不要使用 `git push --mirror`。

## 本机 Codex Skills

默认同步不会修改全局技能。显式 `--install-skills` 在合并及输出规则校验成功后，检查已跟踪的生成产物，更新 `${CODEX_HOME:-$HOME/.codex}/skills`，然后才执行可选 push。上游改变安装器/生成器或同步脚本历史时，先停止人工审阅；不会执行刚获取的未知程序。禁止与 `--fetch-only` 同用。也可单独运行：

```bash
./scripts/install-codex-skills.sh
./scripts/install-codex-skills.sh --backup-dir /Volumes/T7/Backups/CodexSkills
```

仅复制本仓库合法同名技能包；不会触碰其他技能、全局配置、研究脚本或报告，也不会 chmod 工具。默认备份目录为 `CODEX_HOME/skill-backups/`（未设置 CODEX_HOME 时为 `~/.codex/skill-backups/`）；可用 `CODEX_SKILL_BACKUP_DIR` 或独立参数改变，绝不能放在仓库或 skills 内。被替换的原包及文件 SHA256、权限、目录结构写入私有批次备份，新增包单独列出。相同内容及权限跳过。普通失败回滚，安装失败不 push；若进程被强制中断，保留锁/暂存目录和备份，人工确认后恢复，不自动删除旧包。仅恢复备份中指定同名目录（根据 manifest 核对），不要覆盖其他技能。重新启动 Codex 生效。

## 遇到冲突时

脚本会打印合并前 HEAD 的恢复 ref（`refs/backup/sync-upstream/<批次>/main`）以及本次专属 stash OID/ref。**不用猜测 stash@{0}，不要使用 reset --hard。**

- 合并冲突：先解决并提交合并，或者 `git merge --abort`。确认工作区不存在已部分恢复的改动后，用脚本打印的精确 OID 执行 `git stash apply --index <OID>`。不自动 pop。
- 合并成功但恢复有冲突：原 stash、恢复 ref、冲突现场均保留；不要重复 apply，先处理当前冲突或在新的安全工作区中依据恢复引用恢复。脚本退出非0，绝不 push。
- `git for-each-ref refs/backup/sync-upstream/` 查看本机恢复 refs；备份和旧 stash 由用户确认无须保留后单独清理。

## 本地验证（不连接真实 GitHub）

```bash
bash -n scripts/sync-upstream.sh
python3 -B tests/test_sync_upstream.py -v
python3 -B tests/test_install_codex_skills.py -v
python3 scripts/sync-codex-skills.py --check
python3 scripts/sync-codex-prompts.py --check
```

测试只创建合成临时 git 仓库与本机 bare remote，验证清洁/dirty/冲突/已存在 stash/重复执行/选择性推送等路径；不运行真实仓库同步、研究模型、联网取数或用户报告。检查公开索引应只在有明确公开发布的情况下执行；不要为了通过检查修改旧报告或将个人报告纳入公开索引。
