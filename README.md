# anji_card_convert_to_apkg

**GitHub 简介：** Anji 记忆卡（安卓版）`.card` → 原版 Anki `.apkg` 离线转换工具与格式研究：使用用户提供的参数解包并恢复笔记字段。

### 项目目的

**Anji 记忆卡**对 `.card` 牌组使用整包加密，部分牌组还对释义、音标等笔记字段单独加密。原版 Anki 无法直接导入这类 `.card`；即使恢复为可导入的 `.apkg`，未解密的字段也无法正常显示。这给希望把已有牌组迁移到原版 Anki 继续复习的用户带来了不便。

本项目旨在提供一个方便的离线转换器，让用户使用自己有权使用的解密参数，将 Anji 记忆卡牌组转换为原版 Anki 可使用的 `.apkg`，在原版 Anki 中继续复习。

本项目记录 **Anji 记忆卡**（下文简称 Anji，Android 包名 `com.app.ankichinas`）3.6.5 样本的封装、加密和显示流程，并提供一个只使用调用者提供的合法参数的离线转换器。项目不内置生产密钥，不提取应用授权缓存，也不联网。下文说明证据与适用范围。

## 1. `.card` 分发包：ZIP 外层加密

本次实测的 `.card` 不是专用数据库，也不是改了扩展名的 ZIP。应用先生成标准 Anki 包（集合数据库、媒体索引和附件），再用 **AES-256-CBC** 加密整包。Android 实现使用 `AES/CBC/PKCS5Padding` 这一名称，对 AES 的 16 字节块而言，其填充行为与 PKCS#7 相同。导入时先解密并移除填充，再把恢复出的字节作为 ZIP 读取。该步骤不改写笔记字段，也不会补上缺失的附件。

```text
Anki ZIP → PKCS#7 填充 → AES-CBC 加密 → .card
.card → AES-CBC 解密 → 移除填充 → Anki ZIP
```

算法结论来自客户端调用链和配对样本实测，不是由长度对齐推断出来的。旧版源码能佐证封装顺序，不代表旧版参数适用于 3.6.5。

## 2. 内层：笔记字段中的加密片段

解开外层后，集合是普通 SQLite。商店样本仍在字段中保存 `≯#Base64(密文)#≮`。同一字段可以混排明文、HTML、媒体引用和多个加密片段；Base64 只负责编码。已验证的词汇牌组使用 **AES-256-CBC、固定 IV、PKCS#7**，三个笔记类型共用同一组字段参数；这组参数不能与外层参数混用，也不能推广到其他牌组。

```text
UTF-8 字节 → PKCS#7 填充 → AES-CBC → Base64 → 加上 ≯# 与 #≮
受保护片段 → 去掉标记 → Base64 解码 → AES-CBC → 去填充 → UTF-8
```

只有匹配的片段需要替换，周围文字、HTML 和媒体引用应原样保留。空字符串是合法解密结果，不应当作失败。以上描述了与样本一致的编码过程，但没有确定字段密文最初由哪个发布组件生成。

## 3. App 如何在授权后显示卡片

### 3.1 联网阶段：获取解密材料，不下载逐卡明文

导入后，集合里的受保护片段仍是密文。客户端在需要时使用账号令牌请求解密材料；如果令牌仍可用，读取令牌本身不一定需要联网。列表预览所用的材料由独立的授权请求取得，成功响应会写入应用私有偏好设置。正式复习则走 WebView 的授权与缓存路径。两条路径使用不同的查找索引，不能假定它们的缓存值或密钥可互换。

### 3.2 列表预览：Android 原生控件显示文本

1. `CardsListAdapter` 和 `DeckInfoListAdapter` 取得准备展示的文本，查找 `≯#…#≮` 片段。纯明文标题不需要解密，因此**标题正常不代表背面已解密**。
2. 对命中的片段，适配器按笔记类型 ID 从应用私有偏好设置选择解密材料。客户端将片段内的 Base64 解码，再调用 Java `AESUtil` 的 `AES/CBC/PKCS5Padding` 路径。
3. 解密结果用于构造列表显示文本，交给原生控件。检查到的是显示链路，未发现这条路径将明文写回集合的笔记字段。

### 3.3 正式复习：先渲染模板，再替换正文片段

1. 客户端将笔记字段代入正面或背面模板，把生成的 HTML 交给 WebView。此时，受保护字段仍可能以 `≯#…#≮` 出现在 HTML 中；卡片模板不必自己实现解密。
2. App 注入的渲染脚本读取模板上的 `data-ck`，用它查找对应的复习授权状态。脚本优先读取 WebView 的 `localStorage`，并含 `sessionStorage` 回退路径。`data-ck` 是查找索引，不是 AES 密钥；RSA 用于处理授权相关数据，不直接解密卡片正文。
3. 获得有效材料后，脚本在待渲染 HTML 中定位受保护片段，去掉标记，再对 Base64 密文执行 AES-CBC 解密和 PKCS#7 去填充。已验证样本使用 256 位正文密钥，明文按 UTF-8 解释。
4. 脚本用解密结果替换 HTML 中的对应片段，再交给 WebView 显示。还原出的 HTML 由 WebView 渲染，周围的明文和媒体引用无需解密。显示正常不代表 SQLite 中的原字段已被改写。

### 3.4 离线验证与边界

已实测：完成联网授权后，断网冷启动仍能首次显示此前未打开过的卡片，而集合中的受保护片段仍在。这与“已有本地授权状态，客户端渲染时解密”的代码路径一致；不能据此断言首次授权可离线、缓存永久有效，或服务端如何核验购买与撤销权限。公开转换器不调用这些授权接口，也不读取应用缓存，只接受调用者自行提供的离线参数。

### 3.5 解密涉及的文件与位置

下表区分**离线转换器的实际输入**与**用于解释 App 行为的研究参考**。运行公开转换器不需要 APK、应用备份或 WebView 缓存。

| 分类 | 文件或数据 | 文件位置 | 用途 |
|---|---|---|---|
| 输入 | 原始 `.card` 或 `.apkg` | 由调用者指定，例如 `D:/private/input.card` | `.card` 先解外层；已是 ZIP 的 `.apkg` 可直接检查字段。 |
| 输入 | 本地离线参数 JSON | 仓库外，例如 `D:/private/local-params.json` | `outer` 提供整包参数；`field` 提供正文参数。仅填写实际需要的部分，不提交到 Git。 |
| 包内 | `collection.anki21` 或 `collection.anki2` | 输入 ZIP 根目录 | SQLite 集合；转换器在 `notes.flds` 和文本型 `notes.sfld` 中查找受保护片段。 |
| 包内 | `media` 和编号附件 | 输入 ZIP 根目录 | 媒体索引及附件；重新打包时保留，不等同于校验所有引用齐全。 |
| 工具 | [转换器](convert.py) | 本仓库根目录 | 读取输入和本地参数，不读取 App 私有数据。 |
| 输出 | 转换后的 `.apkg` | 由调用者指定，例如 `D:/private/output.apkg` | 独立输出，不覆盖已有文件。 |
| 研究参考 | Anji 3.6.5 的 APK 与渲染资源 | APK 内的 `classes*.dex`、`assets/JsTemplateVendor.js` | 用于区分 Android 原生列表逻辑和 WebView 复习逻辑；不属于转换器的运行依赖。 |
| App 内部 | 列表预览的解密材料 | `/data/user/0/com.app.ankichinas/shared_prefs/com.app.ankichinas_preferences.xml` | 按笔记类型 ID 查找；不是正式复习的正文密钥输入。 |
| App 内部 | 正式复习的授权缓存 | `/data/user/0/com.app.ankichinas/app_webview/Default/Local Storage/leveldb/` | 本次在模拟器实测确认该目录，并在其中找到与样本 `data-ck` 匹配的授权记录。记录不是明文 AES 密钥。 |
| App 内部 | 正式复习的会话存储 | `/data/user/0/com.app.ankichinas/app_webview/Default/Session Storage/` | 脚本包含此回退路径；本次样本的匹配记录来自 Local Storage，不是这里。 |

这些 Android 路径对应本次测试环境的主用户和 WebView 布局，其他设备可能不同。**公开转换器只读取 `--params` 指定的 JSON**；它不会自动读取上述缓存，也不会读取本机另存的密钥文件。请在仓库外保存实际参数，不要把缓存或密钥放进发布包。

## 4. 转换器实现

[convert.py](convert.py) 接收输入路径、输出路径和可选的本地 JSON 参数。它会：

1. 如果提供 `outer` 参数，先解密整包；否则直接尝试按 ZIP 读取。
2. 检查 ZIP 条目、CRC、媒体索引是否存在及 SQLite 文件头；仅处理旧式 `collection.anki21` 或 `collection.anki2`。
3. 在内存 SQLite 中读取 `notes.flds` 和文本型 `notes.sfld`。匹配字段标记，对每个片段做严格 Base64 解码、AES-CBC 解密、去填充和 UTF-8 检查。发现缺少参数、残留标记或非法字段分隔符时失败。
4. 检查 SQLite 完整性，重新打包集合，并保留其他 ZIP 条目的内容。输出文件以独占创建方式打开，不覆盖原文件或已有输出。

工具不会提取密钥、重建模板或重新计算 Anki 的全部派生元数据，也不校验媒体引用是否有对应附件。ZIP CRC、填充检查和 UTF-8 检查不是加密认证；请只处理可信来源的文件。

## 5. 安装与使用

需要 Python 3.11+（其 SQLite 构建必须支持 `deserialize`）和 PyCryptodome。在项目目录运行：

```powershell
python -m pip install pycryptodome
python convert.py --help
```

```powershell
# .card：解外层；如含受保护字段，参数文件需同时有 outer 和 field
python convert.py "input.card" "output.apkg" --params "D:/private/local-params.json"

# 已是 ZIP 的 .apkg：本地参数文件只写 field，省略 outer
python convert.py "input.apkg" "output.apkg" --params "D:/private/field-only.json"

# 已是 ZIP 且没有受保护字段：无需参数
python convert.py "plain.apkg" "checked.apkg"
```

参数文件结构如下。尖括号中的内容是**占位符，不是实际参数**。AES-256 的 `key_hex` 是 64 个十六进制字符，IV 的 `iv_hex` 是 32 个；请将实际参数文件放在仓库外。

```json
{
  "outer": {"key_hex": "<整包密钥的十六进制>", "iv_hex": "<整包 IV 的十六进制>"},
  "field": {"key_hex": "<字段密钥的十六进制>", "iv_hex": "<字段 IV 的十六进制>"}
}
```

## 6. 验证结果与兼容性

- **公开工具**：本地自制测试覆盖双层转换、空字段与媒体字节保留、缺少字段密钥、损坏标记。测试数据库是最小结构，不是可导入牌组；此公开版尚未用原版 Anki 实测导入。
- **私有研究样本**：另一条转换链已在全新原版 Anki 临时库验证：3,282 条笔记和卡片、9,108 个片段、2,426 个媒体文件，残留标记及缺失媒体均为 0。未逐张人工校对。这些结果不替代公开工具的导入测试。
- 当前版本不支持 `collection.anki21b`、同包多组字段密钥或自动授权。整包在内存中处理。建议先在全新 Anki 配置中导入，检查正反面与媒体，再处理正式库。

本仓库不应纳入生产密钥、授权缓存、应用备份、APK、商店原包或解密后的商业内容。正式开源前需确认代码许可证及披露范围。
