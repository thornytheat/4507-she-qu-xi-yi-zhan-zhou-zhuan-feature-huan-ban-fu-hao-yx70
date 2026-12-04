# 值班复核

当社区共享洗衣运营员需要复核洗衣站即时周转请求时运行 `PYTHONPATH=src python3 -m rinsequeue demo --dirty`。先看初次响应中的 `editions`，再核对变更单的 `accepted`、`rejected` 与重开后的业务结果。`previous_receipt` 为 `RECEIPT_EXPIRED` 时，应使用新回执。

`sample_data/` 含工作初始状态、对应的查询及后续更正。可在本地复制更正单中的 `payload` 为 JSON 文件，通过对应 CLI 子命令重新演练。某些观察值采样较新但到达较迟，复核时使用查询时点可见的值。

## 半路续用复核

居民照回执出门、特征换版后，用 `recheck <回执标识> --file sample_data/recheck_request.json`（或 `POST /api/recheck/{id}`）复算这趟要不要改站。回执 `continuation.continue_original` 为 `false` 时停用原建议：`ORIGINAL_STATION_UNAVAILABLE` 表示原站已不在当前队列，`ORIGINAL_STATION_DEADLINE_MISSED` 表示原站预计开洗晚于约定时限（窗口起点加 `max_wait`）；`ORIGINAL_STATION_RETAINED` 表示可继续沿用。`binding.edition_changed` 为 `true` 说明换版后预测已与签发时不同，`forecasts` 给出各站绝对开洗时刻与时限。复算结果以 `<id>:recheck:<at>` 为新回执标识，可经 `GET /api/receipt/{id}` 回读，重复提交幂等。
