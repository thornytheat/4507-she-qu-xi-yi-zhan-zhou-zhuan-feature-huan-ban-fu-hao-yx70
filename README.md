> 本地环境准备见 [RUNNING.md](RUNNING.md)。当前执行环境不提供 Docker，不要先尝试 `docker compose`。

# 社区洗衣站周转特征换版

社区共享洗衣运营员处理洗衣站即时周转请求，从本地业务登记册得到按可用机时和可信兜底编排的可到站队列。分离占用百分比与空闲机台信号；源延迟、字段换单位及过期样本触发有来源的回退。

## 本地操作

Python 3.11 标准库即可运行。命令输出 JSON。首次使用可以先跑包含一次状态变更的完整流程。

```sh
export PYTHONPATH=src
python3 -m rinsequeue demo --dirty
python3 -m unittest discover -s tests -v
```

`demo` 使用独立临时库。`--dirty` 接收无效条目、发布有效增量并重新读库，返回两次查询、变更单和旧回执结果。日常使用可保留状态并逐条提交。

```sh
python3 -m rinsequeue seed
python3 -m rinsequeue rank-laundries --file sample_data/request.json --use-sample-reader
python3 -m rinsequeue recheck opening-request --file sample_data/recheck_request.json --use-sample-reader
python3 -m rinsequeue editions
```

`recheck <回执标识>` 复算这趟要不要改站：读取签发时固化的请求，用换版后的机台特征在新查询时刻重新预测开洗时间，原站赶不上约定开洗时限即停用原建议。迟到观测不计入，旧回执原样保留，复算结果以独立回执固化并可回读。

## HTTP 服务

```sh
docker compose up --build -d
curl -fsS http://127.0.0.1:18206/healthz
curl -fsS http://127.0.0.1:18206/routes
docker compose exec -T app python3 -m rinsequeue demo --dirty
docker compose exec -T app python3 -m unittest discover -s tests -v
docker compose down
```

`POST /api/rank-laundries` 接收与 CLI 相同的查询 JSON。`POST /api/recheck/{id}` 凭既有回执在新查询时刻复算续用裁决。`/api/receipt/{id}` 回读证据。Compose 的 `register` 卷保留登记册与回执。变更动作、输入约束和访问凭据说明见 [接口与运行数据](docs/SPEC.md)。
