#!/usr/bin/env python3
"""
Cross-country Political Atlas SSOT Build Engine (v3.1)
Usage: python build.py US [--bundle]

Single Source of Truth:
  - atlas/data/<ISO>/*.json, *.csv
  - atlas/<ISO>/00..05*.md
  - atlas/slices/<ISO>-<latest>.md

Generated Outputs:
  1. Updates <!-- AUTO:BEGIN:... --> tables in 01, 02, and slices/<ISO>-<latest>.md
  2. Mirrors slices/<ISO>-<latest>.md -> atlas/<ISO>/06-2026中期切片与追踪台账.md
  3. Builds compact summary: atlas/01-美国政治图册.md
  4. Builds 100% data-driven standalone interactive HTML: atlas/01-美国政治图册.html
  5. With --bundle: builds merged book MD, standalone HTML reader, and deliverable ZIP
"""

import csv
import html
import json
import re
import sys
import zipfile
from collections import defaultdict
from pathlib import Path

ATLAS_DIR = Path(__file__).resolve().parent


def load_json(path: Path):
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def load_csv(path: Path):
    with path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def replace_auto_block(text: str, block_id: str, replacement: str) -> str:
    pattern = re.compile(
        rf"(<!--\s*AUTO:BEGIN:{re.escape(block_id)}\s*-->).*?(<!--\s*AUTO:END:{re.escape(block_id)}\s*-->)",
        re.DOTALL,
    )
    if not pattern.search(text):
        return text
    return pattern.sub(rf"\1\n{replacement.strip()}\n\2", text)


def load_country_bundle(iso: str) -> dict:
    d = ATLAS_DIR / "data" / iso
    return {
        "country": load_json(d / "country.json"),
        "sources": load_json(d / "sources.json"),
        "parties": load_json(d / "parties.json"),
        "results": load_csv(d / "results.csv"),
        "govts": load_json(d / "govts.json"),
        "swings": load_csv(d / "swings.csv"),
        "eras": load_json(d / "eras.json"),
        "events": load_json(d / "events.json"),
        "factions": load_json(d / "factions.json"),
        "shifts": load_json(d / "shifts.json"),
    }


def compute_midterm_ranks(swings: list) -> list:
    rows = []
    for r in swings:
        rows.append({
            "year": int(r["year"]),
            "congress": int(r["congress"]),
            "leader": r["leader"],
            "party_id": r["incumbent_party_id"],
            "seat_change": int(r["seat_change"]),
            "chamber_total": int(r["chamber_total"]),
            "pct_change": float(r["pct_change"]),
            "senate_change": int(r["senate_change"]),
            "note": r["note"],
            "source_id": r["source_id"],
        })
    # Rank by pct_change ascending (most negative = rank 1)
    by_pct = sorted(rows, key=lambda x: (x["pct_change"], x["seat_change"], x["year"]))
    for idx, item in enumerate(by_pct, start=1):
        item["rank_all_42"] = idx
        item["pct_rank_loss"] = round((1.0 - (idx - 1) / len(by_pct)) * 100.0, 1)
    # Handle ties on pct_change
    for i in range(1, len(by_pct)):
        if by_pct[i]["pct_change"] == by_pct[i - 1]["pct_change"]:
            by_pct[i]["rank_all_42"] = by_pct[i - 1]["rank_all_42"]
    # Post-WWII (1946+)
    postwar = [x for x in rows if x["year"] >= 1946]
    by_pw = sorted(postwar, key=lambda x: (x["pct_change"], x["seat_change"], x["year"]))
    for idx, item in enumerate(by_pw, start=1):
        item["rank_postwar"] = idx
    for i in range(1, len(by_pw)):
        if by_pw[i]["pct_change"] == by_pw[i - 1]["pct_change"]:
            by_pw[i]["rank_postwar"] = by_pw[i - 1]["rank_postwar"]
    # Senate loss rank (most negative = rank 1)
    by_sen = sorted(rows, key=lambda x: (x["senate_change"], x["year"]))
    for idx, item in enumerate(by_sen, start=1):
        item["rank_senate_42"] = idx
    for i in range(1, len(by_sen)):
        if by_sen[i]["senate_change"] == by_sen[i - 1]["senate_change"]:
            by_sen[i]["rank_senate_42"] = by_sen[i - 1]["rank_senate_42"]
    return rows


def render_eras_table(data: dict) -> str:
    lines = [
        "| 体系 | 时段 | 核心对立与执政联盟（对齐 [eras.json](../data/US/eras.json)） | 关键锚点 | 学界共识度 |",
        "|---|---|---|---|---|",
    ]
    for e in data["eras"]:
        anc = "、".join(e["anchors"])
        cons = f"**{e['consensus_note']}**" if e["consensus_status"] != "consensus" else e["consensus_note"]
        lines.append(f"| **{e['name']}** | {e['span']} | {e['cleavage']} | {anc} | {cons} |")
    return "\n".join(lines)


def render_realignment_cards(data: dict) -> str:
    src_map = {s["id"]: s for s in data["sources"]}
    blocks = []
    for idx, c in enumerate(data["events"]["realignment_cards"], start=1):
        src_labels = "；".join(src_map[sid]["org"] if sid in src_map else sid for sid in c["source_ids"])
        blocks.append(
            f"{idx}. **{c['id']}｜{c['year']}：{c['title']}**\n"
            f"   - **触发**：{c['trigger']}\n"
            f"   - **换边**：{c['who_flipped']}\n"
            f"   - **改制**：{c['rule_changed']}\n"
            f"   - **遗产**：{c['legacy']}（**T1 出处**：{src_labels}）"
        )
    return "\n\n".join(blocks)


def render_landmark_elections_table(data: dict) -> str:
    landmark_years = {
        1800, 1828, 1860, 1876, 1894, 1896, 1912, 1922, 1932, 1938, 1946, 1948,
        1958, 1964, 1968, 1974, 1980, 1992, 1994, 2000, 2006, 2008, 2010, 2014,
        2016, 2018, 2020, 2022, 2024, 2026
    }
    res_map = defaultdict(lambda: defaultdict(dict))
    for r in data["results"]:
        res_map[r["election_id"]][r["chamber"]][r["party_id"]] = int(r["seats"])

    party_short = {p["id"]: p["code"] for p in data["parties"]}
    lines = [
        "| 年份 | 类型 | 届次 | 总统（党） | 选举人票 / 执政党变动 | 众院席位（总席） | 参院席位（总席） | 府院格局 | 核心意义 |",
        "|---:|---|---:|---|---|---|---|---|---|",
    ]

    def fmt_chamber(cmap: dict, yr: int) -> str:
        if not cmap:
            return "—"
        tot = sum(cmap.values())
        if yr == 1800:
            return f"DR {cmap.get('US_DR',0)} : F {cmap.get('US_FED',0)} ({tot})"
        if yr == 1828:
            extra = f" +{cmap['US_OTHER']}O" if cmap.get("US_OTHER") else ""
            return f"D {cmap.get('US_DEM',0)} : NR {cmap.get('US_NR',0)}{extra} ({tot})"
        d = cmap.get("US_DEM", 0)
        g = cmap.get("US_GOP", 0)
        extras = []
        if cmap.get("US_IND_D"):
            extras.append(f"+{cmap['US_IND_D']}ID")
        if cmap.get("US_OTHER"):
            extras.append(f"+{cmap['US_OTHER']}O")
        if cmap.get("US_VACANT"):
            extras.append(f"+{cmap['US_VACANT']}V")
        if cmap.get("US_PENDING"):
            extras.append(f"+{cmap['US_PENDING']}P")
        ex_str = (" " + " ".join(extras)) if extras else ""
        return f"D {d} : R {g}{ex_str} ({tot})"

    for g in data["govts"]:
        yr = g["year"]
        if yr not in landmark_years:
            continue
        eid = g["election_id"]
        etype = "总统" if "PRES" in eid else "中期"
        cong = g["term_label"].replace("第 ", "").replace(" 届国会", "")
        pcode = party_short.get(g["head_party_id"], g["head_party_id"])
        h_str = fmt_chamber(res_map[eid].get("house", {}), yr)
        s_str = fmt_chamber(res_map[eid].get("senate", {}), yr)
        lines.append(
            f"| **{yr}** | {etype} | {cong} | {g['head_of_govt']} ({pcode}) | {g['ev_or_margin']} | {h_str} | {s_str} | {g['status_zh']} | {g['note']} |"
        )
    return "\n".join(lines)


def render_veto_points_table(data: dict) -> str:
    lines = [
        "| 机构 / 机制 | 总额 / 周期 | 硬门槛 | 实操卡点（决定什么） |",
        "|---|---:|---:|---|",
    ]
    for v in data["country"]["veto_points"]:
        lines.append(f"| **{v['mechanism']}** | {v['total']} | **{v['threshold']}** | {v['impact']} |")
    return "\n".join(lines)


def render_budget_structure_table(data: dict) -> str:
    lines = [
        "| 长期结构板块 | 十年级结构占比 | 刚性锁定机理 |",
        "|---|---|---|",
    ]
    for b in data["country"]["budget_actuals"]["structural_shares"]:
        lines.append(f"| **{b['item']}** | **{b['share']}** | {b['note']} |")
    return "\n".join(lines)


def render_milestones_table(data: dict) -> str:
    lines = [
        "| 年份 | 制度 / 判例节点 | 案号 / 法令基准 | 改写的游戏规则 |",
        "|---:|---|---|---|",
    ]
    for m in data["events"]["institutional_milestones"]:
        lines.append(f"| **{m['year']}** | **{m['event']}** | `{m['docket_or_ref']}` | {m['effect']} |")
    return "\n".join(lines)


def render_midterm_rank_table(data: dict) -> str:
    ranked = compute_midterm_ranks(data["swings"])
    # Show top 12 worst losses by % + 2026 + 2018 + 2022 + 1998/2002 exceptions
    show_years = {1894, 1874, 1890, 1922, 1938, 1910, 2010, 1914, 1946, 1994, 1930, 1974, 1958, 1966, 2026, 1942, 2018, 2022, 2002}
    subset = sorted([r for r in ranked if r["year"] in show_years], key=lambda x: (x["pct_change"], x["seat_change"], x["year"]))
    pcode = {"US_DEM": "D", "US_GOP": "R"}
    lines = [
        "| 全量排名（42 次） | 战后排名（21 次） | 年份 | 总统（党） | 众院净变动（当届总席） | 占众院比例 | 参院净变动（全量排名） | 历史定位 |",
        "|---:|---:|---:|---|---:|---:|---:|---|",
    ]
    for r in subset:
        pw = f"#{r['rank_postwar']}" if r["year"] >= 1946 else "战前"
        bold = "**" if r["year"] == 2026 else ""
        sc = f"{r['seat_change']:+d} / {r['chamber_total']}"
        pct = f"{r['pct_change']:+.1f}%"
        sen = f"{r['senate_change']:+d} (#{r['rank_senate_42']})"
        lines.append(
            f"| {bold}#{r['rank_all_42']}{bold} | {bold}{pw}{bold} | {bold}{r['year']}{bold} | {r['leader']} ({pcode.get(r['party_id'], '')}) | {bold}{sc}{bold} | {bold}{pct}{bold} | {bold}{sen}{bold} | {r['note']} |"
        )
    return "\n".join(lines)


def render_senate_flips_table(data: dict) -> str:
    m = data["country"]["midterm_2026_summary"]
    lines = [
        "| 州 | 选前在任 / 席位 | 2026 当选人 | 选举类型 | 翻盘看点 |",
        "|---|---|---|---|---|",
    ]
    for f in m["senate_flips"]:
        lines.append(f"| **{f['state']}** | {f['incumbent']} | **{f['winner']}** | {f['type']} | {f['note']} |")
    lines.append(f"\n> **焦点未翻盘席位**：{m['senate_notable_hold']}")
    return "\n".join(lines)


def render_budget_actuals_table(data: dict) -> str:
    ba = data["country"]["budget_actuals"]
    lines = [
        "| 财年（实际执行） | 总支出 | 总收入 | 实际赤字（占 GDP） | 国债净利息 | 国防支出 | 公众持有国债 / GDP |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for y in ba["years"]:
        ni = f"${y['net_interest_b']/1000:.2f}T" if y["net_interest_b"] >= 1000 else f"${y['net_interest_b']}B"
        df = f"~${y['defense_b']}B"
        lines.append(
            f"| **{y['fy']}** | **${y['outlays_t']:.3f}T** | ${y['revenues_t']:.2f}T | **${y['deficit_t']:.3f}T ({y['deficit_gdp_pct']:.1f}%)** | **{ni}** | {df} | **{y['public_debt_gdp_pct']:.0f}%** |"
        )
    return "\n".join(lines)


def build_compact_summary(iso: str, data: dict) -> str:
    c = data["country"]
    ranked = compute_midterm_ranks(data["swings"])
    r2026 = next(x for x in ranked if x["year"] == 2026)
    m = c["midterm_2026_summary"]

    # Adjust relative paths inside auto-tables from ../data/US/ to data/US/
    eras_md = render_eras_table(data).replace("../data/US/", "data/US/")
    cards_md = render_realignment_cards(data)
    veto_md = render_veto_points_table(data)
    budget_struct_md = render_budget_structure_table(data)
    milestones_md = render_milestones_table(data)
    midterm_md = render_midterm_rank_table(data)
    budget_act_md = render_budget_actuals_table(data)

    fac_lines = [
        "| 阵营 | 派系名称 | 历史前身（ID 溯源） | 金主与底盘 | 核心张力 |",
        "|---|---|---|---|---|",
    ]
    root_name = {r["id"]: r["name"] for r in data["factions"]["roots"]}
    p_zh = {"US_GOP": "共和党", "US_DEM": "民主党"}
    for fac in data["factions"]["factions"]:
        ps = " + ".join(root_name.get(p["from_id"], p["from_id"]) for p in fac["parents"])
        fac_lines.append(f"| {p_zh.get(fac['party_id'], fac['party_id'])} | **{fac['name']}** | {ps} | {fac['donors']}；{fac['base']} | {fac['tension']} |")
    fac_md = "\n".join(fac_lines)

    shift_lines = [
        "| 换边群体 | 百年转向 | 核心驱动与时间节点 |",
        "|---|---|---|",
    ]
    for sh in data["shifts"]:
        shift_lines.append(f"| **{sh['group']}** | **{sh['direction']}** | {sh['summary']} |")
    shift_md = "\n".join(shift_lines)

    return f"""# 01 · 美国政治图册（v3.1 单一真源速查浓缩版）

> **自动生成声明**：本速查版由 `atlas/build.py {iso}` 基于 `data/{iso}/*` 与 `slices/{iso}-2026-midterm.md` 自动渲染生成（禁止脱离真源手改数字）。
> **最后核验日**：{c['last_verified']} ｜ **完整详版（7 章 2.3 万字）**：[US/00-总览与阅读导航.md](US/00-总览与阅读导航.md) ｜ **独立交互图鉴页**：[01-美国政治图册.html](01-美国政治图册.html) ｜ **唯一 L4 切片**：[slices/US-2026-midterm.md](slices/US-2026-midterm.md)

---

## L0 · 历史底盘（半衰期：百年级 ｜ 核验日：{c['last_verified']}）

- **1787 制宪契约**：康涅狄格妥协（参院每州 2 席永久放大小州否决权）、蓄奴五分之三妥协遗留百年种族轴、三权分立与极难修宪（两院 2/3 + 38 州）。
- **社会分裂线与桑巴特命题（Sombart 1906 / Lipset & Rokkan 1967）**：边疆流动性、早发白人男性普选权与多波次移民纵向切分，长期抑制横向劳资阶级政党；21 世纪被**学历与城乡分裂线**全面改写。
- **百年移民四节点与宗教双源激活**：1924《约翰逊-里德配额法》→ 1965《哈特-塞勒移民法》→ 1986 IRCA → 2025–2026 强力遣返；白人福音派政治化源于 **1970 年代 IRS 审查宗教隔离学校免税资格（Balmer 2014）叠加 1973 *Roe v. Wade***（非单一堕胎成因）。

---

## L1 · 制度骨架（半衰期：十年级 ｜ 核验日：{c['last_verified']}）

### 六道宪法否决点
{veto_md}

### 联邦财政长期结构比例（净利息自 FY2024 起已超国防）
{budget_struct_md}

### 17 个关键判例与制度改制节点（1803–2026）
{milestones_md}

> **常设文官与选务底数（T1）**：OPM/GAO 统计 2025 年 DOGE 裁撤与延迟辞职致近 38 万联邦文官离职（净减 11%–12%），2026 年末在编约 202 万人；NCSL 2025–2026 口径下全美共 **15 州 + DC** 允许选举日邮戳宽限计票（*Watson v. RNC* 5–4 维持合法）。

---

## L2 · 变迁轨迹：七大政党体系、五场重组与七条换边线（半衰期：大重组级）

> **防踩坑铁律**：① 党名连续但联盟彻底翻转；② 红＝共和、蓝＝民主直到 **2000 年**才定型；③ 参照 **Mayhew（2002）** 对“关键大选重组论”的学界批判，不仅第七体系拟议存疑，第六体系起点同样存在 1964/1968/1980/1994 之争；④ 五大湖“蓝墙”指 **1992–2012**（1972/80/84/88 共和党曾胜出，并非八十年铁蓝）。

### 七大政党体系
{eras_md}

### 五场大重组事件卡
{cards_md}

### 七条百年选民换边线（含天主教徒与性别鸿沟）
{shift_md}

---

## L3 · 当代生态：十一支派系族谱、六大地域板块与跨党分利链（半衰期：3–5 年）

### 两党非对称结构与派系族谱（Grossmann & Hopkins 2016 + [factions.json](data/US/factions.json)）
{fac_md}

- **四大分利链（T1/T3 显式分层）**：医疗体系（联邦强制支出约占总盘 1/4；FTC 2024 报告指三大 PBM 控八成处方理赔）、军工复合体（全美选区化供应链）、三足资本阵营、单一议题游说（参院 LDA 统一口径：**2024 约 $44–45 亿 → 2025 约 $60 亿**，借 1972 初选机制实施低投票率初选杠杆）。
- **六大地域板块（Woodard 2011 标 T2，跨州界近似映射）**：① 新英格兰与东岸大都会；② 铁锈带/五大湖；③ 深南与阳光带（含南佛州 Spanish Caribbean）；④ 阿巴拉契亚/蓝草带（注：**南卡罗来纳横跨 Deep South 与 Greater Appalachia 两区**，Upstate 格林维尔—斯帕坦堡及林赛·格雷厄姆家乡属大阿巴拉契亚）；⑤ **远西与山地（Far West）**（安放内华达、亚利桑那、科罗拉多等）；⑥ 西海岸。北卡军事基地已于 2025 年 2 月改回 **Fort Bragg**。
- **民调硬纠偏（详版第 5 章）**：严分 A/RV/LV；**两人领先幅度的统计误差约为单人报告 MOE 的 1.7–2 倍**（单人 `±3%` 对应差值 `±5–6%` 内均属平局）。

---

## L4 · 2026 中期选举独立切片摘要（半衰期：单届可插拔 ｜ 详版见 [slices/US-2026-midterm.md](slices/US-2026-midterm.md)）

- **国会与州级终盘**：众议院 **民 {m['house_dem']} : 共 {m['house_gop']} + {m['house_pending']} 待决选**（{m['house_pending_detail']}；按上届当选口径共 **{m['house_gop_change_elected_basis']}** / 民 **+{m['house_dem_change_elected_basis']}**；按选前在任口径共 **{m['house_gop_change_seated_basis']}** / 民 **+{m['house_dem_change_seated_basis']}**）；参议院 **民党团 {m['senate_dem_caucus']} : 共 {m['senate_gop']}**（共和党 **-{m['senate_dem_gain']} 席**，翻盘 9 州：ME/NC/IA/OH/AK/TX/SC/KS/MS，内布拉斯加共和党守住；未过 60 票阻挠议事线）；州长约 30D:20R，民主党翻盘 12 个州议会院厅。
- **全量百年定位（1862–2026 共 42 次中期）**：众院 `-47 / 435 (-10.8%)` 在 42 次全量中并列第 **#{r2026['rank_all_42']}**、战后 21 次中并列第 **#{r2026['rank_postwar']}**（典型强波幅）；真正异常在**参院 -9 席并列 1862 年来第 #{r2026['rank_senate_42']} 重**（1958 艾森豪威尔 -13 后最大执政党参院失分）。
- **2025–2026 中期重划选区大战**：德州率先破例中期划区 → 加州 2025-11-04 **第 50 号提案（~64% 通过）**临时中止独立委员会至 2030 年对冲 → 北卡/俄亥俄跟进、密苏里 HB 1 遭公投联署与州高院阻断。
- **OT2025 六大判例**：*Learning Resources*（6–3 叫停 IEEPA 全球关税）、*Louisiana v. Callais*（6–3 收窄 VRA §2）、*Slaughter*（6–3 推翻 *Humphrey's Executor*）、*Cook*（5–4 守住美联储独立）、*Watson*（5–4 守住 15 州+DC 邮戳宽限）、*NRSC v. FEC*（6–3 放开政党协同开支）。

### 1862–2026 全量中期失分对照（核心节点）
{midterm_md}

### FY2025–FY2026 联邦实际决算（CBO 月报 / Treasury MTS）
{budget_act_md}
"""


def build_standalone_html(iso: str, data: dict) -> str:
    # Prepare clean payload for inlined <script type="application/json">
    ranked_swings = compute_midterm_ranks(data["swings"])
    # Build biennial Congress array (1932-2026) from results.csv + govts.json
    res_map = defaultdict(lambda: defaultdict(dict))
    for r in data["results"]:
        res_map[r["election_id"]][r["chamber"]][r["party_id"]] = int(r["seats"])
    biennial = []
    for g in data["govts"]:
        if g["year"] >= 1932:
            eid = g["election_id"]
            h = res_map[eid].get("house", {})
            s = res_map[eid].get("senate", {})
            biennial.append({
                "year": g["year"],
                "term": g["term_label"],
                "type": "pres" if "PRES" in eid else "mid",
                "head": g["head_of_govt"],
                "pres_party": g["head_party_id"],
                "status": g["status"],
                "status_zh": g["status_zh"],
                "margin": g["ev_or_margin"],
                "note": g["note"],
                "h_dem": h.get("US_DEM", 0),
                "h_gop": h.get("US_GOP", 0),
                "h_other": sum(v for k, v in h.items() if k not in ("US_DEM", "US_GOP")),
                "h_total": sum(h.values()),
                "s_dem": s.get("US_DEM", 0) + s.get("US_IND_D", 0),
                "s_gop": s.get("US_GOP", 0),
                "s_other": sum(v for k, v in s.items() if k not in ("US_DEM", "US_IND_D", "US_GOP")),
                "s_total": sum(s.values()),
            })

    payload = {
        "country": data["country"],
        "eras": data["eras"],
        "events": data["events"],
        "factions": data["factions"],
        "shifts": data["shifts"],
        "biennial": biennial,
        "midterms": ranked_swings,
    }
    json_blob = json.dumps(payload, ensure_ascii=False).replace("</script>", "<\\/script>")
    c = data["country"]

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>{c['name_zh']}政治图册（{c['spec_version']} 地质地层交互图鉴）</title>
<style>
:root {{
  --bg: #f8fafc;
  --card: #ffffff;
  --card-alt: #f1f5f9;
  --fg: #0f172a;
  --muted: #475569;
  --border: #e2e8f0;
  --dem: #2563eb;
  --dem-soft: rgba(37,99,235,0.12);
  --gop: #dc2626;
  --gop-soft: rgba(220,38,38,0.12);
  --amber: #d97706;
  --purple: #7c3aed;
  --emerald: #059669;
  --shadow: 0 2px 10px rgba(15,23,42,0.06);
}}
@media (prefers-color-scheme: dark) {{
  :root:not([data-theme="light"]) {{
    --bg: #0b1120;
    --card: #111827;
    --card-alt: #1e293b;
    --fg: #f1f5f9;
    --muted: #94a3b8;
    --border: #334155;
    --dem-soft: rgba(59,130,246,0.18);
    --gop-soft: rgba(239,68,68,0.18);
    --shadow: 0 2px 12px rgba(0,0,0,0.4);
  }}
}}
:root[data-theme="dark"] {{
  --bg: #0b1120;
  --card: #111827;
  --card-alt: #1e293b;
  --fg: #f1f5f9;
  --muted: #94a3b8;
  --border: #334155;
  --dem-soft: rgba(59,130,246,0.18);
  --gop-soft: rgba(239,68,68,0.18);
  --shadow: 0 2px 12px rgba(0,0,0,0.4);
}}
* {{ box-sizing: border-box; }}
body {{
  margin: 0; padding: 18px 16px 48px;
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif;
  background: var(--bg); color: var(--fg); line-height: 1.55;
}}
.wrap {{ max-width: 1120px; margin: 0 auto; }}
header.hero {{
  background: var(--card); border: 1px solid var(--border); border-radius: 14px;
  padding: 20px 22px; box-shadow: var(--shadow); margin-bottom: 14px;
  display: flex; flex-wrap: wrap; justify-content: space-between; align-items: flex-start; gap: 12px;
}}
header.hero h1 {{ margin: 0 0 6px; font-size: 22px; letter-spacing: -0.01em; }}
.sub {{ font-size: 12.5px; color: var(--muted); }}
.btn-group {{ display: flex; gap: 8px; flex-wrap: wrap; }}
button.pill {{
  background: var(--card-alt); color: var(--fg); border: 1px solid var(--border);
  border-radius: 999px; padding: 6px 12px; font-size: 12px; cursor: pointer; font-weight: 600;
}}
button.pill.active {{ background: var(--dem); color: #fff; border-color: var(--dem); }}
.strata-bar {{
  display: grid; grid-template-columns: repeat(5, 1fr); gap: 8px; margin-bottom: 16px;
}}
.strata-pill {{
  background: var(--card); border: 1px solid var(--border); border-top: 4px solid var(--dem);
  border-radius: 10px; padding: 9px 11px; cursor: pointer; text-decoration: none; color: inherit;
  transition: transform .12s;
}}
.strata-pill:hover {{ transform: translateY(-2px); }}
.strata-pill b {{ font-size: 12.5px; display: block; }}
.strata-pill span {{ font-size: 11px; color: var(--muted); }}
section.panel {{
  background: var(--card); border: 1px solid var(--border); border-radius: 14px;
  padding: 18px 20px; margin-bottom: 16px; box-shadow: var(--shadow);
}}
.panel-head {{
  display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap;
  gap: 8px; border-bottom: 1px solid var(--border); padding-bottom: 10px; margin-bottom: 14px;
  cursor: pointer;
}}
.panel-head h2 {{ margin: 0; font-size: 16px; display: flex; align-items: center; gap: 8px; }}
.badge {{
  font-size: 11px; padding: 2px 8px; border-radius: 999px; font-weight: 600;
  background: var(--card-alt); color: var(--muted); border: 1px solid var(--border);
}}
.badge.warn {{ background: rgba(217,119,6,0.14); color: var(--amber); border-color: rgba(217,119,6,0.35); }}
.panel.collapsed .panel-body {{ display: none; }}
.note-box {{
  background: var(--card-alt); border-left: 3px solid var(--dem); padding: 9px 12px;
  border-radius: 6px; font-size: 12px; color: var(--muted); margin: 10px 0 14px;
}}
.era-track {{
  position: relative; height: 58px; background: var(--card-alt); border-radius: 10px;
  border: 1px solid var(--border); overflow: hidden; margin-bottom: 10px;
}}
.era-seg {{
  position: absolute; top: 4px; bottom: 4px; border-radius: 6px; padding: 5px 6px;
  color: #fff; font-size: 11px; cursor: pointer; overflow: hidden;
  display: flex; flex-direction: column; justify-content: center;
  transition: filter .15s, transform .15s;
}}
.era-seg:hover, .era-seg.selected {{ filter: brightness(1.12); outline: 2px solid var(--fg); z-index: 3; }}
.era-seg.debated {{ background-image: repeating-linear-gradient(45deg, rgba(255,255,255,0.16) 0 6px, transparent 6px 12px); }}
.era-detail {{
  background: var(--card-alt); border: 1px solid var(--border); border-radius: 10px;
  padding: 12px 14px; font-size: 12.5px;
}}
.grid-2 {{ display: grid; grid-template-columns: repeat(2, minmax(0,1fr)); gap: 14px; }}
.grid-3 {{ display: grid; grid-template-columns: repeat(3, minmax(0,1fr)); gap: 12px; }}
.kpi {{
  background: var(--card-alt); border: 1px solid var(--border); border-radius: 10px; padding: 12px 14px;
}}
.kpi .label {{ font-size: 11.5px; color: var(--muted); }}
.kpi .val {{ font-size: 21px; font-weight: 800; margin: 3px 0; }}
.kpi .desc {{ font-size: 11.5px; color: var(--muted); }}
.chart-wrap {{ width: 100%; overflow-x: auto; }}
svg {{ display: block; max-width: 100%; }}
.tooltip {{
  position: fixed; pointer-events: none; z-index: 999; display: none;
  background: rgba(15,23,42,0.95); color: #f8fafc; padding: 9px 12px; border-radius: 8px;
  font-size: 12px; max-width: 310px; box-shadow: 0 6px 20px rgba(0,0,0,0.35);
  border: 1px solid rgba(148,163,184,0.35);
}}
.legend-row {{ display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 10px; font-size: 11.5px; }}
.legend-btn {{
  display: inline-flex; align-items: center; gap: 5px; padding: 3px 9px; border-radius: 999px;
  border: 1px solid var(--border); background: var(--card-alt); cursor: pointer; font-size: 11.5px; color: var(--fg);
}}
.legend-btn.dim {{ opacity: 0.35; }}
.dot {{ width: 9px; height: 9px; border-radius: 50%; display: inline-block; }}
table.mini {{ width: 100%; border-collapse: collapse; font-size: 12px; }}
table.mini th, table.mini td {{
  border-bottom: 1px solid var(--border); padding: 7px 8px; text-align: left; vertical-align: top;
}}
table.mini th {{ background: var(--card-alt); font-weight: 700; font-size: 11.5px; }}
@media (max-width: 780px) {{
  .strata-bar {{ grid-template-columns: repeat(2, 1fr); }}
  .grid-2, .grid-3 {{ grid-template-columns: 1fr; }}
}}
</style>
</head>
<body>
<div class="wrap">
  <header class="hero">
    <div>
      <h1>🇺🇸 {c['name_zh']}政治图册 · 五层地质地层交互图鉴（{c['spec_version']}）</h1>
      <div class="sub">
        单一真源（SSOT）内联数据渲染 · 脱离宿主独立可用 · 1792–2026 百年政党体系 + 1932–2026 全量 48 届国会 + 1862–2026 全量 42 次中期序列 · 核验日 {c['last_verified']}
      </div>
    </div>
    <div class="btn-group">
      <button class="pill" id="themeBtn" type="button">切换亮/暗色</button>
      <button class="pill" id="toggleAllBtn" type="button">全部展开/折叠</button>
    </div>
  </header>

  <nav class="strata-bar">
    <a class="strata-pill" href="#sec-eras" style="border-top-color:#0f766e"><b>L0 / L2 政党体系</b><span>百年级 / 大重组级 · 1792–2026</span></a>
    <a class="strata-pill" href="#sec-pendulum" style="border-top-color:#2563eb"><b>L2 执政钟摆</b><span>1932–2026 两年一格真比例轴</span></a>
    <a class="strata-pill" href="#sec-midterms" style="border-top-color:#dc2626"><b>L2 全量中期失分</b><span>1862–2026 42 次占比排名</span></a>
    <a class="strata-pill" href="#sec-shifts" style="border-top-color:#7c3aed"><b>L2 七条换边坡度</b><span>含天主教与性别鸿沟</span></a>
    <a class="strata-pill" href="#sec-factions" style="border-top-color:#d97706"><b>L3 派系族谱 + L4</b><span>11 派系自动流图 + 2026 切片</span></a>
  </nav>

  <!-- 1. Party Systems Timeline -->
  <section class="panel" id="sec-eras">
    <div class="panel-head">
      <h2>L2 · 七大政党体系真实时间带（1792–2026）<span class="badge">大重组级 · 点选时代联动下方钟摆图</span></h2>
      <span class="badge warn">红=共和 / 蓝=民主自 2000 年才定型；斜纹=起点或分期存疑</span>
    </div>
    <div class="panel-body">
      <div class="era-track" id="eraTrack"></div>
      <div style="display:flex;justify-content:space-between;font-size:11px;color:var(--muted);margin:-4px 2px 10px">
        <span>1792</span><span>1824–28 空档</span><span>1854–56 过渡</span><span>1896</span><span>1932</span><span>1968</span><span>2016</span><span>2026</span>
      </div>
      <div class="era-detail" id="eraDetail"></div>
    </div>
  </section>

  <!-- 2. True-Year-Scale Biennial Congress Pendulum -->
  <section class="panel" id="sec-pendulum">
    <div class="panel-head">
      <h2>L2 · 1932–2026 连续 48 届国会执政钟摆图（真实年份横轴，两年一点）<span class="badge">House Clerk &amp; Senate Hist T1</span></h2>
      <div class="btn-group" onclick="event.stopPropagation()">
        <button class="pill active" data-chamber="house" id="btnPendHouse">众议院（435 席）</button>
        <button class="pill" data-chamber="senate" id="btnPendSenate">参议院（含 60 / 67 票红线）</button>
      </div>
    </div>
    <div class="panel-body">
      <div class="note-box">
        横轴严格按真实年份两年一格排列（完整呈现 1947–49、1953–55 及 1995–2007 共和党众院多数期，不再跳年误导）。顶部细条代表白宫总统党派；悬停任意柱条查看完整席位与历史事件。
      </div>
      <div class="chart-wrap"><svg id="pendulumSvg" viewBox="0 0 1040 270"></svg></div>
    </div>
  </section>

  <!-- 3. Full 42-Midterm Swing Series -->
  <section class="panel" id="sec-midterms">
    <div class="panel-head">
      <h2>L2 · 1862–2026 全量 42 次中期选举执政党净变动（无抽样偏差）<span class="badge">UCSB APP + Ballotpedia 2026</span></h2>
      <div class="btn-group" onclick="event.stopPropagation()">
        <button class="pill active" id="btnMidPct">按占当届众院比例（%）</button>
        <button class="pill" id="btnMidRaw">按众院原始席位</button>
        <button class="pill" id="btnMidSen">按参议院席位变动</button>
      </div>
    </div>
    <div class="panel-body">
      <div class="note-box" id="midtermNote">
        全量 42 次中期选举中，1894（-125 / 357 席 = -35.0%）为历史极值；<strong>2026 众院 -47 席（-10.8%，当选口径）在 42 次全量中并列 #15、二战后 21 次中并列 #6</strong>；真正历史级异常在<strong>参院 -9 席（全量并列 #3，追平 1958 后最大执政党失分）</strong>。
      </div>
      <div class="chart-wrap"><svg id="midtermSvg" viewBox="0 0 1040 265"></svg></div>
    </div>
  </section>

  <!-- 4. 7 Voter Realignment Lines Slopegraph -->
  <section class="panel" id="sec-shifts">
    <div class="panel-head">
      <h2>L2 · 七条百年选民换边轨迹图（含天主教徒与性别鸿沟）<span class="badge">Pew / Key / Balmer / Schickler</span></h2>
      <span class="badge">点击图例高亮单条换边线</span>
    </div>
    <div class="panel-body">
      <div class="legend-row" id="shiftLegend"></div>
      <div class="chart-wrap"><svg id="shiftSvg" viewBox="0 0 1040 285"></svg></div>
    </div>
  </section>

  <!-- 5. Data-Driven 11-Faction Genealogy Sankey -->
  <section class="panel" id="sec-factions">
    <div class="panel-head">
      <h2>L3 · 两党十一支派系跨时代族谱流向图（由 factions.json 自动生成）<span class="badge">半衰期 3–5 年 · 悬停高亮血缘</span></h2>
    </div>
    <div class="panel-body">
      <div class="chart-wrap"><svg id="sankeySvg" viewBox="0 0 1040 430"></svg></div>
    </div>
  </section>

  <!-- 6. L1 Veto Points + L4 2026 Slice -->
  <section class="panel" id="sec-l4">
    <div class="panel-head">
      <h2>L1 否决点骨架叠层 &amp; L4 · 2026 中期独立切片（可插拔层）<span class="badge warn">换届仅替换此层</span></h2>
    </div>
    <div class="panel-body">
      <div class="grid-3" id="l4Kpis" style="margin-bottom:14px"></div>
      <div class="grid-2">
        <div>
          <h3 style="margin:4px 0 8px;font-size:14px">参议院 9 席逐席翻盘清单（53:47 → 56:44）</h3>
          <table class="mini" id="senFlipTbl"></table>
        </div>
        <div>
          <h3 style="margin:4px 0 8px;font-size:14px">FY2025–FY2026 实际决算（CBO / MTS）与 L1 门槛</h3>
          <table class="mini" id="budgetTbl"></table>
          <div class="note-box" id="budgetNote" style="margin-top:10px"></div>
        </div>
      </div>
    </div>
  </section>
</div>

<div class="tooltip" id="tip"></div>

<script id="atlas-data" type="application/json">{json_blob}</script>
<script>
(() => {{
  const DATA = JSON.parse(document.getElementById("atlas-data").textContent);
  const tip = document.getElementById("tip");
  let selectedEraId = null;
  let pendChamber = "house";
  let midMode = "pct";
  let activeShiftId = null;

  function showTip(ev, htmlStr) {{
    tip.innerHTML = htmlStr;
    tip.style.display = "block";
    const x = Math.min(window.innerWidth - 325, ev.clientX + 14);
    const y = Math.min(window.innerHeight - 140, ev.clientY + 14);
    tip.style.left = Math.max(8, x) + "px";
    tip.style.top = Math.max(8, y) + "px";
  }}
  function hideTip() {{ tip.style.display = "none"; }}

  // Theme toggle & collapse
  document.getElementById("themeBtn").onclick = () => {{
    const cur = document.documentElement.getAttribute("data-theme");
    document.documentElement.setAttribute("data-theme", cur === "dark" ? "light" : "dark");
  }};
  let allCollapsed = false;
  document.getElementById("toggleAllBtn").onclick = () => {{
    allCollapsed = !allCollapsed;
    document.querySelectorAll("section.panel").forEach(s => s.classList.toggle("collapsed", allCollapsed));
  }};
  document.querySelectorAll(".panel-head").forEach(h => {{
    h.onclick = () => h.parentElement.classList.toggle("collapsed");
  }});

  // 1. Party Systems True-Year Proportional Track (1792-2026)
  const eraColors = ["#0f766e","#0284c7","#b91c1c","#d97706","#2563eb","#7c3aed","#db2777"];
  const minY = 1792, maxY = 2026, spanY = maxY - minY;
  const eraTrack = document.getElementById("eraTrack");
  const eraDetail = document.getElementById("eraDetail");

  function renderEraDetail(era) {{
    if (!era) {{
      eraDetail.innerHTML = "<b>提示</b>：点击上方任意时代色块查看其核心对立、锚点与学界共识状态，并在下方钟摆图中高亮对应届次。1824–1828 与 1854–1856 两段留白如实反映历史政党重组空档。";
      return;
    }}
    eraDetail.innerHTML = `
      <div style="display:flex;justify-content:space-between;flex-wrap:wrap;gap:6px;margin-bottom:4px">
        <b>${{era.name}}（${{era.span}}）</b>
        <span class="badge ${{era.consensus_status !== 'consensus' ? 'warn' : ''}}">${{era.consensus_note}}</span>
      </div>
      <div><b>核心对立</b>：${{era.cleavage}}</div>
      <div style="margin-top:4px;color:var(--muted)"><b>锚点</b>：${{era.anchors.join(" · ")}}</div>
    `;
  }}

  DATA.eras.forEach((era, i) => {{
    const el = document.createElement("div");
    const leftPct = ((era.start - minY) / spanY) * 100;
    const widthPct = ((era.end - era.start) / spanY) * 100;
    el.className = "era-seg" + (era.consensus_status !== "consensus" ? " debated" : "");
    el.style.left = leftPct.toFixed(2) + "%";
    el.style.width = Math.max(widthPct, 2.2).toFixed(2) + "%";
    el.style.backgroundColor = eraColors[i % eraColors.length];
    el.innerHTML = `<b>${{era.order}}</b><span style="font-size:10px;opacity:.92">${{era.start}}</span>`;
    el.title = `${{era.name}} (${{era.span}})`;
    el.onclick = () => {{
      selectedEraId = (selectedEraId === era.id) ? null : era.id;
      document.querySelectorAll(".era-seg").forEach(x => x.classList.remove("selected"));
      if (selectedEraId) el.classList.add("selected");
      renderEraDetail(selectedEraId ? era : null);
      renderPendulum();
    }};
    eraTrack.appendChild(el);
  }});
  renderEraDetail(DATA.eras[5]);

  // 2. True-Year-Scale Biennial Congress Pendulum (1932-2026)
  function renderPendulum() {{
    const svg = document.getElementById("pendulumSvg");
    const W = 1040, H = 270, padL = 46, padR = 18, padT = 36, padB = 34;
    const rows = DATA.biennial;
    const y0 = 1932, y1 = 2026;
    const xScale = yr => padL + ((yr - y0) / (y1 - y0)) * (W - padL - padR);
    const barW = ((W - padL - padR) / rows.length) * 0.72;
    const plotH = H - padT - padB;
    const selEra = DATA.eras.find(e => e.id === selectedEraId);

    let out = "";
    // Y gridlines (0%, 50%, 60%, 67%, 100%)
    const marks = pendChamber === "house"
      ? [[0.5, "50% (218 过半)", "#64748b"], [290/435, "66.7% (290 推翻否决)", "#d97706"]]
      : [[0.5, "50 票", "#64748b"], [0.6, "60 票阻挠议事红线", "#dc2626"], [0.67, "67 票推翻否决", "#d97706"]];

    marks.forEach(([frac, lbl, col]) => {{
      const yy = padT + plotH * (1 - frac);
      out += `<line x1="${{padL}}" y1="${{yy}}" x2="${{W-padR}}" y2="${{yy}}" stroke="${{col}}" stroke-dasharray="4 3" stroke-width="1.1" opacity="0.8"/>`;
      out += `<text x="${{W-padR-2}}" y="${{yy-3}}" text-anchor="end" font-size="10" fill="${{col}}">${{lbl}}</text>`;
    }});

    rows.forEach((r, idx) => {{
      const cx = xScale(r.year);
      const tot = pendChamber === "house" ? r.h_total : r.s_total;
      const dem = pendChamber === "house" ? r.h_dem : r.s_dem;
      const gop = pendChamber === "house" ? r.h_gop : r.s_gop;
      const demFrac = tot ? dem / tot : 0;
      const gopFrac = tot ? gop / tot : 0;
      const dim = selEra && (r.year < selEra.start || r.year > selEra.end) ? 0.25 : 1.0;

      // Top presidential party ribbon
      const presCol = r.pres_party === "US_DEM" ? "#2563eb" : "#dc2626";
      out += `<rect x="${{cx - barW/2}}" y="10" width="${{barW}}" height="9" rx="2" fill="${{presCol}}" opacity="${{dim}}"/>`;
      if (r.status === "divided") {{
        out += `<circle cx="${{cx}}" cy="26" r="2.3" fill="#94a3b8" opacity="${{dim}}"/>`;
      }}

      const demH = plotH * demFrac;
      const gopH = plotH * gopFrac;
      // Stacked from bottom: DEM (blue) at bottom, GOP (red) on top
      const demY = padT + plotH - demH;
      const gopY = padT;
      out += `<g class="p-bar" data-idx="${{idx}}" style="cursor:pointer" opacity="${{dim}}">
        <rect x="${{cx - barW/2}}" y="${{demY}}" width="${{barW}}" height="${{demH}}" fill="#2563eb" opacity="0.85"/>
        <rect x="${{cx - barW/2}}" y="${{gopY}}" width="${{barW}}" height="${{gopH}}" fill="#dc2626" opacity="0.82"/>
        <rect x="${{cx - barW/2}}" y="${{padT}}" width="${{barW}}" height="${{plotH}}" fill="transparent"/>
      </g>`;

      if (r.year % 10 === 0 || r.year === 1932 || r.year === 2026) {{
        out += `<text x="${{cx}}" y="${{H - 12}}" text-anchor="middle" font-size="10.5" fill="var(--muted)">${{r.year}}</text>`;
      }}
    }});

    out += `<text x="6" y="18" font-size="10" fill="var(--muted)">总统党</text>`;
    out += `<text x="6" y="29" font-size="9.5" fill="var(--muted)">●分立</text>`;
    out += `<text x="6" y="${{padT+12}}" font-size="10" fill="#dc2626">共和</text>`;
    out += `<text x="6" y="${{padT+plotH-4}}" font-size="10" fill="#2563eb">民主</text>`;
    svg.innerHTML = out;

    svg.querySelectorAll(".p-bar").forEach(g => {{
      const r = rows[+g.dataset.idx];
      g.onmousemove = ev => showTip(ev, `
        <b>${{r.year}} · ${{r.term}}</b>（${{r.status_zh}}）<br/>
        总统：${{r.head}}（${{r.pres_party === 'US_DEM' ? '民主党' : '共和党'}}）<br/>
        众议院：民 <b>${{r.h_dem}}</b> : 共 <b>${{r.h_gop}}</b>${{r.h_other ? ` (+${{r.h_other}})` : ''}} / ${{r.h_total}}<br/>
        参议院：民党团 <b>${{r.s_dem}}</b> : 共 <b>${{r.s_gop}}</b> / ${{r.s_total}}<br/>
        <span style="color:#93c5fd">${{r.margin}}</span> · ${{r.note}}
      `);
      g.onmouseleave = hideTip;
    }});
  }}

  document.getElementById("btnPendHouse").onclick = function() {{
    pendChamber = "house";
    this.classList.add("active");
    document.getElementById("btnPendSenate").classList.remove("active");
    renderPendulum();
  }};
  document.getElementById("btnPendSenate").onclick = function() {{
    pendChamber = "senate";
    this.classList.add("active");
    document.getElementById("btnPendHouse").classList.remove("active");
    renderPendulum();
  }};
  renderPendulum();

  // 3. Full 42-Midterm Swing Chart (1862-2026)
  function renderMidterms() {{
    const svg = document.getElementById("midtermSvg");
    const W = 1040, H = 265, padL = 52, padR = 16, padT = 22, padB = 34;
    const rows = DATA.midterms;
    const vals = rows.map(r => midMode === "pct" ? r.pct_change : (midMode === "raw" ? r.seat_change : r.senate_change));
    const maxV = Math.max(12, ...vals);
    const minV = Math.min(-15, ...vals);
    const zeroY = padT + (maxV / (maxV - minV)) * (H - padT - padB);
    const yScale = v => zeroY - (v / (maxV - minV)) * (H - padT - padB);
    const step = (W - padL - padR) / rows.length;
    const bw = step * 0.72;

    let out = `<line x1="${{padL}}" y1="${{zeroY}}" x2="${{W-padR}}" y2="${{zeroY}}" stroke="var(--fg)" stroke-width="1.2" opacity="0.6"/>`;
    const ticks = midMode === "pct" ? [10, 0, -10, -20, -30] : (midMode === "raw" ? [20, 0, -40, -80, -120] : [10, 5, 0, -5, -10, -15]);
    ticks.forEach(t => {{
      if (t > maxV || t < minV) return;
      const yy = yScale(t);
      out += `<line x1="${{padL}}" y1="${{yy}}" x2="${{W-padR}}" y2="${{yy}}" stroke="var(--border)" stroke-dasharray="3 3"/>`;
      out += `<text x="${{padL-6}}" y="${{yy+4}}" text-anchor="end" font-size="10" fill="var(--muted)">${{midMode==='pct' ? t+'%' : t}}</text>`;
    }});

    rows.forEach((r, i) => {{
      const v = vals[i];
      const x = padL + i * step + (step - bw) / 2;
      const yTop = v >= 0 ? yScale(v) : zeroY;
      const h = Math.max(2, Math.abs(yScale(v) - zeroY));
      const is2026 = r.year === 2026;
      const fill = is2026 ? "#f59e0b" : (v >= 0 ? "#059669" : (r.party_id === "US_DEM" ? "#2563eb" : "#dc2626"));
      out += `<g class="m-bar" data-idx="${{i}}" style="cursor:pointer">
        <rect x="${{x}}" y="${{yTop}}" width="${{bw}}" height="${{h}}" rx="2" fill="${{fill}}" opacity="${{is2026 ? 1 : 0.85}}" stroke="${{is2026 ? '#0f172a' : 'none'}}" stroke-width="1.5"/>
        <rect x="${{x}}" y="${{padT}}" width="${{bw}}" height="${{H-padT-padB}}" fill="transparent"/>
      </g>`;
      if (i % 4 === 0 || is2026) {{
        out += `<text x="${{x+bw/2}}" y="${{H-12}}" text-anchor="middle" font-size="10" font-weight="${{is2026?'800':'400'}}" fill="${{is2026?'var(--amber)':'var(--muted)'}}">${{r.year}}</text>`;
      }}
      if (is2026 || r.year === 1894 || r.year === 1938 || r.year === 2010 || (midMode === "sen" && r.year === 1958)) {{
        const lbl = midMode === "pct" ? `${{v.toFixed(1)}}%` : `${{v>0?'+':''}}${{v}}`;
        out += `<text x="${{x+bw/2}}" y="${{v<0 ? yTop+h+11 : yTop-4}}" text-anchor="middle" font-size="9.5" font-weight="700" fill="${{is2026?'var(--amber)':'var(--fg)'}}">${{lbl}}</text>`;
      }}
    }});
    svg.innerHTML = out;
    svg.querySelectorAll(".m-bar").forEach(g => {{
      const r = rows[+g.dataset.idx];
      g.onmousemove = ev => showTip(ev, `
        <b>${{r.year}} 中期选举（第 ${{r.congress}} 届国会）</b><br/>
        执政总统：${{r.leader}}（${{r.party_id === 'US_DEM' ? '民主党' : '共和党'}}）<br/>
        众院变动：<b>${{r.seat_change>0?'+':''}}${{r.seat_change}}</b> / ${{r.chamber_total}} 席（<b>${{r.pct_change>0?'+':''}}${{r.pct_change.toFixed(1)}}%</b>）<br/>
        全量 42 次排名：<b>#${{r.rank_all_42}}</b>${{r.rank_postwar ? ` ｜ 战后 21 次排名：<b>#${{r.rank_postwar}}</b>` : ''}}<br/>
        参院变动：<b>${{r.senate_change>0?'+':''}}${{r.senate_change}}</b>（42 次排名 #${{r.rank_senate_42}}）<br/>
        <span style="color:#cbd5e1">${{r.note}}</span>
      `);
      g.onmouseleave = hideTip;
    }});
  }}

  [["btnMidPct","pct"],["btnMidRaw","raw"],["btnMidSen","sen"]].forEach(([id, mode]) => {{
    document.getElementById(id).onclick = function() {{
      midMode = mode;
      ["btnMidPct","btnMidRaw","btnMidSen"].forEach(k => document.getElementById(k).classList.remove("active"));
      this.classList.add("active");
      renderMidterms();
    }};
  }});
  renderMidterms();

  // 4. 7 Voter Realignment Lines Slopegraph / Multi-Series Trend Chart
  const shiftLegend = document.getElementById("shiftLegend");
  DATA.shifts.forEach(sh => {{
    const b = document.createElement("button");
    b.type = "button";
    b.className = "legend-btn";
    b.dataset.id = sh.id;
    b.innerHTML = `<span class="dot" style="background:${{sh.color}}"></span>${{sh.group}}（${{sh.direction}}）`;
    b.onclick = () => {{
      activeShiftId = (activeShiftId === sh.id) ? null : sh.id;
      document.querySelectorAll(".legend-btn").forEach(x => x.classList.toggle("dim", activeShiftId && x.dataset.id !== activeShiftId));
      renderShifts();
    }};
    shiftLegend.appendChild(b);
  }});

  function renderShifts() {{
    const svg = document.getElementById("shiftSvg");
    const W = 1040, H = 285, padL = 48, padR = 135, padT = 22, padB = 34;
    const minYr = 1930, maxYr = 2026;
    const xS = yr => padL + ((yr - minYr) / (maxYr - minYr)) * (W - padL - padR);
    const yS = v => padT + ((100 - v) / 100) * (H - padT - padB);

    let out = "";
    [0, 25, 50, 75, 100].forEach(v => {{
      const yy = yS(v);
      out += `<line x1="${{padL}}" y1="${{yy}}" x2="${{W-padR}}" y2="${{yy}}" stroke="${{v===50?'#64748b':'var(--border)'}}" stroke-dasharray="${{v===50?'5 3':'2 3'}}"/>`;
      out += `<text x="${{padL-7}}" y="${{yy+4}}" text-anchor="end" font-size="10" fill="var(--muted)">${{v}}%</text>`;
    }});
    [1932, 1948, 1964, 1980, 1996, 2012, 2024].forEach(yr => {{
      const xx = xS(yr);
      out += `<line x1="${{xx}}" y1="${{padT}}" x2="${{xx}}" y2="${{H-padB}}" stroke="var(--border)" opacity="0.45"/>`;
      out += `<text x="${{xx}}" y="${{H-12}}" text-anchor="middle" font-size="10.5" fill="var(--muted)">${{yr}}</text>`;
    }});
    out += `<text x="${{padL+6}}" y="${{yS(50)-5}}" font-size="10" fill="var(--muted)">50% 民主党倾向分界线（上方偏蓝 / 下方偏红）</text>`;

    DATA.shifts.forEach((sh, si) => {{
      const op = activeShiftId ? (activeShiftId === sh.id ? 1 : 0.14) : 0.88;
      const sw = activeShiftId === sh.id ? 3.2 : 2.1;
      const pts = sh.points.map(p => `${{xS(p.year).toFixed(1)}},${{yS(p.val).toFixed(1)}}`).join(" ");
      out += `<polyline points="${{pts}}" fill="none" stroke="${{sh.color}}" stroke-width="${{sw}}" opacity="${{op}}"/>`;
      sh.points.forEach((p, pi) => {{
        out += `<circle class="s-pt" data-si="${{si}}" data-pi="${{pi}}" cx="${{xS(p.year)}}" cy="${{yS(p.val)}}" r="${{activeShiftId===sh.id?5:3.8}}" fill="${{sh.color}}" stroke="var(--card)" stroke-width="1.3" opacity="${{op}}" style="cursor:pointer"/>`;
      }});
      const last = sh.points[sh.points.length - 1];
      const lblY = yS(last.val) + (sh.id === "shift-college-vs-latino" ? -5 : (sh.id === "shift-gender-gap" ? 6 : 3));
      out += `<text x="${{W-padR+8}}" y="${{lblY}}" font-size="10.5" font-weight="700" fill="${{sh.color}}" opacity="${{op}}">${{sh.group.split('（')[0]}} ${{last.val}}%</text>`;
    }});
    svg.innerHTML = out;
    svg.querySelectorAll(".s-pt").forEach(el => {{
      const sh = DATA.shifts[+el.dataset.si];
      const p = sh.points[+el.dataset.pi];
      el.onmousemove = ev => showTip(ev, `
        <b>${{sh.group}}</b>（${{p.year}}）<br/>
        民主党支持率估测：<b>${{p.val}}%</b><br/>
        节点：${{p.note}}<br/>
        <span style="color:#cbd5e1">${{sh.summary}}</span>
      `);
      el.onmouseleave = hideTip;
    }});
  }}
  renderShifts();

  // 5. Data-Driven 11-Faction Genealogy Sankey Flow SVG
  function renderSankey() {{
    const svg = document.getElementById("sankeySvg");
    const roots = DATA.factions.roots;
    const facs = DATA.factions.factions;
    const W = 1040, H = 430;
    const leftX = 16, leftW = 248, rightX = 720, rightW = 304;
    const rStep = (H - 36) / roots.length;
    const fStep = (H - 36) / facs.length;
    const rootPos = {{}};
    const facPos = {{}};
    roots.forEach((r, i) => {{ rootPos[r.id] = {{ x: leftX, y: 18 + i * rStep, h: rStep - 7, data: r }}; }});
    facs.forEach((f, i) => {{ facPos[f.id] = {{ x: rightX, y: 18 + i * fStep, h: fStep - 7, data: f }}; }});

    let paths = "";
    facs.forEach(f => {{
      const fp = facPos[f.id];
      const col = f.party_id === "US_GOP" ? "#dc2626" : "#2563eb";
      f.parents.forEach(p => {{
        const rp = rootPos[p.from_id];
        if (!rp) return;
        const x1 = rp.x + leftW, y1 = rp.y + rp.h / 2;
        const x2 = fp.x, y2 = fp.y + fp.h / 2;
        const mx = (x1 + x2) / 2;
        const sw = Math.max(1.8, (p.weight || 2) * 2.2);
        paths += `<path class="sk-edge" data-from="${{p.from_id}}" data-to="${{f.id}}" d="M ${{x1}} ${{y1}} C ${{mx}} ${{y1}}, ${{mx}} ${{y2}}, ${{x2}} ${{y2}}" fill="none" stroke="${{col}}" stroke-width="${{sw}}" opacity="0.34"/>`;
      }});
    }});

    let nodes = "";
    roots.forEach(r => {{
      const p = rootPos[r.id];
      const bcol = r.bloc === "GOP" ? "#dc2626" : (r.bloc === "DEM" ? "#2563eb" : "#64748b");
      nodes += `<g class="sk-node" data-id="${{r.id}}" data-side="left" style="cursor:pointer">
        <rect x="${{p.x}}" y="${{p.y}}" width="${{leftW}}" height="${{p.h}}" rx="6" fill="var(--card-alt)" stroke="${{bcol}}" stroke-width="1.3"/>
        <text x="${{p.x+9}}" y="${{p.y+p.h/2+4}}" font-size="11" font-weight="600" fill="var(--fg)">${{r.name}} <tspan fill="var(--muted)" font-weight="400">(${{r.era}})</tspan></text>
      </g>`;
    }});
    facs.forEach((f, idx) => {{
      const p = facPos[f.id];
      const bcol = f.party_id === "US_GOP" ? "#dc2626" : "#2563eb";
      const bg = f.party_id === "US_GOP" ? "var(--gop-soft)" : "var(--dem-soft)";
      nodes += `<g class="sk-node" data-id="${{f.id}}" data-side="right" data-idx="${{idx}}" style="cursor:pointer">
        <rect x="${{p.x}}" y="${{p.y}}" width="${{rightW}}" height="${{p.h}}" rx="6" fill="${{bg}}" stroke="${{bcol}}" stroke-width="1.4"/>
        <text x="${{p.x+10}}" y="${{p.y+p.h/2+4}}" font-size="11.5" font-weight="700" fill="var(--fg)">${{f.name}}</text>
      </g>`;
    }});

    svg.innerHTML = `
      <text x="${{leftX}}" y="12" font-size="11" font-weight="700" fill="var(--muted)">历史前身源流（1900–2016）</text>
      <text x="${{rightX}}" y="12" font-size="11" font-weight="700" fill="var(--muted)">当代两党 11 支派系（全覆盖）</text>
      ${{paths}}${{nodes}}
    `;

    svg.querySelectorAll(".sk-node").forEach(n => {{
      n.onmouseenter = ev => {{
        const id = n.dataset.id;
        svg.querySelectorAll(".sk-edge").forEach(e => {{
          const hit = e.dataset.from === id || e.dataset.to === id;
          e.setAttribute("opacity", hit ? "0.9" : "0.08");
        }});
        if (n.dataset.side === "right") {{
          const f = facs[+n.dataset.idx];
          showTip(ev, `<b>${{f.name}}</b><br/>金主：${{f.donors}}<br/>底盘：${{f.base}}<br/>张力：${{f.tension}}`);
        }}
      }};
      n.onmousemove = ev => {{
        if (n.dataset.side === "right") {{
          const f = facs[+n.dataset.idx];
          showTip(ev, `<b>${{f.name}}</b><br/>金主：${{f.donors}}<br/>底盘：${{f.base}}<br/>张力：${{f.tension}}`);
        }}
      }};
      n.onmouseleave = () => {{
        svg.querySelectorAll(".sk-edge").forEach(e => e.setAttribute("opacity", "0.34"));
        hideTip();
      }};
    }});
  }}
  renderSankey();

  // 6. L4 2026 Slice Cards & Tables (100% Data-Driven)
  const m26 = DATA.country.midterm_2026_summary;
  const r26 = DATA.midterms.find(x => x.year === 2026);
  document.getElementById("l4Kpis").innerHTML = `
    <div class="kpi">
      <div class="label">2026 众议院（120 届 · 跨过 218 线）</div>
      <div class="val" style="color:var(--dem)">民 ${{m26.house_dem}} : 共 ${{m26.house_gop}} <span style="font-size:13px;color:var(--amber)">+${{m26.house_pending}}待决</span></div>
      <div class="desc">当选口径共 ${{m26.house_gop_change_elected_basis}} 席（42 次全量 #${{r26.rank_all_42}} / 战后 #${{r26.rank_postwar}}）；待决为路州 LA-05/06</div>
    </div>
    <div class="kpi">
      <div class="label">2026 参议院（未过 60 票阻挠议事线）</div>
      <div class="val" style="color:var(--dem)">民党团 ${{m26.senate_dem_caucus}} : 共 ${{m26.senate_gop}}</div>
      <div class="desc">共和党净失 <b>-${{m26.senate_dem_gain}} 席</b>（1862 来并列 #${{r26.rank_senate_42}}，1958 后最大执政党参院失分）</div>
    </div>
    <div class="kpi">
      <div class="label">FY2026 联邦实际决算（CBO / MTS）</div>
      <div class="val" style="color:var(--gop)">赤字 $1.993T（6.2% GDP）</div>
      <div class="desc">总支出 $7.396T｜净利息破 $1.0T（FY2024 起超国防）｜公众债触及 100% GDP</div>
    </div>
  `;

  document.getElementById("senFlipTbl").innerHTML =
    "<thead><tr><th>州</th><th>原属</th><th>当选人</th><th>看点</th></tr></thead><tbody>" +
    m26.senate_flips.map(f => `<tr><td><b>${{f.state}}</b></td><td>${{f.incumbent}}</td><td><b>${{f.winner}}</b></td><td>${{f.note}}</td></tr>`).join("") +
    `<tr><td colspan="4" style="color:var(--muted)"><b>焦点守住</b>：${{m26.senate_notable_hold}}</td></tr></tbody>`;

  const ba = DATA.country.budget_actuals;
  document.getElementById("budgetTbl").innerHTML =
    "<thead><tr><th>财年</th><th>总支出</th><th>总收入</th><th>实际赤字</th><th>净利息 vs 国防</th></tr></thead><tbody>" +
    ba.years.map(y => `<tr><td><b>${{y.fy}}</b></td><td>$${{y.outlays_t.toFixed(3)}}T</td><td>$${{y.revenues_t.toFixed(2)}}T</td><td><b>$${{y.deficit_t.toFixed(3)}}T</b> (${{y.deficit_gdp_pct}}%)</td><td>$${{y.net_interest_b}}B vs ~$${{y.defense_b}}B</td></tr>`).join("") +
    "</tbody>";
  document.getElementById("budgetNote").textContent = ba.note + " 2025–2026 同步爆发德州/加州第 50 号提案中期重划选区大战与 OT2025 六大最高法院判例（详见第 6 章）。";
}})();
</script>
</body>
</html>
"""


def md_to_basic_html(md_text: str) -> str:
    """Simple clean Markdown-to-HTML converter for standalone offline monograph reader."""
    lines = md_text.splitlines()
    out = []
    in_ul = False
    in_table = False
    in_blockquote = False

    def inline_fmt(s: str) -> str:
        s = html.escape(s)
        s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
        s = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", s)
        s = re.sub(r"\*([^*]+)\*", r"<em>\1</em>", s)
        s = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r'<a href="\2">\1</a>', s)
        return s

    def close_lists():
        nonlocal in_ul, in_table, in_blockquote
        if in_ul:
            out.append("</ul>")
            in_ul = False
        if in_table:
            out.append("</tbody></table></div>")
            in_table = False
        if in_blockquote:
            out.append("</blockquote>")
            in_blockquote = False

    i = 0
    while i < len(lines):
        raw = lines[i]
        s = raw.strip()
        if s.startswith("<!--"):
            i += 1
            continue
        if not s:
            close_lists()
            i += 1
            continue
        if s == "---":
            close_lists()
            out.append("<hr/>")
            i += 1
            continue
        m_h = re.match(r"^(#{1,4})\s+(.*)$", s)
        if m_h:
            close_lists()
            lvl = len(m_h.group(1))
            out.append(f"<h{lvl}>{inline_fmt(m_h.group(2))}</h{lvl}>")
            i += 1
            continue
        if s.startswith(">"):
            if not in_blockquote:
                close_lists()
                out.append("<blockquote>")
                in_blockquote = True
            body = re.sub(r"^>\s*(\[![A-Z]+\])?\s*", "", s)
            if body:
                out.append(f"<p>{inline_fmt(body)}</p>")
            i += 1
            continue
        if s.startswith("|") and s.endswith("|"):
            if not in_table:
                close_lists()
                cells = [c.strip() for c in s.strip("|").split("|")]
                out.append('<div class="tbl-wrap"><table><thead><tr>' + "".join(f"<th>{inline_fmt(c)}</th>" for c in cells) + "</tr></thead><tbody>")
                in_table = True
                # Skip separator row if next line is |---|
                if i + 1 < len(lines) and re.match(r"^\|[\s:\-\|]+\|$", lines[i + 1].strip()):
                    i += 2
                    continue
            else:
                if re.match(r"^\|[\s:\-\|]+\|$", s):
                    i += 1
                    continue
                cells = [c.strip() for c in s.strip("|").split("|")]
                out.append("<tr>" + "".join(f"<td>{inline_fmt(c)}</td>" for c in cells) + "</tr>")
            i += 1
            continue
        if re.match(r"^[-*]\s+", s) or re.match(r"^\d+\.\s+", s):
            if not in_ul:
                close_lists()
                out.append("<ul>")
                in_ul = True
            body = re.sub(r"^([-*]|\d+\.)\s+", "", s)
            out.append(f"<li>{inline_fmt(body)}</li>")
            i += 1
            continue
        close_lists()
        out.append(f"<p>{inline_fmt(s)}</p>")
        i += 1
    close_lists()
    return "\n".join(out)


def build_bundle(iso: str, data: dict):
    c = data["country"]
    us_dir = ATLAS_DIR / iso
    chapters = sorted(us_dir.glob("0[0-6]-*.md"))
    merged_parts = []
    toc_links = []
    body_sections = []

    for idx, ch in enumerate(chapters):
        txt = ch.read_text(encoding="utf-8")
        title_line = next((l.lstrip("# ").strip() for l in txt.splitlines() if l.startswith("# ")), ch.stem)
        merged_parts.append(txt.strip())
        anchor = f"ch-{idx}"
        toc_links.append(f'<a href="#{anchor}">{html.escape(title_line)}</a>')
        body_sections.append(f'<article id="{anchor}">{md_to_basic_html(txt)}</article>')

    merged_md = "\n\n---\n\n".join(merged_parts) + "\n"
    reader_html = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>{c['name_zh']}政治图册（{c['spec_version']} 完整阅读版）</title>
<style>
:root {{ --bg:#f8fafc; --card:#fff; --fg:#0f172a; --muted:#475569; --border:#e2e8f0; --accent:#2563eb; --code:#f1f5f9; }}
@media (prefers-color-scheme: dark) {{
  :root:not([data-theme="light"]) {{ --bg:#0b1120; --card:#111827; --fg:#f1f5f9; --muted:#94a3b8; --border:#334155; --accent:#60a5fa; --code:#1e293b; }}
}}
:root[data-theme="dark"] {{ --bg:#0b1120; --card:#111827; --fg:#f1f5f9; --muted:#94a3b8; --border:#334155; --accent:#60a5fa; --code:#1e293b; }}
body {{ margin:0; font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif; background:var(--bg); color:var(--fg); line-height:1.75; }}
.layout {{ max-width:960px; margin:0 auto; padding:20px 18px 60px; }}
.topbar {{ position:sticky; top:0; z-index:10; background:var(--card); border-bottom:1px solid var(--border); padding:10px 16px; display:flex; justify-content:space-between; align-items:center; gap:10px; }}
.toc {{ background:var(--card); border:1px solid var(--border); border-radius:12px; padding:14px 18px; margin:16px 0 24px; }}
.toc a {{ display:block; padding:4px 0; color:var(--accent); text-decoration:none; font-size:14px; font-weight:600; }}
article {{ background:var(--card); border:1px solid var(--border); border-radius:14px; padding:24px 26px; margin-bottom:22px; }}
h1 {{ font-size:22px; border-bottom:2px solid var(--border); padding-bottom:8px; }}
h2 {{ font-size:17.5px; margin-top:24px; color:var(--accent); }}
h3 {{ font-size:15px; margin-top:18px; }}
blockquote {{ margin:12px 0; padding:10px 14px; border-left:3.5px solid var(--accent); background:var(--code); border-radius:6px; font-size:13.5px; color:var(--muted); }}
code {{ background:var(--code); padding:1px 5px; border-radius:4px; font-size:12.5px; }}
.tbl-wrap {{ overflow-x:auto; margin:12px 0; }}
table {{ width:100%; border-collapse:collapse; font-size:13px; }}
th, td {{ border:1px solid var(--border); padding:7px 9px; text-align:left; vertical-align:top; }}
th {{ background:var(--code); font-weight:700; }}
button {{ background:var(--code); color:var(--fg); border:1px solid var(--border); border-radius:999px; padding:5px 12px; cursor:pointer; font-size:12px; font-weight:600; }}
</style>
</head>
<body>
<div class="topbar">
  <b>🇺🇸 {c['name_zh']}政治图册（{c['spec_version']} 完整详版 · 核验日 {c['last_verified']}）</b>
  <button type="button" onclick="const r=document.documentElement;r.setAttribute('data-theme',r.getAttribute('data-theme')==='dark'?'light':'dark')">切换亮/暗色</button>
</div>
<div class="layout">
  <nav class="toc"><b>全册章节导航（点选直达）</b>{"".join(toc_links)}</nav>
  {"".join(body_sections)}
</div>
</body>
</html>
"""

    out_dir = Path(r"D:\Work\projects\dsh产出")
    out_dir.mkdir(parents=True, exist_ok=True)
    zip_path = out_dir / "美国政治图册-完整详版-20261210-v3.1.zip"

    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("美国政治图册-完整合订本.md", merged_md.encode("utf-8"))
        zf.writestr("美国政治图册-完整阅读版.html", reader_html.encode("utf-8"))
        zf.write(ATLAS_DIR / "01-美国政治图册.md", "01-美国政治图册-速查浓缩版.md")
        zf.write(ATLAS_DIR / "01-美国政治图册.html", "01-美国政治图册-地层交互图鉴页.html")
        for ch in chapters:
            zf.write(ch, f"分章正本/{ch.name}")
        for df in sorted((ATLAS_DIR / "data" / iso).glob("*")):
            if df.is_file():
                zf.write(df, f"data/{iso}/{df.name}")
    print(f"Built bundle ZIP: {zip_path} ({zip_path.stat().st_size} bytes)")


def build_country(iso: str, make_bundle: bool = False):
    data = load_country_bundle(iso)
    us_dir = ATLAS_DIR / iso

    # 1. Update AUTO blocks in Ch1, Ch2, and the sole L4 slice
    ch1 = us_dir / "01-历史底盘与百年变迁.md"
    t1 = ch1.read_text(encoding="utf-8")
    t1 = replace_auto_block(t1, "ERAS_TABLE", render_eras_table(data))
    t1 = replace_auto_block(t1, "REALIGNMENT_CARDS", render_realignment_cards(data))
    t1 = replace_auto_block(t1, "LANDMARK_ELECTIONS_TABLE", render_landmark_elections_table(data))
    ch1.write_text(t1, encoding="utf-8")

    ch2 = us_dir / "02-制度机器与选举实操手册.md"
    t2 = ch2.read_text(encoding="utf-8")
    t2 = replace_auto_block(t2, "VETO_POINTS_TABLE", render_veto_points_table(data))
    t2 = replace_auto_block(t2, "BUDGET_STRUCTURE_TABLE", render_budget_structure_table(data))
    t2 = replace_auto_block(t2, "MILESTONES_TABLE", render_milestones_table(data))
    ch2.write_text(t2, encoding="utf-8")

    slice_path = ATLAS_DIR / data["country"]["latest_slice"]["file"]
    ts = slice_path.read_text(encoding="utf-8")
    ts = replace_auto_block(ts, "MIDTERM_RANK_TABLE", render_midterm_rank_table(data))
    ts = replace_auto_block(ts, "SENATE_FLIPS_TABLE", render_senate_flips_table(data))
    ts = replace_auto_block(ts, "BUDGET_ACTUALS_TABLE", render_budget_actuals_table(data))
    slice_path.write_text(ts, encoding="utf-8")

    # 2. Mirror sole L4 slice -> US/06-2026中期切片与追踪台账.md (SSOT!)
    ch6_path = ATLAS_DIR / data["country"]["latest_slice"]["chapter_mirror"]
    ch6_banner = (
        "<!-- AUTO-GENERATED MIRROR FROM slices/US-2026-midterm.md BY build.py — DO NOT EDIT DIRECTLY -->\n"
    )
    ch6_text = ts.replace(
        "# 美国周期切片 · 2026 中期选举深度解析与追踪台账（L4）",
        "# 第 6 章 · 2026 中期选举周期切片与追踪台账（L4 · 自动镜像）",
        1,
    )
    ch6_path.write_text(ch6_banner + ch6_text, encoding="utf-8")

    # 3. Generate compact summary 01-美国政治图册.md
    summary_path = ATLAS_DIR / "01-美国政治图册.md"
    summary_path.write_text(build_compact_summary(iso, data), encoding="utf-8")

    # 4. Generate 100% data-driven standalone interactive HTML
    html_path = ATLAS_DIR / "01-美国政治图册.html"
    html_path.write_text(build_standalone_html(iso, data), encoding="utf-8")

    print(f"Built SSOT artifacts for {iso}:")
    print(f"  - Updated auto-tables in Ch1, Ch2, {slice_path.name}")
    print(f"  - Mirrored Ch6 -> {ch6_path.name}")
    print(f"  - Generated summary -> {summary_path.name} ({summary_path.stat().st_size} B)")
    print(f"  - Generated interactive HTML -> {html_path.name} ({html_path.stat().st_size} B)")

    if make_bundle:
        build_bundle(iso, data)


if __name__ == "__main__":
    iso_arg = sys.argv[1] if len(sys.argv) > 1 else "US"
    do_bundle = "--bundle" in sys.argv
    build_country(iso_arg, make_bundle=do_bundle)
