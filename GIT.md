# Git 状态（2026-11-24）

这个文件记的是**本地仓库和远程现在的真实状态**，改过 git 相关的东西就顺手更新它（日期、HEAD、暂存区）。

## 一句话

本地 HEAD 停在 `37fd831`，跟远程一致；有三处改动**已暂存、未提交**。远程仓库已归档，只读，**推不上去**，所以这些改动暂时只在本机，下次想要推送得先去 GitHub 取消归档。

## 本地

| 项 | 值 |
| --- | --- |
| 路径 | `/root/workspace/qqbot`（机器人唯一的本地目录） |
| 分支 | `main`，跟踪 `origin/main` |
| HEAD | `37fd831` 停用归档：打 v1-final 标签，记录复活步骤 |
| 标签 | `v1-final`（annotated 标签对象 `fbc3a66`，指向提交 `79e1505`） |

注：`v1-final` 打在 `79e1505`，`37fd831` 是它之后那个收尾提交。

## 远程

| 项 | 值 |
| --- | --- |
| 地址 | `git@github.com:olysad/olysad-qqbot.git`（私有） |
| `origin/main` | `37fd831802e4bf6f22041190c86b03494f66c0ea` |
| 状态 | **已归档（Archived），只读** |

`git push` 会被 GitHub 直接拒掉：

```text
ERROR: This repository was archived so it is read-only.
```

想恢复推送：GitHub 仓库页 Settings → 最下方 Danger Zone → **Unarchive this repository**，然后回来重跑提交。

## 暂存区（`git diff --cached` 三处，共 +13 −2）

| 文件 | 改了什么 |
| --- | --- |
| `.gitignore` | 末尾加 `# 归档（含 QQ 登录态与真实密钥，绝不上传）` 和 `/archive/` |
| `DEPLOY.md` | 目录树补 `archive/` 一行；「代码版本管理」一句说明归档已并入、不上传 |
| `HISTORY.md` | 追加时间线「2026-11-24 14:00 · 归档并进仓库，撤销两个文件夹」 |

`DEPLOY.md`、`HISTORY.md` 是 `publish.sh` 从同名 `.full.md` 脱敏生成的，源文件和它们同步；`.full.md` 和 `.env.local` 不进仓库。

## 归档进仓库之后

- 原来的独立目录 `qqbot-archive/` 已并进 `qqbot/archive/`，仓库外不再有第二个项目目录。
- 整个 `archive/` 被 `.gitignore` 的 `/archive/` 挡住，**一个字节都不上传**；远程保持归档状态，不受影响。
- `git ls-files archive/` 输出为空，说明归档确实没被跟踪。
- 目录里有什么、怎么铺回 `/opt/qqbot`、`/opt/napcat`，见 `archive/README.md` 和 `archive/restore.sh`。

## 之前那次失败的提交

2026-11-24 14:00 左右跑过一次 `publish.sh`，本地生成了提交 `d2f67c9`，推送时被远程只读拒掉。随后按用户要求 `git reset --soft HEAD~1` 撤销：**提交没了，改动原样留在暂存区**，就是上面那三处。远程自始至终没收到这次提交。

## 日常操作

```bash
cd /root/workspace/qqbot

git status                      # 看暂存区
git diff --cached               # 看这次要提交什么

# 文档改动走 publish.sh：脱敏 → 查残留 → add/commit/push
./publish.sh "这次改了什么"

# 只提交不推送（远程还归档着的时候）
git commit -m "说明"
```

- 远程恢复可写之前，`publish.sh` 会卡在 `git push` 那一步；提交本身会成功，失败信息就是上面那句。
- 推送失败后要重试，直接 `git push` 即可，不用重新提交。

## 禁止事项

- 不把 `archive/`、`*.full.md`、`.env`、`.env.local`、`dsh_ecs`、`memory/` 提交进仓库。
- 不 `git push --force`，即使远程恢复可写也一样。
- 不主动动远程的归档设置，要取消归档由用户决定。
