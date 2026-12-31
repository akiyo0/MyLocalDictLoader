# MyDict HTTP 接口速查

以应用注册的 24 条 OpenAPI 路径、28 个操作为准。[交互文档](http://127.0.0.1:8000/api/docs)和 [OpenAPI JSON](http://127.0.0.1:8000/openapi.json) 由正在运行的本机实例提供。下表省略 `/api` 前缀，`/healthz` 除外。

## 调试约定

- 使用与页面相同的来源。登录开启后提供 HTTP Basic 凭据，健康检查和音频下载例外。`X-Lang` 优先于 `Accept-Language`，支持 `zh`、`en`、`ja`，默认中文。
- 发送请求体时用 `application/json`。一般业务错误包含 `detail` 和 `code`，参数验证失败通常为 422 并含 `errors`。登录失败为 401，响应并非统一 JSON。
- **`GET /api/lookup` 默认可能写入历史。** 调试、预览和探活应显式使用 `record=false`。这只控制生词本记录，查询字符串仍可能进入访问日志。文档页面执行写操作会作用于当前数据库。

### 不写入生词本的本机示例

```powershell
$base = 'http://127.0.0.1:8000'
Invoke-RestMethod "$base/healthz"
Invoke-RestMethod "$base/api/status"
Invoke-RestMethod "$base/api/dicts" | Select-Object id, name, status, enabled
$q = [Uri]::EscapeDataString('went')
$result = Invoke-RestMethod "$base/api/lookup?q=$q&record=false" -Headers @{'X-Lang'='zh'}
$result | Select-Object query, headword, redirected_from, pron, missing, not_ready
$result.results | Select-Object dict, name, audio_only
$body = @{text='She gave it up.'} | ConvertTo-Json
Invoke-RestMethod "$base/api/bang" -Method Post -ContentType 'application/json' -Body $body
```

## 查询与句子

| 方法和路径 | 参数与结果 |
|---|---|
| `GET /lookup` | 必填 `q`。可选 `group` 整数、`dicts` 逗号分隔 ID、`record` 默认 true。返回原输入清理结果、词头、跳转前词形、原形候选、未命中建议、`pron`、`results`、`missing`、`not_ready` 和 `ms`。每个结果含词典 ID、名称、CSS、词条键及 HTML。 |
| `GET /suggest` | `q` 最长 200，分组参数同上，`limit` 为 1–50，默认 12。返回字符串数组。 |
| `POST /bang` | `{"text":"She gave it up."}`。返回 `tokens`、`units`、`translation` 和 `ms`。`units[].idx` 为完整 token 数组的零基下标，允许不连续。 |
| `POST /bang/ai` | 同上，向所配置模型发送文本及词序列，返回 tokens、units 和译文。元数据与本地分析不同，不返回 `ms`。 |
| `POST /llm/test` | 无请求体。发送固定样句。成功时返回 `ok`、`translation` 与单元数量 `units`。 |

`q` 的 HTTP 长度上限为 1,000，查词逻辑清理后截取前 120 字符。空查询为 400。拆句的请求字段上限为 4,000，去除首尾空白后只使用前 2,000 字符。`dicts` 非空时优先于 `group`，两者均排除禁用词典。不存在的分组返回 404，已存在的空组返回空范围。原形候选也限于已选词典。`POST /bang`、`POST /bang/ai`、`POST /words/add` 请求体均支持可选整数 `group`，省略或为 0 时使用全部启用且就绪的词典。

## 生词本与制卡

| 方法和路径 | 参数与结果 |
|---|---|
| `GET /words` | `q` 最长 200。`sort` 取 recent、count、alpha、first，`status` 取 all、pending、done。`limit` 默认 200，范围 1–5,000，`offset` 从 0 开始。返回 `total`、`items`。时间字段为 Unix 秒。 |
| `GET /recent` | `limit` 默认 20，范围 1–200。返回最近记录的词头列表。 |
| `POST /words/add` | `{"items":[{"query":"go","form":"went"}]}`，最多 300 项，每个字段最长 500。`form` 可省略。返回 `added` 和 `missing`。在选定范围查词，解析后统一提交。命中已有词也会增加计数。 |
| `POST /words/delete` | `{"words":["go"]}`，最多 10,000 词。直接删除本地记录。 |
| `POST /words/anki` | `{"words":["go"],"done":true}`。最多 10,000 词。`done` 默认 true，false 清除本地标记。 |
| `POST /anki/cards` | 见下方请求体。返回每词的 `word`、`front`、`back`、`source`、`audio`，无释义时 `back` 为空字符串。仅生成卡片。 |
| `POST /anki/export` | 同一请求体，返回 UTF-8 文本和建议文件名。无背面时跳过该词，`X-Skipped-Words` 响应头为跳过数量，不改变本地标记。 |

制卡请求只要求 `words`，最多 2,000 项。其余字段在下例中使用接口默认值，调用者需要自行传入用户设置。`back_dict` 指定词典 ID 时优先尝试该词典，未命中时可能回退。`accent` 支持 `uk` 和 `us`。

```json
{"words":["go","apple"],"back_dict":"auto","include_css":true,"accent":"uk"}
```

## 词典、分组与偏好

| 方法和路径 | 参数与结果 |
|---|---|
| `GET /dicts` | 包含禁用词典的有序列表。检查 `enabled`，以及 `status` 的 pending、indexing、ready、error 四种状态。 |
| `PUT /dicts` | `{"order":["id1","id2"],"disabled":["id2"]}`。各数组最多 1,000 项，省略 disabled 会清空禁用列表。返回更新后的词典列表。 |
| `POST /dicts/rescan` | 无请求体。触发异步扫描。`ok` 表示已接受请求，完成情况见状态与词典接口。 |
| `GET /groups`、`POST /groups` | 获取列表，或提交 `{"name":"英语","dicts":["id1"]}` 新增并返回 `id`。名称非空，入库最多 40 字符。 |
| `PUT /groups/{gid}`、`DELETE /groups/{gid}` | 按正整数 ID 更新或删除，非法编号返回 422，更新不存在的分组返回 404。更新使用与新增相同的完整请求体，省略 dicts 将设为空组。只使用列表返回的有效 ID。 |
| `PUT /groups-order` | `{"ids":[2,1]}`，最多 1,000 项。建议提供完整顺序。 |
| `GET /settings`、`PUT /settings` | 读取设置或局部合并，如 `{"record_history":false}`。未知键与类型不符的值会被忽略，需核对响应。`llm.configured` 和 `llm.has_key` 是派生值。密钥遮罩回传时保留原值，空字符串清除。提供商或地址变更会清除旧密钥，同时关闭自动分析。 |

## 服务与文件

| 方法和路径 | 说明 |
|---|---|
| `GET /healthz` | 根路径。返回 `{"ok":true}`。 |
| `GET /status` | 返回 `loading`、`ffmpeg`、`dict_dir`、`font_dir` 和统计 `stats.words/lookups/exported`。 |
| `GET /fonts`、`GET /fonts/{fid}` | 枚举可用字体和对应 URL，或返回字体文件。 |
| `GET /res/{did}/{path}` | 词典资源，先查外部文件再查 MDD，CSS 的部分 URL 会重写。 |
| `GET /audio/{did}/{path}` | 可直接播放的文件保持原始格式。需要解码的发音默认返回 MP3，浏览器传 `?playback=true` 获取 PCM WAV。资源缺失为 404，无法转换为 415。优先使用查词返回的 `pron` URL。 |

首次请求新资源可能触发转码，音频响应要求缓存重新验证。字段与限制以 [路由模块](../app/api/) 和 [Store](../app/store.py) 为准。当前行为与建议改动分别见[问题清单](REVIEW.zh-CN.md)和[改造方案](ARCHITECTURE.zh-CN.md)。
