# Coranto 发版规范

## 版本与镜像标签

正式 Git tag 采用语义化版本 `vX.Y.Z`，须严格匹配以下正则。

```text
^v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$
```

[CI 工作流](../.github/workflows/ci.yml)发布 `ghcr.io/cosmogao/coranto-backend`（`backend` 与 `worker` 共用）、`ghcr.io/cosmogao/coranto-web`、`ghcr.io/cosmogao/coranto-sandbox` 和可选的 `ghcr.io/cosmogao/coranto-cli-runner`。四个镜像使用相同的标签策略。

| 来源 | 镜像标签 | 构建版本 |
| --- | --- | --- |
| `main` 推送并通过门禁 | `main`、`sha-<7位SHA>` | `main` |
| 正式 tag 推送并通过门禁 | `vX.Y.Z`、`X.Y`、`latest` | `vX.Y.Z` |

`main` 指向最新发布的主干构建，`sha-<7位SHA>` 标识对应主干提交，`X.Y` 和 `latest` 随对应正式版发布更新。正式 tag 与对应镜像按不可变产物管理。生产使用已核验的固定 `vX.Y.Z`，或按各镜像自己的的多架构 index digest 固定引用。`CORANTO_VERSION` 选择镜像标签。使用 digest 时，在 [`docker-compose.yml`](../docker-compose.yml) 中为 `backend`、`worker`、`web`、`sandbox` 及启用的 `cli-runner` 指定 `镜像名:vX.Y.Z@sha256:<index digest>` 形式的完整 `image` 引用。非规范 tag 不发布镜像或 GitHub Release。匹配 `v*` 的非规范 tag 仍可能运行 CI 校验。

## 发布前文档检查

- 按 Keep a Changelog 格式倒序维护 [`CHANGELOG.md`](../CHANGELOG.md)。逐条对照上一正式 tag 到目标提交之间的 `git log` 与已合并 PR。首发时核对从仓库初始提交到目标提交的记录。列入实际变更，并说明首次部署、升级、数据库迁移、密钥保留和回退要求。发布日期、Release 链接及镜像 digest 以核验结果为准。 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)
- 用户可见行为、配置、命令、端口、反代或部署方式变化时，在同一个 PR 中同步更新 [`README.md`](../README.md) 与 [`README.en.md`](../README.en.md)。逐项对照章节、操作顺序、命令和安全边界，按当前源码、[`docker-compose.yml`](../docker-compose.yml)、覆盖文件和 [`.env.example`](../.env.example) 校验示例。命令、示例与截图仅使用测试值，保护真实凭据。
- 从各文档所在目录复核所有相对链接，检查命令参数、路径和接口。复核 PostgreSQL 逻辑和数据卷备份、Redis 持久化卷备份、启用 CLI 时的 `cli_homes` 凭据卷备份，以及应用密钥 `CORANTO_SECRET_KEY` 和 Runner 共享密钥的保管与恢复。后端启动会执行 `alembic upgrade head`，回退前须恢复对应版本的 PostgreSQL、Redis 和应用环境。

## 发版顺序

1. 完成研发与发布文档 PR，执行对应的本地检查。确认 PR 的 `frontend-standard-check`、`backend-ci`、`frontend-ci`、`sandbox-ci`、`cli-runner-ci`、`cli-ci` 和 `docker-check` 全绿。测试审查独立检查实现及文档后 squash 合并。
2. 用 `git fetch origin --prune --tags` 更新引用，以 `git rev-parse origin/main` 取得最终主干的完整 SHA。核对该 SHA 的 `CI` 已通过（含 `publish`），确认目标 tag 匹配正则。将 `tag` 设为待发版本，以 `git tag --list "$tag"` 和 `git ls-remote --refs origin "refs/tags/$tag"` 查重。两条命令均须成功且无输出，并在 GitHub Releases 确认同名版本未被占用。将 `release_commit` 设为核验过的完整 SHA，在该提交创建正式 tag，核对其解引用结果后推送。

   ```bash
   git tag -a "$tag" -m "Coranto $tag" "$release_commit" &&
     test "$(git rev-parse "$tag^{commit}")" = "$release_commit" &&
     git push origin "refs/tags/$tag"
   ```

3. 等待该 tag 触发的 `CI` 全绿，确认七项门禁及 `publish` 均成功。随后独立核验发布产物，记录 GitHub Actions 运行链接和实测结果。
   - 对四个 GHCR 镜像运行 `docker buildx imagetools inspect "$image:$tag"`。核对 `linux/amd64`、`linux/arm64` 的镜像清单，记录四个镜像各自的多架构 index digest 及各平台 manifest digest。确认同一镜像的 `vX.Y.Z`、`X.Y` 和 `latest` 在本次发布时指向同一个 index。
   - 对四个镜像的每个平台，用 `docker buildx imagetools inspect "$image@$platform_digest" --format '{{json .Image}}'` 检查镜像配置中的 `org.opencontainers.image.source`（`https://github.com/CosmoGao/coranto`）、`version`（目标 tag）、`revision`（已核对的完整 SHA）和 `licenses`（`Apache-2.0`）。后三个标签也使用 `org.opencontainers.image.` 前缀。 [Docker 镜像清单检查文档](https://docs.docker.com/reference/cli/docker/buildx/imagetools/inspect/)
   - 在无 GitHub 或 GHCR 登录凭据的环境以匿名方式拉取四个正式镜像。遇到 `401` 或 `403` 时，先核对 GHCR 包的可见性并处理权限，再重新核验。仅成功的匿名拉取可作为公开可达证据。
   - 用 `gh release view "$tag" --json url,tagName,isDraft,isPrerelease` 检查实际 URL、目标 tag、`isDraft=false` 和 `isPrerelease=false`。用已核实的版本变更、合并 PR、四条基于 index digest 的镜像引用以及部署、备份和回退要点完善 Release 正文。
4. 需要将正式 Release 链接、tag 提交 SHA 和四个镜像的 index digest 回写仓库时，在 `main` 上另开纯文档 PR。纯文档修订随主干入库，沿用原正式 tag 及对应的正式镜像。

## 部署交接

Backend/Worker、Web、Sandbox 使用同一正式版本。启用 `cli` profile 时，匹配同版本 CLI Runner，并将 `cli_homes` 凭据卷纳入同一恢复点的加密备份。运行 `docker compose ps sandbox` 核对健康状态，再登录「信息源 → AI 抓取器工作室」验证 Tier 2 可用，使用本地夹具或运维测试源试跑。保留 `sandbox_net`、只读文件系统与资源上限。后端启动时执行数据库迁移。升级前按[更新记录](../CHANGELOG.md)核对起始版本和目标 revision，回退时恢复同一时点的迁移前数据、配置、密钥和固定镜像。

正式发布交付经过核验的镜像和 Release。生产部署与升级由运维流程独立执行，在 [部署说明](../README.md) 所述的环境、备份和回退条件下使用正式镜像引用。
