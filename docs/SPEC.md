# 古籍修复用纸跨语订料检索接口与数据契约

双语纤维术语 → 补纸物料索引与替代边 → 纤维性能边界 → 订料序列。同一查询固定读一个 SQLite 版本。配置表不变时，发布复用之前的模块版本；倒排只复制原有效切片并替换受影响的键。

## 业务请求

- `POST /api/order-stock` 接受 `query`、`scope`、`limit`、`facts` 及可选 `thread`。`query` 最长 480 个字符，结果量上限 20。样本业务字段为 `original_fiber`, `grain_requested`, `required_gsm`, `intake_at`, `min_stock_sheets`, `min_fiber_strength`, `minimum_wet_strength`。
- `POST /api/releases` 接受 `command`、`expected`、`reason`、按模块传递的 `operations`、`withdrawals` 或独立 `restore`。每项变更全量替换同键记录，`{"ref":"物料标识","delete":true}` 删除原记录。相同命令重试返回原回执；以同一标识提交不同内容返回 409。
- `GET /api/status` 返回已提交的版本号、当前模块摘要和最近 15 次发布。每条查询也记录版本、请求者和结果数量。有效期及窗口为 `[starts, ends)`，时间字段按 UTC 秒处理，样本用独立重放时钟。
- 结果信用度与候选筛选属于业务规则。主要文本通道以标题、别名和原文的命中权重结合当前可见集合的逆文档频率打分；另一条按业务字段独立召回。秩融合对每路第 r 位累加 `权重 / (常数 + r)`，同分按记录号。窗口、权限、禁用和版本条件仍能淘汰命中项。
- 库内释义命中的在库纸用尽（本库缺货）时，系统改用通用词表释义单独召回一路，不与库内释义混排。通用释义召回的在库纸须有替代依据（原书纤维沿替代边可达）并满足订料条件才出单；若两种释义指向不同纤维且原书用料未核实（请求未带 `original_fiber`），争议纸记 `fiber_dispute_hold` 暂不签发。词表换版后旧释义立即失效，只靠旧释义召回的纸不再出单。

## 发布表字段

| 模块表 | 职责 | 字段 |
|---|---|---|
| `bilingual_pulp` | 组合词条按业务域和有效期解析，再沿别名展开；被覆盖的通用词表释义留作本库缺货时的独立召回通道。 | `form`, `expansions`, `scope`, `priority` |
| `sheet_stock` | 维护倒排索引，并把业务域的独立召回与词语召回做秩融合。 | `label`, `group`, `field`, `keywords`, `location_code`, `quality`, `pulp_code`, `paper_gsm`, `grain`, `paper_family`, `sheet_at`, `stock_sheets`, `paper_square`, `paper_delay`, `fiber_strength`, `secondary_pulp`, `sheet_distance`, `patch_reach`, `paper_caliper`, `wet_strength`, `absorb_time`, `wood_ash`, `grain_angle`, `long_fiber`, `sheet_fold`, `edge_distortion`, `supplier_age`, `lot_variance`, `run_yield`, `drying_span` |
| `fiber_alias_graph` | 按双语公布的纸张整理链评估在库替代 | `origin`, `target`, `cost`, `cap` |
| `paper_tolerances` | 限值校验按克重、厚度区间保留安全余量 | `low`, `high`, `margin` |
| `grain_direction` | 偏短纤及修复方向遵循纸张纤维纹理 | `offers`, `requires`, `unknown` |
| `sheet_ancestry` | 选择纸坊现行批次并保留纸号谱系记录 | `field`, `ceiling`, `tenure` |
| `conservation_order` | 按交付门槛生成业务动作，附参考数据和诊断。 | `group_cap`, `min_score` |

## 异常与恢复

单行时间区间倒置、重复业务键、已删除记录重复删或同一作用域内规则重叠时，发布回执登记原因码，保留同批其他有效变更。
通过 `restore` 指向已提交版本，系统提交一个新的发布号。撤回登记及当前的权限或禁用表继续生效，可由发布者单独调整。
查询降级统一由相同业务路径输出。无匹配时 `result` 为空，`context.decision` 返回带 `no_action` 的结论。
