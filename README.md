# 榕桥社区版画工坊校样服务

老师提交格状原画及叠色，版房生成不可变的校样。带班人登记班次和实纸并发给实压员原领单。实压员在可断网的台上点收同一张实纸，按实际施层记录面色。签交员携回实压首执，独立观察纸面。合格纸正式签交，老师按班次核对实际交出的纸。

## 运行

需要 Python 3.11，使用标准库。控制台物化后提供 `check_project.py`。

```sh
python3 -B check_project.py
python3 -B -m tests.test_runtime
```

演示在测试临时目录开两份 SQLite 库和本机 HTTP 服务，走冻版、错纸点收、离线实压、回站验收、签交及重开复领。`POINTWISE_SCENARIO` 行记录手算目标及 HTTP 实得值。演示失败以非零状态退出。

在项目目录可分别启动三台。版房、领单台和签交台共用 `counter.sqlite`，实压台只使用 `bench.sqlite`。`serve` 也会初始化本站所需表。

```sh
python3 -B -m orders.counter --db counter.sqlite init
python3 -B -m orders.counter --db counter.sqlite import-sample samples/register.json
python3 -B -m orders.counter --db counter.sqlite serve --port 8101
python3 -B -m bench.station --db bench.sqlite serve --port 8102
python3 -B -m delivery.counter --db counter.sqlite serve --port 8103
```

`init` 只创建缺失的表和索引。`import-sample` 按标识导入班次和纸件，同资料可重跑，资料不同则报告冲突并保留导入前的记录。`samples/editions.json` 包含两份 `/editions` 请求体。所有台绑定 `127.0.0.1`。原领单及回报作为内部工坊的原件在受信任岗位之间携带，HTTP 服务用于本机教学工作流。

## 请求与数据

所有 POST 发送 UTF-8 JSON 对象。表中的响应均为 JSON，成功返回 200，错误形如 `{"error":"conflict","message":"..."}`。标识用 1–64 位 ASCII 字母、数字、点、下划线或连字符，并以字母或数字开头。对象字段按表传递。

| 台 | 方法和路径 | 请求字段与响应 |
| --- | --- | --- |
| 领单 | `POST /classes` | `class_id, title`，登记并返回班次 |
| 领单 | `POST /papers` | `paper_id, class_id`，登记并返回纸件 |
| 领单 | `POST /editions` | `edition_id, revision_id, region, palette, layers`，返回字段相同的冻结快照及 `surface` |
| 领单 | `GET /editions/{edition_id}` | 返回对应冻版 |
| 领单 | `POST /orders` | `order_id, paper_id, edition_id`，返回可携带的原领单 |
| 领单 | `GET /orders/{order_id}` | 返回 `packet, status, pickup_ack`，未回站核收时 `status` 为 `issued` 且回报为空 |
| 领单 | `POST /orders/{order_id}/pickup-ack` | 请求体为实压台首次点收返回的原回报，核收后该原单为 `picked_up` |
| 实压 | `POST /bench/pickups` | `packet, paper_id`，后者为现场纸号。返回本地点收回报 |
| 实压 | `POST /bench/impressions` | `order_id, operation_id, cells`，返回实压首执 |
| 实压 | `GET /bench/impressions/{operation_id}` | 复领同一实压首执 |
| 签交 | `POST /inspections` | `inspection_id, paper_id, receipt, observations`，返回检查结局 |
| 签交 | `GET /inspections/{inspection_id}` | 回读检查、原执和独立观察 |
| 签交 | `POST /deliveries` | `paper_id, inspection_id`，签交或返回本纸原首执 |
| 签交 | `GET /deliveries/{paper_id}` | 返回 `receipt, edition` |
| 签交 | `GET /classes/{class_id}/deliveries` | 返回 `class, count, deliveries`，按签交序列排列 |
| 领单 | `POST /repair-orders` | `repair_id, paper_id, edition_id, cell, allow_cover_edge, states`，签发单纸单格许可 |
| 领单 | `GET /repair-orders/{repair_id}` | 返回许可与当前进度（`pending`/`repaired`） |
| 实压 | `POST /bench/repairs/{repair_id}/actions` | `permit, paper_id, operation_id, action`，办理一步并返回 `step, next_actions, complete, receipt` |
| 实压 | `GET /bench/repairs/{repair_id}` | 按返修单查本台办理结果与实作步骤 |
| 签交 | `POST /deliveries/{paper_id}/repair-receipt` | 请求体为完工原执本人，核收后补足返修格签交依据 |
| 签交 | `GET /repair-orders/{repair_id}` | 与领单台同形，返回许可与当前进度 |

`region` 是非空 `[x,y]` 坐标数组，层序和坐标分开。`palette` 列出可用墨色。`layers` 为从底向顶的数组，每层是零个或多个 `{"cell":[x,y],"color":"red"}` 格位。层位省略或颜色为 `null` 时保留下方颜色。全部层位为空，面色为 `null`。同层重复格及声明区外格返回 422。冻结面色是完整的 `[{"cell":[x,y],"color":...}]`，按行再按列顺序输出。

原领单包含 `order_id, paper_id, class_id, edition_id, region, palette, target`。原件点收只写本站库。点收回报和实压执可分别带回，检查不要求先在线核收点收回报。实压 `cells` 项为 `{"cell":[x,y],"layers":["red",null]}`，其中 `layers` 按本格实际施层的顺序填写。空数组或全空层显式记录无墨，格键缺失表示没有实压证据。操作重投按格位规范化，格位排列不影响原号复领，格内施层顺序属于操作内容。实压执含原单、原纸、冻版、操作号、原执号、实际 `cells` 和计算的 `surface`。

独立 `observations` 使用面色数组格式。实压和外观记录允许如实保留超出目标的区位，颜色仍须来自本稿色表。检查结局为 `missing_evidence`、`mismatch` 或 `passed`，附缺格、多格和错色出处。缺格的优先级高于错色。错纸、错版、同号改参、无本地点收或无本纸合格依据返回 409。格式错误或用色非法返回 422。未知资源返回 404，已知班次没有签交时返回空集合。本纸签交后，提交本纸任一合格检查可复领原首执及其原检查出处，提交无效检查仍返回 409。

`paper_fixture.py` 是独立的单格实物试验夹具，`view` 读面色与覆贴边，`apply` 执行一次动作并返回实际可见的读数。角标只由成功的 `probe` 返回。原画保全的对照值供夹具验收使用。

## 单纸返修办理约定

### 领单台

`POST /repair-orders` 接受 `repair_id, paper_id, edition_id, cell, allow_cover_edge, states`。一张已领单、尚未正式签交的纸只可成功签发一次。`cell` 为冻结版内的一个格，目标面色取该格的原冻版。`allow_cover_edge` 是对该格是否允许有覆贴边的核准。`states` 为非空数组，各项字段为 `base_color, top_color, artwork_layer, mark, cover_color`。登记的纸况共享同一个不同于目标的初见面色。`artwork_layer` 是 `base` 或 `top`，`mark` 是非空角标文字，与墨色表无关。底色可以是留白 `null`。覆层颜色为 `null` 表示覆贴后露出当时已有的面色。其余颜色来自本纸冻版色表，表层起初可见且有色。

签发与 `GET /repair-orders/{repair_id}` 返回 `repair_id, paper_id, edition_id, status, permit, first_actions, receipt`。`permit` 是给实压台的完整携带件，使用时原样传递。`first_actions` 是本单许可的可办首动作，至少一项。进度为 `pending` 或 `repaired`，`receipt` 在核收前为空。成功重投原申请返回同一个许可及当前进度。同号改参、原单归属冲突或没有可共同兑现的路线时返回 409。拒发原纸保持原交件资格。

### 实压台

纸须由本站按原领单点收。`POST /bench/repairs/{repair_id}/actions` 接受 `permit, paper_id, operation_id, action`，其中 `paper_id` 为现场纸号。动作名为 `probe`、`peel`、`cover`，分别是试揭、揭除表层、覆贴。第一次取证和后续实作均可在领单台停服时进行。办成后返回 `step, next_actions, complete, receipt`。`step` 记录 `operation_id, action, face, corner_mark`，其中 `face` 包含 `color, cover_edge`。角标只出现在实际试揭的该步，其余步的 `corner_mark` 为 `null`。未完工须有可继续完成的动作。完工时后续动作为空并给出完工原执。允许给出一条可兑现路线，也允许现场在多个准许动作中选择。`GET /bench/repairs/{repair_id}` 按返修单返回本台已办结果：未完工时给出 `status: pending`、携带的许可与已作 `steps`，完工后给出 `status: repaired` 与完工原执。

台面动作使用实际纸张读数。首次到台的几个可能纸况应当来自原许可登记，实际是哪一个只由台面决定。模拟实纸由实压台启动时通过 `serve --repair-fixtures <文件>` 加载，文件的 `papers` 对象按实纸号提供 `PaperTable` 的起始配置。动作请求无需提交纸层、猜测角标或面色。试揭不改变面色。揭除后可见底色，试纸角同时消失。覆贴永久封住当前层和试纸角。带画表层不可揭除。只有保画且实见表面满足本纸目标和边缘核准才可完工。

操作号在返修单内使用。失答或重开后，已办动作同参返回首次结果。错纸、操作改参、越权动作或完工后另号操作返回 409，不发生新动作。完工原执包含 `receipt_id, repair_id, paper_id, order_id, edition_id, cell, steps`，`steps` 为该纸依发生顺序的实作记录。领单与签交沿用原岗位间携带真实原件的约定。

### 回站签交

`POST /deliveries/{paper_id}/repair-receipt` 的请求体为完工原执本身，成功返回该原执。核收方须按原签许可核对同纸、原单、冻版格及实做是否足以证明完工。同一原执重投返回首收，串纸、串单或无法证明符合原许可的实执返回 409。待修纸的普通签交入口返回 409，即使有之前通过的同纸检查。核收完工原执后，沿用 `POST /deliveries` 的参数。只由返修原执补足指定格。其余格依据同纸原单的实压与独立观察，仍按普通规则查缺格、多格和错色。原检查记录照常查回。只有正式签交才计入班次。`GET /deliveries/{paper_id}` 对返修交件多返回 `repair_receipt`，普通交件沿用原格式。

### 样纸与走单

用 `samples/repair_papers.json` 的 `edition` 冻结 E-R。各样例独立办。先登记班次和所用实纸，按原入口领单及在实压台点收。申请返修格 `[0,0]`，按 `cases` 中的名单把 `states` 展开为对应的 `papers` 配置。黄色、黑色等角标读数和目标墨色各按本身字段解释。第二格 `[1,0]` 目标是红色，应保留原实压和独立外观记录。

- `split_corner` 用相同纸况登记分别为 P 和 Q 申领。关闭领单服务后，P 试揭读白角并揭除露白，Q 试揭读黑角并覆贴为白。用旧的合格检查提前签交 P 应冲突。带回 Q 的真实原执核收 P 也应冲突，P 仍待修。分别核收本纸原执后可按本纸检查签交，即使旧检查的返修格是蓝色。其他格缺据时仍不得交件。重开可原号复领动作，按纸查到各自实做和原冻版。
- `same_corner` 的覆贴边获准。两种初态同为蓝面且同读白角，分别只靠揭除或覆贴可完工。共同申请返回 409，纸不进入待修。`bare_only` 的目标同为白面，但 Q 需要的覆贴边未获准，也应拒发。
- `both_cover` 的两种纸况覆贴均为白色，可按实压台所给动作办理。若现场先覆贴，随后试揭冲突，原执没有角标。`face_after_peel` 中 U 和 V 试揭读数相同，均可保画揭层。U 露白即达标，V 露红后还须覆贴白色，实执应保留实际经历。

`.pointwise-runtime.json` 以 `start` 联开工作台接口，以 `/health` 作为就绪路径。返修离线演练用上面的分台入口，确保实压台不依赖领单台响应。交付时让运行清单的 `verify` 保留完整原回归并核对返修走单，让 `demo` 展示实际领单、台面实作及签交查询。核验不符应以非零状态退出。
