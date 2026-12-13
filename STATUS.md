# 项目状态 · 新闻杂志 (News Magazine)

> 更新：2026-12-13（已接入 T3 Code 底座；单文件保持 50 行以内）

## 1. 当前目标
维护每日 09:00 自动更新的中文单文件静态新闻杂志站（`index.html`、`weekly.html`、`map.html` 与滚动归档）。

## 2. 已完成与最近基线（基于仓库 Git 提交）
- 2026-12-12：`docs: explain weekly source tracing and the rolling news archive`
- 2026-12-08 至 2026-12-12：每日 `auto publish` 正常运行，当前工作树干净（0 未提交改动）。

## 3. 下一步
- 保持日常 `NewsDailyPipeline` 稳定运行；如需调整版式、栏目、信源或周刊溯源逻辑，先定清改动范围与回滚方案再动手。

## 4. 待拍板 / 卡点
- 对外推送 GitHub Pages / 修改线上自动发布流程前需人确认；页面版式与视觉调整须人眼验收。

## 5. 关键约定 / 踩坑
- 本项目的 `NewsDailyPipeline` 为业务独立任务计划，未受旧 SuperAgent 清理影响。
