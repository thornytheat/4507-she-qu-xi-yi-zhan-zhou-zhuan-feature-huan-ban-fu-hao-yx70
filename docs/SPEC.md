# 接口与运行数据

## 业务链路

观测版式和抵达时间 → 特征转换和缺测回退 → 洗衣站机时排序 → 建议版本。分离占用百分比与空闲机台信号；源延迟、字段换单位及过期样本触发有来源的回退。当业务集合为空时，响应包含结构化裁决与空的 `station_queue` 列表。业务查询以当前进程时钟为上界。

- 查询请求字段有 `id`、`text`、`at`、`start`、`stop`、`limit`、`region`、`filters`。时刻用 UTC Unix 秒表示。`start` 计入，`stop` 排除。`id` 在同一库中唯一。回执随业务版本或受限文书的可见窗口变化而失效。
- 名录列包括 `key`、`title`、`content`、`aliases`、`region`、`family`、`source`、`starts`、`ends`、`roles` 和 `attrs`。业务属性为 `district`、`drums`、`manual_open`、`accessible_drums`、`walk_metres`、`cycles`、`largest_drum_kg`、`operator_payment`、`shift_power`。字段类型、检索通道权重与时效窗见 `configs/operations.json`。
- 观测版式为 `occupancy.v1`（busy_pct）、`cycle.v2`（active_drums、free_drums、rinsing、open_machine_minutes）。只有采样与到达均不晚于查询的样本可参与计算。无有效观测时按下游规则读取保守登记值，来源随结果返回。
- 续用复算：居民照回执出门后，可凭既有回执标识在新的查询时刻 `POST /api/recheck/{id}`（CLI：`recheck <id> --file <json>`）复算。系统读取签发时固化的原始请求，用当前生效版次（含换版后的机台特征）重新预测开洗时间，返回 `continuation` 裁决。采样或到达晚于复算查询时刻的观测仍不得计入当次预测。原始回执一经签发原样保留、可复现，复算结果以独立回执标识 `<id>:recheck:<at>` 另行固化；同一回执同一时刻重复提交幂等回放。
- 续用裁决：以请求窗口起点加 `max_wait`（缺省 40 分钟）为约定开洗时限，逐站给出绝对 `estimated_start_at` 与 `deadline_at`。原站已不在队列返回 `ORIGINAL_STATION_UNAVAILABLE`；原站仍在但预计开洗晚于时限返回 `ORIGINAL_STATION_DEADLINE_MISSED`，两者 `continue_original=false` 并停用原建议、必要时给出改站推荐；原站仍赶得上时限返回 `ORIGINAL_STATION_RETAINED`，`continue_original=true`。`binding.edition_changed` 标示复算所用版次与签发时是否不同。
- 词典条目声明触发词 `from`、目标词 `to`、`replace` 或 `expand`、优先级与可选地区、事项、时间范围。改写帧将原文字位持久绑定到查询回执。
- 限制按登记号、范围、来源、类别或区域命中。受限资料同时需要身份符合 `roles` 与当前操作范围授权。历史 `at` 只适用于非保密业务，保密问答始终检查当前有效文书。

## 写入与恢复

使用 `stage --file <json>` 或 `POST /api/changes/stage` 提交 `ticket`、`channel`、`base` 与 `operations`。`channel` 可为 `catalog`、`dictionary`、`policy`、`signals`。行级拒绝返回原因。`publish` 使用 `ticket` 和 `effective` 签发有效行。`cancel` 使用 `ticket` 放弃未发布草稿。`rollback` 使用新的 `ticket`、`base`、较早的 `target` 和 `effective` 生成补偿版本。已撤销的目录标识持续保留墓碑，重新签发须使用新标识。相同变更重试返回相同的发布结果，旧基础世代无法覆盖新数据。

查询和回执在 SQLite 事务内绑定索引、词典、限制与观测。`GET /api/editions` 可查看历史与投影摘要。`SERVICE_OPERATOR_KEY` 配置变更接口的 Bearer 凭据。`SERVICE_READERS` 采用 `{"<token>":{"name":"<id>","roles":["<role>"]}}`，无凭据按通用身份处理。CLI 的身份文件供本机维护使用。

回执 `trace` 内固化 `issued_at`、`result_digest` 与签发请求的规范 JSON（`request`）。续用复算依赖该固化请求重放；未带 `request` 的历史回执返回 `RECEIPT_NOT_RECHECKABLE`。回读凭据沿用 `SERVICE_READERS` 身份，回执仅对签发身份可见。
