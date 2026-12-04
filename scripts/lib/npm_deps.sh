#!/usr/bin/env bash
# ============================================================
# 前端 npm 依赖安装判定（被 scripts/build_frontend.sh 与 setup.sh 共用）
#
# 为什么需要这一层：原实现只看 node_modules 目录是否存在，
# 一旦存在就再也不重装。改了 package.json / package-lock.json
# 之后，部署机上跑的还是旧依赖树，构建产物可能与源码不匹配。
#
# 判定策略：
#   - 无 node_modules                      → 需安装
#   - 无锁文件                             → 无法判断，保持旧行为跳过
#   - 有锁文件但无安装戳记                 → 需安装
#   - 戳记与当前锁文件哈希一致             → 跳过
#   - 戳记不一致（依赖变更过）             → 需安装
# ============================================================

NPM_DEPS_STAMP=".npm-lock-hash"

# 输出锁文件哈希；无锁文件或算不出时输出空串
npm_deps_lock_hash() {
  local dir="$1"
  local lock="$dir/package-lock.json"
  [ -f "$lock" ] || return 0
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum "$lock" | awk '{print $1}'
  elif command -v shasum >/dev/null 2>&1; then
    shasum -a 256 "$lock" | awk '{print $1}'
  elif command -v md5sum >/dev/null 2>&1; then
    md5sum "$lock" | awk '{print $1}'
  else
    # 没有任何哈希工具时退化为文件大小+"最后修改时间"，虽不严谨但足以发现变更
    wc -c < "$lock" | tr -d ' '
  fi
}

# 返回 0 表示需要安装依赖，1 表示可跳过
npm_deps_needs_install() {
  local dir="$1"

  # 1) 从未安装
  [ -d "$dir/node_modules" ] || return 0

  # 2) 无锁文件：无从判断，沿用"存在即跳过"，避免每次构建都重装
  local hash
  hash="$(npm_deps_lock_hash "$dir")"
  [ -n "$hash" ] || return 1

  # 3) 有锁文件但没装过记录（旧仓库 / 手工放入的 node_modules）
  local stamp="$dir/node_modules/$NPM_DEPS_STAMP"
  [ -f "$stamp" ] || return 0

  # 4) 锁文件哈希变了 → 依赖有变更
  local recorded
  recorded="$(cat "$stamp" 2>/dev/null | tr -d '[:space:]')"
  [ "$recorded" = "$hash" ] && return 1 || return 0
}

# 安装成功后写入戳记，供下次比较
npm_deps_write_stamp() {
  local dir="$1"
  local hash
  hash="$(npm_deps_lock_hash "$dir")"
  [ -n "$hash" ] || return 0
  printf '%s\n' "$hash" > "$dir/node_modules/$NPM_DEPS_STAMP"
}
