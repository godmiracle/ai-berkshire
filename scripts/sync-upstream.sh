#!/usr/bin/env bash
set -Eeuo pipefail

# 同步本地 fork：保留历史、工作区、已有 stash 默认无远端写入。
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
cd "$ROOT"
umask 077

die() { printf '错误：%s\n' "$*" >&2; exit 1; }
info() { printf '%s\n' "$*"; }
usage() {
  cat <<'USAGE'
使用：./scripts/sync-upstream.sh [--fetch-only | --push] [--backup-dir PATH] [--install-skills] [--skill-backup-dir PATH]
默认 fetch + merge upstream/main，保护本地变更，不 push。
--fetch-only：仅更新远程跟踪引用，不动工作区。
--push：成功且无冲突后，仅推送当前已提交的 main 历史至自己的 origin；
        拒绝将新 localReports 历史推到公开 origin，不提交未提交文件。
--install-skills：同步成功且校验通过后更新本机 Codex Skills（先备份，后推送）。
--skill-backup-dir PATH：技能私有备份目录，与 Git bundle 分开。
--backup-dir PATH：额外生成仅本机、权限私有的恢复 bundle（目录须在仓库外）。
USAGE
}

push=false; fetch_only=false; install_skills=false; skill_backup_dir=""; backup_dir="${SYNC_BACKUP_DIR:-}"
while (($#)); do
  case "$1" in
    --push) push=true; shift ;;
    --install-skills) install_skills=true; shift ;;
    --skill-backup-dir) (($# >= 2)) || die "--skill-backup-dir requires a directory"; skill_backup_dir="$2"; shift 2 ;;
    --fetch-only) fetch_only=true; shift ;;
    --backup-dir) (($# >= 2)) || die '--backup-dir 需要目录'; backup_dir="$2"; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    *) die "未知参数：$1" ;;
  esac
done
[[ "$push" == false || "$fetch_only" == false ]] || die '--push 与 --fetch-only 不能同时使用。'
[[ "$install_skills" == false || "$fetch_only" == false ]] || die '--install-skills cannot be combined with --fetch-only'
[[ -z "$skill_backup_dir" || "$install_skills" == true ]] || die '--skill-backup-dir requires --install-skills'
installer_paths=(scripts/install-codex-skills.sh scripts/install-codex-skills.py scripts/sync-codex-skills.py scripts/sync-codex-prompts.py scripts/sync-upstream.sh)
if [[ "$install_skills" == true ]]; then
  git diff --quiet HEAD -- "${installer_paths[@]}" || die 'Local installer or generator modified; review before running.'
  for file in "${installer_paths[@]}"; do
    git ls-files --error-unmatch "$file" >/dev/null 2>&1 || die "Installer file not tracked: $file"
    [[ -f "$file" && ! -L "$file" ]] || die "Installer file is not ordinary: $file"
  done
fi
if [[ -n "$backup_dir" ]]; then
  backup_dir="$(python3 -c 'import pathlib,sys; print(pathlib.Path(sys.argv[1]).expanduser().resolve())' "$backup_dir")"
  [[ "$backup_dir" != "$ROOT" && "$backup_dir" != "$ROOT/"* ]] || die '备份目录必须在仓库外。'
fi
upstream_remote="${UPSTREAM_REMOTE:-upstream}"
upstream_branch="${UPSTREAM_BRANCH:-main}"
[[ "$upstream_remote" =~ ^[a-zA-Z0-9._-]+$ && "$upstream_remote" != -* && "$upstream_remote" != origin ]] || die '上游 remote 必须与 origin 区分。'
git check-ref-format --branch "$upstream_branch" >/dev/null || die '无效的上游分支。'
current_branch="$(git branch --show-current)"
[[ "$current_branch" == main ]] || die '请在自己的 main 分支运行；不会改写其他分支。'
[[ "$(git rev-parse --show-toplevel)" == "$ROOT" ]] || die '脚本必须属于当前仓库。'
origin_url="$(git remote get-url origin)" || die '缺少 origin。'
upstream_url="$(git remote get-url "$upstream_remote")" || die "缺少上游 remote ${upstream_remote}。"
origin_push="$(git remote get-url --push origin)" || die 'origin 无推送地址。'
normalize_url() { printf '%s' "$1" | sed -E 's#^https?://github\.com/##;s#^git@github\.com:##;s#^ssh://git@github\.com/##;s#\.git/?$##;s#/$##'; }
[[ "$(normalize_url "$origin_url")" != "$(normalize_url "$upstream_url")" ]] || die 'origin 与 upstream 指向同一仓库，拒绝操作。'
[[ "$(normalize_url "$origin_push")" != "$(normalize_url "$upstream_url")" ]] || die 'origin 的 push 地址与 upstream 相同，拒绝操作。'
if [[ "$push" == true ]]; then
  [[ "$(normalize_url "$origin_url")" == "$(normalize_url "$origin_push")" ]] || die 'origin fetch/push 地址不一致，需先人工核对。'
fi
for state in MERGE_HEAD CHERRY_PICK_HEAD REVERT_HEAD rebase-merge rebase-apply sequencer; do
  [[ ! -e "$(git rev-parse --git-path "$state")" ]] || die "检测到未完成 Git 操作：${state}，请先解决。"
done
[[ -z "$(git diff --name-only --diff-filter=U)" ]] || die '当前有未解决冲突。'

incoming="refs/remotes/$upstream_remote/$upstream_branch"
info "获取 $upstream_remote/${upstream_branch}（不修改工作区）……"
git fetch --no-tags "$upstream_remote" "refs/heads/$upstream_branch:$incoming"
git show-ref --verify --quiet "$incoming" || die '未找到对应上游分支。'
if [[ "$fetch_only" == true ]]; then info '仅 fetch 完成，工作区未变。'; exit 0; fi

# Refuse unexpected upstream creation or changes to this fork's personal path,
# even if an intermediate upstream commit later reverts it.
base="$(git merge-base HEAD "$incoming")" || die '上游与当前分支无共同祖先。'
if [[ -n "$(git rev-list --max-count=1 "$base..$incoming" -- localReports)" ]]; then
  die '上游历史触及 localReports，已在合并前停止；请先手工核对个人目录边界。'
fi
if ! git merge-base --is-ancestor "$incoming" HEAD; then
  if ! git diff --quiet "$base" "$incoming" -- .github/workflows; then
    die '上游修改工作流，须人工审阅确保本 fork 仍仅手动 Actions；未合并。'
  fi
  if [[ -n "$(git rev-list --max-count=1 "$base..$incoming" -- "${installer_paths[@]}")" ]]; then
    die 'Incoming installer or generator history changed; manual review required before merge/install.'
  fi
  stamp="$(date -u +%Y%m%dT%H%M%SZ)-$$"
  backup_ref="refs/backup/sync-upstream/$stamp/main"
  stash_backup="refs/backup/sync-upstream/$stamp/stash"
  git update-ref "$backup_ref" HEAD
  info "合并前恢复引用：$backup_ref"
  stash_oid=""; restored=false
  on_exit() {
    local rc=$?
    trap - EXIT
    if [[ -n "$stash_oid" && "$restored" == false ]]; then
      ((rc != 0)) || rc=1
      printf '\n本地改动仍安全保留：%s（%s）。\n' "$stash_backup" "$stash_oid" >&2
      printf '先完成冲突合并或 git merge --abort；检查当前状态后，执行 git stash apply --index %s（不要自动 pop）。\n' "$stash_oid" >&2
    fi
    exit "$rc"
  }
  trap on_exit EXIT
  if [[ -n "$(git status --porcelain=v1 --untracked-files=all)" ]]; then
    old_stash="$(git rev-parse -q --verify refs/stash || true)"
    info '暂存本地已跟踪/未跟踪改动（仅本机，不提交或推送）……'
    if ! git -c core.hooksPath=/dev/null stash push --include-untracked --message "sync-upstream $stamp"; then
      possible_stash="$(git rev-parse -q --verify refs/stash || true)"
      if [[ -n "$possible_stash" && "$possible_stash" != "$old_stash" ]]; then
        stash_oid="$possible_stash"
        git update-ref "$stash_backup" "$stash_oid"
      fi
      die '暂存未能完成，已停止；检查当前工作区和恢复引用，未合并。'
    fi
    stash_oid="$(git rev-parse -q --verify refs/stash || true)"
    [[ -n "$stash_oid" && "$stash_oid" != "$old_stash" ]] || die '未创建新的专属 stash，拒绝继续。'
    git update-ref "$stash_backup" "$stash_oid"
    [[ -z "$(git status --porcelain=v1 --untracked-files=all)" ]] || die '工作区仍不干净，已停止。'
  fi
  if [[ -n "$backup_dir" ]]; then
    mkdir -p "$backup_dir"
    backup_dir="$(cd "$backup_dir" && pwd -P)"
    [[ "$backup_dir" != "$ROOT" && "$backup_dir" != "$ROOT/"* ]] || die '备份目录必须在仓库外。'
    backup_file="$(mktemp -d "$backup_dir/sync-upstream-$stamp.XXXXXX")/recovery.bundle"
    if [[ -n "$stash_oid" ]]; then
      git bundle create "$backup_file" "$backup_ref" "$stash_backup"
    else
      git bundle create "$backup_file" "$backup_ref"
    fi
    git bundle verify "$backup_file" >/dev/null
    info "本机私有恢复 bundle：${backup_file}（含既有提交和暂存改动，请妥善保存，勿上传）"
  fi
  # No reset/rebase, no force, no overwrite of ignored files.
  info "合并 $upstream_remote/$upstream_branch 到 ${current_branch}……"
  if ! git -c core.hooksPath=/dev/null merge --no-edit --no-overwrite-ignore "$incoming"; then
    die '合并停止。保留冲突现场、原HEAD恢复引用及专属stash；未推送。'
  fi
  if [[ -n "$stash_oid" ]]; then
    if ! git stash apply --index "$stash_oid"; then
      die '合并成功，但恢复工作区存在冲突；原stash与恢复引用均保留，勿重复 apply。'
    fi
    restored=true
    # Drop only the exact stash we just restored. The dedicated backup ref remains.
    matching_ref="$(git stash list --format='%gd %H' | awk -v oid="$stash_oid" '$2 == oid { print $1; exit }')"
    if [[ -n "$matching_ref" && "$(git rev-parse "$matching_ref")" == "$stash_oid" ]]; then
      git stash drop "$matching_ref"
    fi
    info '已恢复原有暂存区及工作区改动，独立恢复引用仍保留。'
  fi
  trap - EXIT
  info '合并成功。'
else
  info '当前分支已经包含最新上游提交，无须合并；工作区保持原状。'
fi

# A newly merged upstream skill must carry this fork's output guard before use or push.
# Do not automatically execute an updated generator/installer from upstream.
for source in skills/*.md; do
  [[ -f "$source" ]] || continue
  name="$(basename "$source" .md)"
  if ! grep -qF '本 fork 的输出约定（所有客户端）' "$source" ||
     ! grep -qF 'default personal research and drafts to `localReports/`' "codex-skills/$name/SKILL.md" ||
     ! grep -qF 'Default research output to `localReports/`' "codex-prompts/$name.md"; then
    die "已合并但 Skill ${name} 缺少 fork 输出规则或同步产物；请审阅源文件及生成器后本地重新生成，未推送。"
  fi
done

if [[ "$install_skills" == true ]]; then
  git diff --quiet HEAD -- "${installer_paths[@]}" codex-skills skills || die 'Uncommitted skill or installer changes; review before installing.'
  while IFS= read -r -d '' file; do
    [[ "${file##*/}" == ".DS_Store" && -f "$file" && ! -L "$file" ]] || die 'Untracked skill files; review before installing.'
  done < <(git ls-files -z --others --exclude-standard -- codex-skills skills scripts/install-codex-skills.py)
  args=()
  if [[ -n "$skill_backup_dir" ]]; then args+=(--backup-dir "$skill_backup_dir"); fi
  if ! bash scripts/install-codex-skills.sh ${args[@]+"${args[@]}"}; then
    die 'Skill installation failed; no push performed.'
  fi
fi

if [[ "$push" == true ]]; then
  # Push only the chosen already-committed branch, not stash/backup refs or index/untracked files.
  git fetch --no-tags origin "refs/heads/main:refs/remotes/origin/main"
  git merge-base --is-ancestor refs/remotes/origin/main HEAD || die 'origin/main 有不同历史，禁止 force push；请先人工核对。'
  if [[ -n "$(git rev-list --max-count=1 refs/remotes/origin/main..HEAD -- localReports)" ]]; then
    die '待推送提交历史触及 localReports，公开 fork 可能暴露个人研究；拒绝自动推送。请单独确认指定报告的公开风险。'
  fi
  [[ -z "$(git diff --name-only --diff-filter=U)" ]] || die '有未解决冲突，不推送。'
  info '仅推送当前已提交 main 至自己的 origin，不提交未提交报告。'
  git push origin HEAD:refs/heads/main
else
  info '未推送任何远端。请检查结果后决定是否推送；个人报告不会自动提交。'
fi
