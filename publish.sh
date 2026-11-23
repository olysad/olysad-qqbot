#!/usr/bin/env bash
# 由 DEPLOY.full.md 生成脱敏的 DEPLOY.md，然后提交、推送。
# 用法：./publish.sh "这次改了什么"
set -e
cd "$(dirname "$0")"
[ -f .env.local ] || { echo "缺少 .env.local，先把真实值写进去"; exit 1; }
. ./.env.local
sed -e "s/${SERVER_IP}/<服务器IP>/g" \
    -e "s/${QQ_ID}/<QQ号>/g" \
    -e "s/${ONEBOT_TOKEN}/<OneBot-Token>/g" \
    -e "s/${WEBUI_TOKEN}/<WebUI-Token>/g" \
    DEPLOY.full.md > DEPLOY.md
if grep -qE "${SERVER_IP}|${QQ_ID}|${ONEBOT_TOKEN}|${WEBUI_TOKEN}" DEPLOY.md; then
  echo "脱敏后仍有残留，已中止"; exit 1
fi
git add -A
git commit -m "${1:-更新部署文档}" || echo "没有新改动"
git push
