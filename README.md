# 新闻杂志 · News Magazine

每天 09:00 自动更新的中文新闻杂志站点。单文件静态站，杂志版式，无框架痕迹。

> 📅 更新看板
>
> | 任务 | 时间 | 状态 |
> |---|---|---|
> | 新闻收集 → 翻译 → 分类 → 配图 → 分析 → 构建 | 每天 09:00（UTC+8） | ✅ 自动运行（Windows 任务计划 `NewsDailyPipeline`） |
> | 推送到 GitHub Pages | 构建完成后 | ✅ 自动推送 |
>
> 任务看板：https://github.com/users/craeatZeven/projects/1

- 在线访问：https://craeatZeven.github.io/news-magazine/
- 地图版：https://craeatZeven.github.io/news-magazine/map.html

## 内容

- 7 天新闻窗口，15 个领域（AI、国际形势、金融、国内民生、国防军工、能源材料、医疗健康等）
- 英文源标题/摘要自动翻译为中文，来源名保留原文
- 每日封面由 Gemini 生成，专家分析由 DeepSeek 生成
- 世界地图事件分布、冲突热点、全球行情

## 自动更新

Windows 任务计划 `NewsDailyPipeline` 每天 09:00（UTC+8）运行：

```
wscript.exe D:\dsh\run-hidden.vbs D:\Library\News\run_daily.cmd
```

管线：收集 → 翻译 → 分类 → 配图 → 分析 → 行情 → 构建 → 校验 → 同步本仓库并推送 GitHub Pages。校验不通过时跳过发布，保留上一个好版本。

来源包括：人民日报、参考消息、新闻联播、央视、澎湃、财新、财联社、第一财经、南方周末、观察者网、BBC、卫报、纽约时报、路透、美联社、联合早报等 60+ 源。

## 本地运行

管线源码和入口都在上游目录 `D:\Library\News`（本仓库只放构建产物）：

```bat
D:\Library\News\run_daily.cmd
```

只做发布、不重跑采集与构建：

```bat
D:\Library\News\publish_site.cmd
```

`publish_site.cmd` 把 `D:\Library\News\output\` 里的 `index.html`、`weekly.html`、`README.md`、`来源.md`、`assets/`、`data/news.json`、`audio/` 同步到本仓库，然后 `git add -A` + commit + push，GitHub Pages 随即生效。
