# 社区配音教室排练耳返服务

服务用逐拍整数样本记录双话筒排练。带课人开场，值班员按拍交伴奏和收音，学员各自领取节目帧并实播，带课人收课复听。样本单位是每拍一个有符号整数振幅。运行需要 Python 3.11 标准库，无需设备。

```sh
python3 -B check_project.py
python3 -B -m tests.rehearsal
```

标准回归入口运行 `tests` 包的完整 unittest 套件。演示启动两个环回服务，使用独立临时库走开场、交样、发放、入站、断源、迟选、实播和复听，最后输出实际结果。也可单独运行 `python3 -B -m unittest discover`。

## 启动服务

在项目目录初始化两份不同的 SQLite 文件。重复初始化保留既有片段、开场、采样、发帧、选择、实播状态、首执和收课件。样例来自 `data/scripts.json`。

```sh
python3 -B -m session.runtime init --source-db source.sqlite --monitor-db monitor.sqlite
python3 -B -m session.runtime source --db source.sqlite --monitor-db monitor.sqlite --port 8101
python3 -B -m session.runtime monitor --db monitor.sqlite --port 8102
```

在不同终端运行源台与席端。监听地址为 `127.0.0.1`。两份库是本地 SQLite 普通文件，保持默认回滚日志模式。源台开场时将同一固定约定写入两份库。席端启动只需要自己的库。入站采用调用方转交节目包的方式，可异序投递。收课和原号复领走席端。

## 请求与结果

POST 接受 UTF-8 JSON 对象。GET 使用查询参数。示例场次 `class-1` 使用 `duet` 片段、`mic-a` 和 `mic-b` 两支话筒、`A` 和 `B` 两席。标识使用非空字符串，样本使用 JSON 整数。拍界和输出排列以开场约定为准。

| 服务 | 请求 | 参数与结果 |
| --- | --- | --- |
| 源台 | `POST /lessons` | `lesson_id`、`script_id`、两支不同的 `microphones` 和非空 `seats` 数组。返回固定拍界、伴奏路和名单。场次同参重投沿用原件，异参冲突。 |
| 源台 | `GET /backing` | `lesson_id`。返回 `samples`，每项均为可直接提交的伴奏交样请求。 |
| 源台 | `POST /samples` | `lesson_id`、`beat`、`source`、`take`、`sample`。伴奏路为 `backing`。返回 `capture` 和当前 `missing_sources`。正式槽同值重送保留原任次，异值冲突。 |
| 源台 | `GET /frames` | `lesson_id`、`beat`。齐备后返回 `status: ready` 和 `frame`，欠路返回 `status: waiting` 和 `missing_sources`。固定帧再领保持完整内容及 `issue_order`。 |
| 席端 | `POST /monitor/inbox` | `lesson_id`、`seat_id`、从发帧结果取得的 `frame` 对象。返回 `status: received` 和原 `frame`。同一席、场、拍的冲突帧拒绝。 |
| 席端 | `POST /monitor/selection` | `lesson_id`、`seat_id`、`muted` 话筒数组。可为空，回传按约定排序的集合。 |
| 席端 | `POST /monitor/play` | `lesson_id`、`seat_id`、`beat`、`request_id`。实播返回 `status: played` 和 `receipt`。欠帧或越序返回 `status: waiting`、`reason` 和 `next_beat`。场尾的 `next_beat` 为 `null`。 |
| 席端 | `GET /monitor/receipts` | `lesson_id`、`seat_id`、`request_id`。读取已成功的首执。 |
| 席端 | `POST /reviews` | `lesson_id`、`review_id`。按各席实际首执固定复听件。同号同场重投领取原件，同号异场冲突。 |
| 席端 | `GET /reviews` | `review_id`。按号领取固定件。 |

错误响应包含 `error` 业务码。非法参数、场外拍、未知来源返回 400，未知片段、场次、席位或档案返回 404，已办请求的异参重投及固定内容冲突返回 409。业务等待返回 200，等待请求可重投。发帧以本拍齐备为准，播放以本席下一合法拍为准。后一拍先收可以待播。未交和明确提交零有独立含义。

## 听课与收课

席端每拍先按当前静音选择求和，再应用本席入拍增益。伴奏始终参加计算，未静音的零值话筒也列为选入。初始增益为 1。半增益向零取整。增益后绝对值超过 100 时削到同号的 100，下拍用半增益。其余情况下一拍回到 1。

成功首执包含实播样本、选入声源、任次、帧号及实播顺序。原号原拍返回同一首执。静音改动只用于后续首播。收课按席列出 `played`、`missing_beats` 和 `received_unplayed_beats`，后者属于欠听拍。后来补播可另用新收课号固定。

`duet` 演示的两拍分别提交 `(90, 60, 0)` 和 `(80, 0, 0)`，顺序是伴奏和两路话筒。帧送达后停源，B 席静音 `mic-a`。A 席听到 100、40，B 席听到 90、80。负峰值片段依次为 -120、-83、-80，实播应为 -100、-41、-80。
