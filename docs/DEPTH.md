# 社区洗衣站周转特征换版运行约束

AI/ML - 搜索与推荐。观测版式和抵达时间 → 特征转换和缺测回退 → 洗衣站机时排序 → 建议版本。

## 功能模块

| 职责 | 执行动作 | 对外入口 | 源码 | 单元测试 |
|---|---|---|---|---|
| M1 洗衣需求 | 解释查询并核对词语范围 | `词典变更与查询` | `src/rinsequeue/wash_query/contracts.py` `src/rinsequeue/wash_query/phrases.py` `src/rinsequeue/wash_query/service.py` | `tests/test_wash_query.py` |
| M2 站点与设备目录 | 审核更正与索引条目 | `目录变更与回滚` | `src/rinsequeue/station_register/contracts.py` `src/rinsequeue/station_register/postings.py` `src/rinsequeue/station_register/service.py` | `tests/test_station_register.py` |
| M3 设备准入 | 核对权限与生效窗 | `限制变更与查询` | `src/rinsequeue/cycle_constraints/contracts.py` `src/rinsequeue/cycle_constraints/eligibility.py` `src/rinsequeue/cycle_constraints/service.py` | `tests/test_cycle_constraints.py` |
| M4 相邻站点召回 | 读取匹配与候选来源 | `rank-laundries` | `src/rinsequeue/nearby_stations/contracts.py` `src/rinsequeue/nearby_stations/matching.py` `src/rinsequeue/nearby_stations/service.py` | `tests/test_nearby_stations.py` |
| M5 机时特征兼容 | 核对可见的站点观测 | `观测变更与查询` | `src/rinsequeue/load_features/contracts.py` `src/rinsequeue/load_features/history.py` `src/rinsequeue/load_features/service.py` | `tests/test_load_features.py` |
| M6 周转等待排序 | 输出可执行的业务结果 | `rank-laundries` | `src/rinsequeue/turnaround/contracts.py` `src/rinsequeue/turnaround/selection.py` `src/rinsequeue/turnaround/service.py` | `tests/test_turnaround.py` |
| M7 到站建议 | 写入并回读版本凭据 | `GET /api/receipt/{id}` | `src/rinsequeue/station_advice/contracts.py` `src/rinsequeue/station_advice/audit.py` `src/rinsequeue/station_advice/service.py` | `tests/test_station_advice.py` |
| M8 半路续用裁决 | 凭旧回执在新查询时刻复算改站 | `POST /api/recheck/{id}` `recheck` | `src/rinsequeue/station_advice/recheck.py` `src/rinsequeue/desk.py` | `tests/test_recheck.py` |

## 已知边界与回归

| 登记号 | 条件 | 系统处理 | 实现 | 用例 |
|---|---|---|---|---|
| TRAP-19 | 同短语的候选规则竞争 | 按明确优先级与稳定标识选择 | `src/rinsequeue/wash_query/phrases.py` | `tests/test_wash_query.py::TestQueryUnderstanding::test_overlapping_dictionary_priority_is_deterministic` |
| TRAP-23 | 邻接窗口共用一个时点 | 开始计入且结束排除 | `src/rinsequeue/cycle_constraints/eligibility.py` | `tests/test_cycle_constraints.py::TestEligibilityRules::test_adjacent_window_does_not_block` |
| TRAP-26 | 两个草稿基于同一世代同时签发 | 按事务内的世代比较拦截迟到提交 | `src/rinsequeue/operations.py` | `tests/test_register_workflow.py::TestRegisterWorkflow::test_two_prepared_changes_do_not_overwrite_each_other` |
| TRAP-35 | 授权条件过滤后没有可用条目 | 空集合不计排名与关联词 | `src/rinsequeue/nearby_stations/service.py` | `tests/test_nearby_stations.py::TestCandidateDiscovery::test_empty_acl_mask_produces_no_rank_scores` |
| TRAP-42 | 已采样数据在请求完成后才到达 | 同时检查时间窗与观测可见时点 | `src/rinsequeue/load_features/history.py` | `tests/test_load_features.py::TestObservations::test_excludes_future_and_late_observation` |
| TRAP-43 | 没有相关词项时计算权重 | 空召回给明确结果 | `src/rinsequeue/nearby_stations/matching.py` | `tests/test_nearby_stations.py::TestCandidateDiscovery::test_no_relevant_token_yields_empty_lexical_index` |
| TRAP-45 | 全角字符和组合重音混排 | 存储到原文字符区间的映射 | `src/rinsequeue/wash_query/phrases.py` | `tests/test_wash_query.py::TestQueryUnderstanding::test_normalized_phrase_keeps_original_unicode_span` |
| TRAP-50 | 通道的原始得分尺度不同 | 按名次归并保留来源 | `src/rinsequeue/nearby_stations/matching.py` | `tests/test_nearby_stations.py::TestCandidateDiscovery::test_lane_scale_invariant_and_derived_from_ranks` |
| TRAP-53 | 长短查询混跑导致上下文串扰 | 每次检索单独处理请求的候选与上下文 | `src/rinsequeue/nearby_stations/service.py` | `tests/test_nearby_stations.py::TestCandidateDiscovery::test_mixed_query_sequence_does_not_poison_the_recall` |
| TRAP-54 | 授权窗口或上游版本变化 | 拒绝旧回执的回读与复用 | `src/rinsequeue/station_advice/audit.py` | `tests/test_station_advice.py::TestReceiptGuard::test_reverification_rejects_changed_document_window` |
| TRAP-56 | 半路改站时把换版后迟到的观测计入预测 | 复算沿用查询时刻上界，迟到样本不可见；旧回执原样保留，复算独立固化 | `src/rinsequeue/station_advice/recheck.py` `src/rinsequeue/load_features/history.py` | `tests/test_recheck.py::TestContinuationRecheck::test_late_arriving_observation_is_excluded_from_recheck_prediction` |
| TRAP-57 | 原站预计赶不上约定开洗时限仍被续用 | 按绝对开洗时刻与时限对比，赶不上即停用原建议 | `src/rinsequeue/station_advice/recheck.py` | `tests/test_recheck.py::TestRecheckJudgement::test_missed_deadline_marks_original_stopped` |
