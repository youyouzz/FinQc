"""Industrial reporting must use the comparisons published with each bulletin."""

from datetime import datetime, timedelta

from finqc.features import pit, subjects
from finqc.ingest.china import FEEDS, select, storage
from finqc.research import china_macro as cli
from finqc.research import china_report as report

NOW = datetime(2026, 12, 26, 12, tzinfo=storage.LOCAL)


def row(values, published="2026-12-15"):
    return {
        "url": "https://www.stats.gov.cn/sj/zxfb/",
        "published": published,
        "values": values,
    }


def profits():
    values = {
        "profit_ytd": 420,
        "profit_ytd_yoy": 5,
        "profit_yoy": -2.3,
        "profit_mining_ytd": 73,
        "profit_mining_ytd_yoy": 5,
        "profit_manufacturing_ytd": 312,
        "profit_manufacturing_ytd_yoy": 1.2,
        "profit_utilities_ytd": 35,
        "profit_utilities_ytd_yoy": -2,
        "receivable_days": 72.2,
        "receivable_days_yoy_change": 1.4,
        "inventory_days": 21.2,
        "inventory_days_yoy_change": -0.6,
        "profit_margin": 6.3,
        "profit_margin_yoy_change": 0.17,
    }
    for i in range(6, 47):
        key = f"profit_{i:02}_ytd"
        values[key] = 10
        if i != 25:
            values[key + "_yoy"] = 0
    values["profit_39_ytd_yoy"] = 100
    return values


def test_industry_topic_has_a_chinese_name():
    assert subjects.catalog()["topic:cn_industry"]["name"] == "中国工业企业"


def test_industry_chapter_uses_published_yoy_and_excludes_missing_bases():
    data = {
        "nbs_profit": {
            "2025-10": row({"receivable_days": 69.8, "profit_ytd": 300}),
            "2026-10": row(profits(), "2026-11-27"),
        },
        "nbs_output": {
            "2026-11": row(
                {
                    "crude_steel": 32,
                    "crude_steel_yoy": 0,
                    "crude_steel_ytd": 320,
                    "crude_steel_ytd_yoy": 1.9,
                    "output_yoy": 3.7,
                    "industries_total": 41,
                    "industries_growing": 23,
                    "products_total": 620,
                    "products_growing": 350,
                }
            )
        },
        "nbs_capacity": {"2026-Q3": row({"capacity": 70, "capacity_yoy_change": -2.5})},
        "nbs_pmi": {"2026-11": row({"pmi": 50.1, "pmi_input_prices": 45})},
    }
    md, sections = report.render(select("industry"), data, {}, "2026-12-26")
    assert md.count("## 工业企业") == 1 and len(sections) == 4
    assert "统计期 **2026-10**" in md and "2026-11-27 发布" in md
    assert "应收账款平均回收期|72.2天|+1.4天" in md and "+3.44%" not in md
    assert "产成品存货周转天数|21.2天|-0.6天" in md
    assert "利润总额（累计）|420亿元|+5%" in md and "利润总额（当月）|—|-2.3%" in md
    assert "营业收入利润率（累计）|6.3%|+0.17个百分点" in md
    assert "采矿业|73.0|17.4%|+5%" in md and "公用事业|35.0|8.3%|-2%" in md
    assert "电子|10.0|2.4%|+100%|+1.25|" in md
    assert "原材料制造（不含燃料加工）|60.0|14.3%|—|+0.00|" in md
    assert "石油、煤炭及其他燃料加工业|10.0|—|未列可比同比|—|" in md
    assert "2025-10 未取得可确认的当月利润同比" in md
    assert "其他制造（含修理、废弃资源）|30.0" in md
    assert "|未列拉动的组（石油、煤炭及其他燃料加工业）及舍入差|+2.0|" in md
    assert "粗钢（万吨）|32|0%|320|+1.9%" in md and "23/41" in md and "350/620" in md
    assert "未季调" in md and "工业|70%|-2.5" in md
    assert (
        "### 制造业调查" in md and "主要原材料购进价格|45" in md and "不参与合成" in md
    )
    assert "机械基线" not in md
    assert (
        report.render(select("industry"), data, {}, "2026-12-26", cached=sections)[0]
        == md
    )


def test_profit_groups_are_disjoint_and_invalidate_only_profit_cache(monkeypatch):
    assert sorted(
        code for group in report.PROFIT_GROUPS.values() for code in group
    ) == [str(i) for i in range(13, 44)]
    assert report.PROFIT_GROUP_VERSION == "nbs_profit_groups@2"
    assert report.PROFIT_GROUPS["石油、煤炭及其他燃料加工业"] == ("25",)
    assert len(report.PROFIT_GROUPS["消费品"]) == 13
    assert report.PROFIT_GROUPS["电子"] == ("39",)
    assert len(report.PROFIT_GROUPS["其余装备"]) == 7

    def versions():
        return cli._fingerprints(select("industry"), {}, "2026-12-26")

    before = versions()
    monkeypatch.setattr(report, "PROFIT_GROUP_VERSION", "nbs_profit_groups@3")
    after = versions()
    assert [k for k in before if before[k] != after[k]] == ["nbs_profit"]


def test_unusable_base_and_missing_amount_stay_blank():
    v = profits()
    v["profit_39_ytd_yoy"] = -100
    del v["profit_41_ytd"]
    text = "\n".join(report._profit_distribution(v))
    assert "电子|10.0|2.4%|-100%|—|" in text and "及舍入差|" not in text
    assert "其他制造（含修理、废弃资源）|—|—|—|—|" in text


def test_the_paragraph_on_unrated_divisions_fits_the_table_above_it():
    named = (
        "\n制造业里原表未列可比同比的行业：石油、煤炭及其他燃料加工业。所在的组拉动留空，"
    )
    *rows, method, unrated = report._profit_distribution(profits())
    assert rows[-1].startswith("|未列拉动的组") and not rows[-1].endswith("|—|")
    assert "末行的金额是尾差" in method
    assert unrated == named + "该组全部行业的增量都在末行。"

    # Without one amount there is no last row, without the total's growth it has no pull.
    for lost in ("profit_41_ytd", "profit_ytd_yoy"):
        v = profits()
        del v[lost]
        *rows, method, unrated = report._profit_distribution(v)
        assert rows[-1].endswith("|—|") and "末行" not in method
        assert unrated == named + "本期不列拉动的余数，该组的增量没有单独列出。"


def test_the_rest_of_the_profit_table_names_whole_groups():
    v = profits()
    for code in ("12", "31", "39"):
        v.pop(f"profit_{code}_ytd_yoy", None)
    v["profit_12_ytd"] = 0.5
    *_, method, unrated = report._profit_distribution(v)
    text = "\n".join(report._profit_distribution(v))
    # One steel division without a rate blanks its whole group, so the group is named.
    assert "|原材料制造（不含燃料加工）|60.0|14.3%|—|—|" in text.replace("　", "")
    assert "|电子|10.0|2.4%|未列可比同比|—|" in text.replace("　", "")
    last = next(line for line in text.splitlines() if "舍入差|" in line)
    assert last.startswith(
        "|未列拉动的组（原材料制造（不含燃料加工）；石油、煤炭及其他燃料加工业；电子）及舍入差|"
    )
    assert "全部行业" in method and "上年同期亏损" not in text
    # Mining has its own published growth: a mining division without one is not in the rest.
    assert "其他采矿业" not in text and "黑色金属冶炼和压延加工业；" in unrated


def test_the_rest_of_a_complete_profit_table_is_rounding_only():
    v = profits() | {"profit_25_ytd_yoy": 0}
    text = "\n".join(report._profit_distribution(v))
    assert "\n|舍入差|" in text and "未列" not in text.split("\n分组")[0]


def test_industry_cli_preview_and_history(tmp_path):
    feed = "nbs_output"
    values = {"cement_ytd": 72, "cement_ytd_yoy": 2.5}
    record = dict(
        row(values, "2026-03-16"),
        id=1,
        period="2026-02",
        feed=feed,
        seen=NOW.isoformat(),
    )
    storage.write_vintage(tmp_path, feed, FEEDS[feed], {"2026-02": record}, NOW)
    args = cli.parse(
        ["analysis", "--preview", "--module", "industry", "--data-dir", str(tmp_path)]
    )
    result = cli.execute(args, NOW)
    assert result["requests"] == 0 and result["indicators"] == 2
    assert "1—2 月合并发布" in result["report"]["markdown"]
    assert "水泥（万吨）|—|—|72|+2.5%" in result["report"]["markdown"]
    assert not pit.china_releases([feed], NOW - timedelta(seconds=1), root=tmp_path)
    args.as_of = (NOW - timedelta(days=1)).date()
    past = cli.execute(args, NOW)
    assert feed in past["no_snapshot"] and "72|" not in past["report"]["markdown"]
    assert not (tmp_path / "ledger").exists() and not (tmp_path / "reports").exists()
