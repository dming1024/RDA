# RDA R Runtime

固定 base 镜像 `rocker/r-ver:4.5.3`（与宿主 R 4.5.3 一致）。M0 仅安装 `renv`，
**尚未锁定分析包**——`renv.lock` 将在 M1 随实际分析依赖生成。

构建并记录镜像 Id（可复现证据）：

```bash
docker build -t rda-runtime:0.1.0 runtime/
docker inspect --format '{{.Id}}' rda-runtime:0.1.0 > runtime/IMAGE.digest
```

## 构建状态（本环境实测，2026-11-30）

- **阻塞**：本环境无法访问 Docker Hub，`docker build` 在拉取 base 镜像阶段失败：
  `dial tcp 31.13.73.9:443: i/o timeout`（`registry-1.docker.io`）。
- 因此**未生成** `runtime/IMAGE.digest`，M0 验收项「R 运行时可构建」在本环境**未通过**。
- 处理：具备网络（或配置镜像加速）的环境中执行上面的构建命令，生成并提交 `IMAGE.digest`。

> 诚实边界：
> 1. 未生成 `renv.lock` 前，**不得声称分析环境完全可复现**。
> 2. 未成功构建并记录镜像 Id 前，**不得声称「R 运行时可构建」验收通过**。
