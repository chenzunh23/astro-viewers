# CELLECT Viewer

一套入口，四种工作方式：Astro Viewer 比较多个模型的科学图像和 mask；1017 Label Viewer 检查 Zarr 训练标签；CELLECT Browser 做交互推理和结果筛选；Native SAM Lab 检查原生 SAM 的多个候选。浏览已有 Astro 结果不需要 GPU，也不重新计算推理。

## 从已有 e21 结果开始

```bash
cd /home/czh23/CELLECT
viewer/bin/viewer doctor
STATUS=/home/czh23/analysis/2026-12/2026-12-08/astro_viewer_1207/all_tiles_all_bands.json
viewer/bin/viewer astro 8779 "$STATUS"
```

浏览器打开 `http://127.0.0.1:8779`（远程机器请转发端口）。原有的 8778 不用停。在拉伸设置旁勾选反色，只反转科学图，不改原始 FITS、mask、标记或检测结果；主图联动时同步，各候选特写可分别切换。

自行评测时，先用 `compare --inventory` 核对；`--checkpoint '标签=/绝对路径/epoch_0021.pt'` 可以重复传入。不传 `--tile`、`--band` 即选择该集合的全部小块和波段。完整命令见 [Astro 使用说明](astro/README.md)。如需一个**新的、独立的**结果集，请指定 `ASTRO_VIEWER_PRODUCT=/data/czh23/viewer/astro/实验名`，把 `--status-file` 也设在数据盘。已有 e21 结果使用原 catalog 和原路径，切勿为了浏览而重算。

## 其他工具

```bash
viewer/bin/viewer label  -- --root /path/to/training.zarr --port 8086
viewer/bin/viewer cellect -- --port 8788
viewer/bin/viewer native -- --port 8820 --device cuda:0
viewer/bin/viewer portal -- --port 8800
```

命令行选项用 `viewer/bin/viewer native -- --help` 等查询。旧入口保留为兼容链接；原生 SAM 和 CELLECT 共用渲染、数据适配和解码辅助代码，不需要复制模型权重。参见 [Legacy 说明](legacy/README.md)。

## 环境、版本和存储

- Opus 直接使用已有的 `cellect` Python 环境；可用 `VIEWER_PYTHON` 和 `CELLECT_ROOT` 覆盖。统一 Python 依赖见 [requirements.txt](requirements.txt)，本机测试版本见 [constraints-opus.txt](constraints-opus.txt)。GPU 推理还需匹配的 PyTorch/CUDA 和 CELLECT 模型代码。Astro 附带预构建网页，使用时无需 npm；重建才需要 [npm lockfile](astro/frontend/package-lock.json)。可选 mock 专用依赖见 Astro 说明。
- 运行数据与代码分开。`VIEWER_DATA_ROOT` 默认 `/data/czh23/viewer`，统一入口的新控制台日志在其 `logs/`，旧的封存日志在 `history/debug_logs/`。迁移记录为该根目录下的 `migration.jsonl` 和 `history_migration.jsonl`。checkpoint、训练输入、评测产品不进这个 Git 仓库。
- 本仓库作为 CELLECT 的 `viewer` submodule 固定到提交。Opus 本地 Git 源为 `/data/czh23/viewer/git/viewer.git`。新检出 CELLECT 后执行 `git -c protocol.file.allow=always submodule update --init viewer`。其他主机若未挂载同一路径，须先配置可读的仓库镜像。
- 标签 `viewer-2026.12.08` 固定本版。前端、后端和科学图像 scaling 的来源见 [RELEASE.json](astro/RELEASE.json)。历史 catalog、状态文件及活跃训练路径不随源码更新。
