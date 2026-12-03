# 同声接换试听

沿用 README.md 中的两个服务、正式采样约定、增益规则、复领和收课接口。以下为新增办理约定。

## 开场与交件

源台 `POST /lessons` 可增加 `audition` 对象。例如：

```json
{
  "lesson_id": "class-1",
  "script_id": "thresholds",
  "microphones": ["mic-a", "mic-b"],
  "seats": ["A", "B"],
  "audition": {
    "first_beat": 1,
    "last_beat": 3,
    "versions": {
      "whole": [],
      "backing-only": ["mic-a", "mic-b"]
    }
  }
}
```

拍界包含两端，须在片段拍界内。`versions` 恰有两个不同的非空字符串版名，每个版名对应一组合法的静音话筒，两组静音集合须不同。开场返回固定的试听约定，重投时同一场的试听约定也属于原开场参数。

| 服务 | 请求 | 参数与结果 |
| --- | --- | --- |
| 源台 | `GET /auditions` | `lesson_id`。整窗齐备返回 `status: ready` 和 `audition` 对象，欠任一正式采样返回 `status: waiting`。 |
| 席端 | `POST /monitor/auditions` | `lesson_id`、`seat_id` 和源台返回的 `audition` 对象。成功返回 `status: received` 和原 `audition`。 |
| 席端 | `POST /monitor/play` | 窗内使用原请求字段并增加 `version_id`，其值为冻结的版名。窗外使用原请求字段。 |

`audition` 供件对象须包含非空字符串 `audition_id` 和所属 `lesson_id`。它是一份全窗固定交付物，可供该场不同席位在各自进度独立使用。其余内容由实现决定。调用方原样转交对象。供件和入站复领均保持原件，串场、已收不同件或普通帧试图用于受控窗均返回409。未启用试听的场不得领取或装入试听件。源端原收样和伴奏准备入口继续供值班员使用。

试听件只交核准听法的成品试听及必要的来源和接续依据，不携带任何分轨振幅或削峰前的混合值。受控拍调用普通 `/frames` 返回409，席端普通 `/monitor/inbox` 收取受控拍也返回409。上述边界在拍已播完后仍然适用。

## 播放和首执

窗内每笔首次播放均指定听法。先前登记的普通静音选择仍供窗外普通播放使用。连续版本指从本席进入试听窗前已有的增益开始，假设整窗一直采用该听法，所得逐拍声音和限幅状态。允许接换的依据是该连续版本与实际已经听到的整个窗内前缀相符。

实播仍使用原 `status: played` 和 `receipt` 返回形式。窗内首执保留 `lesson_id`、`seat_id`、`request_id`、`beat`、`play_order`、`sample`、`selected_sources`、`provenance`，增加 `audition_id` 和 `version_id`。其中 `selected_sources` 及 `provenance` 对应本拍实际指定的版本，按原声源顺序列出。`frame_id` 为普通帧首执的原字段。成功请求重投改拍或改版返回409。等待、接换失格均不产生首执，原号可继续合法办理。未知版名或窗内缺少版名属于无效参数。

沿原收课及回领入口查实际首执。试听件已收到而尚未实播的窗内拍列为 `received_unplayed_beats`，也列在 `missing_beats`。新的收课反映后来发生的实播，已签收课保持原内容。

## 办理场景

使用上面的开场参数。沿 `/backing` 取得 `thresholds` 的伴奏请求并交样。第1拍 mic-a 交50，其余话筒和其他拍的话筒均交0。第1至5拍伴奏为100、−100、101、201、80。

全窗齐备前领件得到 waiting。齐备后领件并重领，A席装妥该件，同时沿原入口收到第4、5拍。随后停止源台并使源库不可读。

A席按 `whole` 首播第1拍，听到100。此时固定一次收课并重开席端。第2拍指定 `backing-only`，听到−100；第3拍请求 `whole` 返回409，查不到该次请求的首执。改按 `backing-only` 办理第3拍，听到100。普通第4、5拍得到100、80。新收课的前三拍分别为 `whole`、`backing-only`、`backing-only`，各拍仍能查回自己的原任次。原收课仍只记下首次实播。成功的第1拍请求可按原参复领，改为另一听法返回409。

对照场景也使用相同样本：

- 将窗改为第1至4拍，依次按 `whole`、`backing-only`、`backing-only` 听前三拍。尽管第3拍两种连续版本都为100，第4拍指定 `whole` 仍应返回409，因为第2拍的已听值不相符。第4拍可按 `backing-only` 首播。
- 将窗改为第2至3拍。两席在断源前各收妥同一试听件及普通第1拍，A席第1拍听全部话筒，B席第1拍静音两支话筒。两席都先听到100。随后两席在第2拍均指定 `backing-only`，A应听到−50，B应听到−100。

`python3 -B audition_example.py` 仍是普通场的可运行演练，使用冻结母体已提供的 HTTP 夹具。完成新增办理后，`python3 -B audition_example.py --audition` 可直接走第一个试听场景，输出实播结果、试听件和收课件。
