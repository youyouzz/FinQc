# 跨专题研究与复核

中国公报负责官方实绩与修订，宏观位置负责市场历史分位和警报，长期研究负责按期复核问题。三个入口通过**对象 id、报告引用和事件 id** 共用证据。运行任一入口都不会自动启动另外两份报告。

## 加一个研究对象

先从仓库根目录查已有对象。以下命令只读取公开定义。

```bash
.venv/bin/python -m finqc.features.subjects shfe:al
.venv/bin/python -m finqc.features.subjects cn:mof_fiscal.fiscal_revenue
.venv/bin/python -m finqc.features.subjects factor:mp_pol_real_ff
.venv/bin/python -m finqc.features.subjects --kind benchmark
```

| 想增加什么 | 维护位置 | 如何关联 |
|---|---|---|
| 证券、期货、商品月均价或公开对照基准 | [instruments.toml](../finqc/features/instruments.toml) 与[标的手册](long-term-research.md#标的与跨期跟踪) | 上期所铝 `shfe:al` 和世界银行铝价 `wb:aluminum` 可归入 `benchmark:aluminum`，保留各自单位和日期 |
| 官方指标 | [公报定义](../finqc/ingest/china/)及取数、校验和按时点读取 | 生成 `cn:<feed>.<field>`，按模块关联到 `topic:cn_<module>` |
| 宏观因子 | 对应地区的 `finqc/features/macro_position_*.py` | 使用 `factor:<id>` 跟踪，原报告保留计算版本 `id@version` |
| 多处共用的原始列 | [macro_inputs.py](../finqc/features/macro_inputs.py) | 按来源、序列、列名关联。某列已有商品 id 时沿用该 id |
| 每期宏观跟踪 | [指标、派生计算与专题](../finqc/features/macro_watch.py)和[复核及摘要](../finqc/research/macro_watch.py) | 公报用 `FIELDS`，同份公报派生项用 `CALCULATIONS`，市场序列用 `MARKETS`。专题包含 `topic:global_rates` 和 `topic:us_fiscal`，周报重点列在 `HEADLINES` |
| 本机专题、行业或额外关系 | 本机观察池的可选 `research` 字段 | 用 `topic:`、`industry:` 和直接关联表达研究范围 |

[subjects.py](../finqc/features/subjects.py) 从这些定义生成目录。进入目录不会增加下载或例行检查。希望每期获取行情的证券仍需按标的手册登记。添加本机行业时，只把下面的字段合并到 `data/private/research/universe.private.json`，保留现有 `as_of` 和分组。示例只用公开信息。

```json
{
  "research": {
    "subjects": [
      {"id": "industry:metals", "name": "有色金属", "related": ["benchmark:aluminum"]}
    ],
    "links": [["industry:metals", "cn:mof_fiscal.fiscal_revenue"]]
  }
}
```

## 找到可引用的报告

```bash
.venv/bin/python -m finqc.research.report_index --subject cn:mof_fiscal.fiscal_revenue
.venv/bin/python -m finqc.research.report_index --skill macro-position --as-of 2026-12-24T10:00:00+08:00
.venv/bin/python -m finqc.research.report_index --ref '<上一条查询返回的完整 ref>'
```

[索引](../finqc/research/report_index.py)按实际生成时间倒序列出结果。默认只查数据根下公开的中国综合及专题报告、宏观位置报告。仅在本机明确加 `--include-research` 才纳入长期研究快照。不会检索家庭复盘。自定义宏观位置 `--out` 在标准布局之外时，沿用原路径查看。

- 引用固定版本的 `ref`，保留日期、范围、版本、相对路径和摘要。中国报告取 `report.ref`，宏观位置取本次 `manifest.json` 的 `ref`。别把可变化的 `latest.md` 当作固定证据。
- [PIT 读取](../finqc/features/pit.py)核对生成时间、文件时间、观察截止日和内容摘要。损坏、缺件、软链接或截止时尚不可见的报告都会跳过。索引不重写旧档，缺少新版清单的历史文件仍按原路径查看。
- 新引用与自动复核只接收当期报告。以上海自然日计，宏观位置最多相隔 7 天，中国公报最多 35 天。历史回放只作查阅。底层数据的公布、实际取得和过期规则另行检查。
- 每个范围取最新报告。多个范围覆盖同一对象时，以较新的覆盖为准，包括缺数和过期。没有有效报告就保留缺口。公开报告不包含本机研究问题。

## 从公报开题，在周报复核

用户明确要求跟踪时，可用同一范围最新的公开报告开题。将示例中的 `report_ref` 替换为上一步查得的原值。普通查询、预览、补写和历史回放不新增记录。

```bash
.venv/bin/python -m finqc.research.tracking append <<'JSON'
{
  "report_ref": "<当期中国公报的 ref>",
  "subject_id": "cn:mof_fiscal.fiscal_revenue",
  "question": "下一期收入增速是否延续本期方向？",
  "thesis": "单期变化还需下一期同口径数据验证",
  "watch": ["factor:mp_pol_real_ff"],
  "next_event": "下一期财政收支公报"
}
JSON
```

1. `append` 仅读取和校验。正式登记时用相同输入运行 `append --write`，保存正式返回的 `id`。用 `report_ref` 时对象必须出现在报告中，`watch` 只接受公开对象。本机专题或行业以最新研究目录名 `snapshot` 开题，使用该期的对象清单。两种入口二选一。
2. 新一期快照的 `research.reports` 固定证据版本，`research.events` 列新增变化。公报按来源和版本识别补录或修订。公报事件的 `same` 按字段列出同一期里数值相同的其他版本。只有上一份报告用的正是其中一版，才不再提示这个字段，所以旧期只补字段时一般只提示新补的字段，数值修订仍会提示。上次用的是另一期、版本链不全或历史版本读不出时，照常提示，可能重复一次。宏观位置保留符合条件的极端项和已开启的警报。事后数据、C 级、过期和缺失读数不触发。相同事件持续出现时不重复提醒。`research.active` 只列本期有效报告支持的事件，`research.memory` 记住每个事件最近一次确认的日期。没有新报告、只报了部分地区、读数过期或历史不足时，原有警报和极端项进 `unobserved`，不代表已经解除。以后再次看到进 `reobserved`，不算新事件。只有报告能判断且条件不再成立才进 `closed`，此后重现才重新提醒。因子升版本后按新事件处理。旧报告的警报编号末尾带开始日期，读入时去掉，视为同一警报。报告内容与索引校验过的不一致或结构读不懂时，相关事件都算未观察到。
3. 在 `tracking.pending` 看 `original`、`citations` 和公开报告的 `triggers`。行情和库存提醒列在 `alerts`，[送达范围和到期规则](long-term-research.md#标的与跨期跟踪)见运行手册。本地数据变化另列在 `macro_updates`，按键查 `macro_watch.rows`，同一公报版本已触发公开提醒时合并。只跟踪企业所得税用 `cn:mof_fiscal.corporate_tax`，需要整个税收专题用 `topic:cn_tax`，也可通过 `watch` 关注利率等其他专题。提醒只安排核查，论点与结案状态须另行判断。文字形式的 `next_event` 仍需人工查证。
4. 用 `.venv/bin/python -m finqc.research.tracking history --subject cn:mof_fiscal.fiscal_revenue` 查原判断，关注这个对象的问题也会列出。跟进时沿用 `subject_id`，以最新研究目录名作 `snapshot`，用 `follows` 指向该问题最新记录。可用 `references` 数组附上该快照截止时可见的公开报告引用，填写 `thesis`、`actual`、`deviation` 和 [状态](long-term-research.md#追加和复盘)。旧版 `instrument_id` 及原记录仍可用。

追踪记录独占追加在本机研究区。以公开报告开题时文件在研究区根目录，以快照登记时在对应期次目录。不要写入账户、持仓或交易资料。

## 维护共用算法和采集

- [原始列定义](../finqc/features/macro_inputs.py)统一公布滞后及是否会修订。历史分位研究允许标注事后数据，严格时点读取保持首次取得前不可见。指标口径和投票资格由各研究模块决定。
- [基础统计](../finqc/features/basic_stats.py)提供并列值按一半计的分位，以及相对变化和百分数变化。各模块选择各自的历史窗口和基期。过期统一从观察期末计算，天数由 `macro_inputs.max_age` 按公布滞后和频率给出，中国公报用 `BULLETIN_MAX_AGE`。宏观位置的天数还决定哪些历史月末计入分位，在该模块单独维护。
- [采集计划](../finqc/ingest/macro.py)只请求指定的来源和序列组合。`jobs/long_term.sh --sync` 为日常更新与随后刷新生成同一个批次号。按序列加锁，仅在同根目录、同批次、最近一次抓取成功且最新版本通过结构与内容校验时[复用](../finqc/ingest/macro_batch.py)。批次最多 6 小时。手工刷新默认独立抓取。行数不足上一版九成、末日倒退，或必填列变空、倒退、在共同时间段内丢掉上一版一成以上的值时拒绝入库，新增的日期不能抵消，旧版继续可用。必填列见 `macro.REQUIRED`，其余列变少只记在 `fetch.jsonl` 的 `lost`。中国公报沿用专门的到期检查和写锁。
