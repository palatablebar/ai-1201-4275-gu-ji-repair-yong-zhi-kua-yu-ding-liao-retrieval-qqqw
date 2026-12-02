# 规则和回归索引

## 功能模块

| 模块 | 使用者动作 | 入口 | 核心文件 | 回归测试 |
|---|---|---|---|---|
| M1 bilingual_pulp | 组合词条按业务域和有效期解析，再沿别名展开。 | `bilingual_pulp.service` | `src/repairpaper/bilingual_pulp/rewrite.py` `src/repairpaper/bilingual_pulp/contracts.py` | `tests/test_bilingual_pulp.py` |
| M2 sheet_stock | 维护倒排索引，并把业务域的独立召回与词语召回做秩融合。 | `sheet_stock.service` | `src/repairpaper/sheet_stock/retrieval.py` `src/repairpaper/sheet_stock/contracts.py` | `tests/test_sheet_stock.py` |
| M3 fiber_alias_graph | 按双语公布的纸张整理链评估在库替代 | `fiber_alias_graph.service` | `src/repairpaper/fiber_alias_graph/transitions.py` `src/repairpaper/fiber_alias_graph/contracts.py` | `tests/test_fiber_alias_graph.py` |
| M4 paper_tolerances | 限值校验按克重、厚度区间保留安全余量 | `paper_tolerances.service` | `src/repairpaper/paper_tolerances/decisions.py` `src/repairpaper/paper_tolerances/contracts.py` | `tests/test_paper_tolerances.py` |
| M5 grain_direction | 偏短纤及修复方向遵循纸张纤维纹理 | `grain_direction.service` | `src/repairpaper/grain_direction/decisions.py` `src/repairpaper/grain_direction/contracts.py` | `tests/test_grain_direction.py` |
| M6 sheet_ancestry | 选择纸坊现行批次并保留纸号谱系记录 | `sheet_ancestry.service` | `src/repairpaper/sheet_ancestry/decisions.py` `src/repairpaper/sheet_ancestry/contracts.py` | `tests/test_sheet_ancestry.py` |
| M7 conservation_order | 按交付门槛生成业务动作，附参考数据和诊断。 | `conservation_order.service` | `src/repairpaper/conservation_order/publication.py` `src/repairpaper/conservation_order/contracts.py` | `tests/test_conservation_order.py` |

## 边界回归

| 编号 | 业务边界 | 处理位置 | 测试 |
|---|---|---|---|
| TRAP-54 | 更新词条后下一次检索使用新展开。 | `src/repairpaper/bilingual_pulp/rewrite.py` | `tests/test_bilingual_pulp.py::TestBusinessRules::test_replacement_drops_previous_expansion` |
| TRAP-50 | 两个召回通道用名次合并，重复候选未重复占位。 | `src/repairpaper/sheet_stock/retrieval.py` | `tests/test_sheet_stock.py::TestBusinessRules::test_reciprocal_ranking` |
| TRAP-42 | 未来版本及撤回记录被排除。 | `src/repairpaper/sheet_stock/retrieval.py` | `tests/test_sheet_stock.py::TestBusinessRules::test_visibility_clock` |
| TRAP-43 | 没有可交付候选时给出空动作和原因。 | `src/repairpaper/conservation_order/publication.py` | `tests/test_conservation_order.py::TestBusinessRules::test_empty_decision` |
| TRAP-53 | 同条业务记录重放时其他写请求不会改写结果；重排在预期版本中确定。 | `src/repairpaper/desk.py` | `tests/test_release_lifecycle.py::TestReleaseLifecycle::test_request_does_not_inherit_previous_candidates` |
| TRAP-26 | 两个调用方不能用同一旧版本各自推进发布。 | `src/repairpaper/desk.py` | `tests/test_release_lifecycle.py::TestReleaseLifecycle::test_stale_revision_does_not_publish` |
| TRAP-14 | 同一批内重复业务键被一并隔离。 | `src/repairpaper/bilingual_pulp/service.py` | `tests/test_bilingual_pulp.py::TestBusinessRules::test_reject_duplicate_references` |
| TRAP-20 | 存在环时只保留已经确定的最短合法路径。 | `src/repairpaper/fiber_alias_graph/transitions.py` | `tests/test_fiber_alias_graph.py::TestBusinessRules::test_transfer_cycle` |
| TRAP-36 | 封顶等于下限时计算有效余量，禁止除零。 | `src/repairpaper/paper_tolerances/decisions.py` | `tests/test_paper_tolerances.py::TestBusinessRules::test_degenerate_capacity_range` |
| TRAP-61 | 本库缺货时通用释义作为独立召回通道，不与库内释义混排。 | `src/repairpaper/sheet_stock/retrieval.py` | `tests/test_sheet_stock.py::TestBusinessRules::test_general_reading_recalled_when_library_out_of_stock` |
| TRAP-62 | 两种释义指向不同纤维且原书用料未核实，争议纸暂不签发。 | `src/repairpaper/sheet_stock/retrieval.py` | `tests/test_sheet_stock.py::TestBusinessRules::test_disputed_fiber_held_until_original_verified` |
| TRAP-63 | 词表改版使旧释义失效后，只靠旧释义召回的纸不再出单。 | `src/repairpaper/bilingual_pulp/rewrite.py` | `tests/test_release_lifecycle.py::TestGlossaryFallbackLifecycle::test_general_reading_signs_held_and_retired` |
