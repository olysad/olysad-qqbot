# Git 状态（2026-11-25）

这个文件记的是**本地仓库和远程现在的真实状态**，改过 git 相关的东西就顺手更新它（日期、HEAD、暂存区）。

## 一句话

本地与远程**已同步**，工作区干净。远程仓库已于 2026-11-25 解封（取消归档），恢复正常推送。

## 本地

| 项 | 值 |
| --- | --- |
| 路径 | `/root/workspace/olysad/qqbot` |
| 分支 | `main`，跟踪 `origin/main` |
| HEAD | `ffb3d13` 删除 archive，放弃复活；文档同步为「已彻底删除」 |
| 与远程 | 一致（`git push` 正常） |
| 标签 | `v1-final`（annotated 标签对象 `fbc3a66`，指向提交 `79e1505`） |

## 远程

| 项 | 值 |
| --- | --- |
| 地址 | `git@github.com:olysad/olysad-qqbot.git`（私有） |
| `origin/main` | `37fd831802e4bf6f22041190c86b03494f66c0ea` |
| 状态 | **正常，可推送**（2026-11-25 由用户解封） |

2026-11-24 曾因仓库归档被拒（`This repository was archived so it is read-only`），2026-11-25 用户解封后恢复正常。

## 近期提交改了什么

| 文件 | 改动 |
| --- | --- |
| `DEPLOY.md` / `DEPLOY.full.md` | 状态改为「已停用并彻底删除」；目录树去掉 `archive/` 一行 |
| `HISTORY.md` / `HISTORY.full.md` | 追加时间线「2026-11-25 · 删除 archive，放弃复活」 |
| `.gitignore` | 之前暂存的 `/archive/` 那行（目录已删，留着无害） |
| `GIT.md` | 本文件 |

## archive 已删除（2026-11-25）

- 删掉 `archive/` 整个目录：`napcat-data.tar.gz`（180M，含 QQ 登录态）、`napcat-inspect.json`、`qqbot-code.tar.gz`、`restore.sh`、`README.md`。
- 项目体积 **181M → 1.4M**。
- **不可复活**：登录态数据是唯一的复活材料，删掉即作废。代码仍在 git（`v1-final`）和工作区文件里。
- 服务器上的 `/opt/napcat`、`/opt/qqbot` 早在 2026-11-24 就随服务器清理删除了，两边都没有残留。

## 之前那次失败的提交

2026-11-24 14:00 左右跑过一次 `publish.sh`，本地生成了提交 `d2f67c9`，推送时被远程只读拒掉。随后 `git reset --soft HEAD~1` 撤销：提交没了，改动留在暂存区。远程自始至终没收到这次提交。这些改动已于 2026-11-25 随 `ffb3d13` 一起提交。

## 日常操作

```bash
cd /root/workspace/olysad/qqbot

git status                      # 看暂存区
git diff --cached               # 看这次要提交什么

# 只提交不推送（远程还归档着的时候）
git commit -am "说明"

# 远程恢复可写之后
git push origin main
```

## 禁止事项

- 不把 `*.full.md`、`.env`、`.env.local`、`dsh_ecs`、`memory/` 提交进仓库。
- 不 `git push --force`，即使远程恢复可写也一样。
- 不主动动远程的归档设置，要取消归档由用户决定。
