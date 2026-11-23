#!/usr/bin/env bash
# 由 *.full.md 生成脱敏版（去掉 .full），然后提交、推送。
# 用法：./publish.sh "这次改了什么"
#
# 文档拆分后（2026-11-23）要处理多个文件：
#   DEPLOY.full.md    -> DEPLOY.md      主文档
#   HISTORY.full.md   -> HISTORY.md     更新记录
#   COST.full.md      -> COST.md        费用方案
#   INCIDENTS.full.md -> INCIDENTS.md   事故复盘
# 新增文档只要按「名字.full.md」放进来，就会被自动处理。
set -e
cd "$(dirname "$0")"
[ -f .env.local ] || { echo "缺少 .env.local，先把真实值写进去"; exit 1; }
. ./.env.local

SECRET_RE="${SERVER_IP}|${QQ_ID}|${ONEBOT_TOKEN}|${WEBUI_TOKEN}"

shopt -s nullglob
files=( *.full.md )
[ ${#files[@]} -gt 0 ] || { echo "没找到 *.full.md"; exit 1; }

for src in "${files[@]}"; do
  dst="${src%.full.md}.md"
  sed -e "s/${SERVER_IP}/<服务器IP>/g" \
      -e "s/${QQ_ID}/<QQ号>/g" \
      -e "s/${ONEBOT_TOKEN}/<OneBot-Token>/g" \
      -e "s/${WEBUI_TOKEN}/<WebUI-Token>/g" \
      "$src" > "$dst"
  echo "脱敏：$src -> $dst"
done

# 所有生成物一起检查，任何一处残留就整体中止，不提交
if grep -qE "$SECRET_RE" DEPLOY.md HISTORY.md COST.md INCIDENTS.md 2>/dev/null; then
  echo "脱敏后仍有残留，已中止"; exit 1
fi

git add -A
git commit -m "${1:-更新部署文档}" || echo "没有新改动"
git push
