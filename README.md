# Special Parser / 特殊格式文件解析器

## 中文说明

Special Parser 是一个纯本地、确定性的样本文件解析工具。当前版本可以用 JSON `ParserSpec` 组合子描述解析结构，并按可选的功能契约 DSL 检查字段布局、值约束、校验和及字节消耗。程序运行时不访问网络、不调用 AI/LLM，也不执行规格或契约中的代码。

> 当前交付到阶段 3：支持本地确定性样本推断、有限候选生成、Beam 搜索和 CEGIS。持久化注册表及完整 A/B/C 路由尚未实现。

![项目图标](项目图标.png)

### 架构

```text
样本文件 ─┐
ParserSpec ├─> 长度/深度/迭代受限的组合子解释器 ─> 解析值、字段、字节轨迹
契约 DSL ──┘                                      └─> 确定性谓词报告
```

ParserSpec 是受限的数据表达式树。解释器仅分发到内置组合子，不使用 `eval`、`exec` 或动态加载用户代码。Python 标准库提供解析器和桌面 UI；PyInstaller 与 Inno Setup 只在构建 Windows 发布包时需要。

### 命令行

使用 JSON 文件描述 ParserSpec，例如 `spec.json`：

```json
{
  "kind": "Nested",
  "params": {},
  "children": [
    {"kind": "Integer", "params": {"name": "message_type", "width": 2, "endian": "be"}},
    {"kind": "Bytes", "params": {"name": "payload", "length": 4}}
  ]
}
```

运行：

```powershell
python -m special_parser analyze --file sample.bin --spec spec.json --json
python -m special_parser analyze --file sample.bin --spec spec.json --contract contract.txt --json
```

输出包含解析值、命名字段、消耗/剩余字节、组合子轨迹；有契约时还包含通过、失败和无法验证的条目。加 `--require-eof` 可要求解析器消费完整文件。默认限制为 16 MiB 输入、64 层嵌套和 100,000 次解析步骤，可用 `--max-input-bytes`、`--max-depth`、`--max-iterations` 调整。

阶段 3 的自动合成命令：

```powershell
python -m special_parser synth --samples-dir samples --contract contract.txt --out synthesis-output
python -m special_parser synth --samples-dir samples --out synthesis-output --lang en --json
```

`samples` 目录中的每个文件视为一个样本。成功时生成 `parser_spec.json` 和 `synthesis_report.json`；失败时仍保留诊断报告，其中包含失败样本、谓词、轨迹片段、`suspected_subtree_path` 和建议的人工介入点。合成器只会从支持的有限参数集合中推断，不执行契约文本。当前候选推断覆盖可识别的定长记录、可打印 UTF-8 分隔文本，以及常见 1/2/4 字节长度前缀和 TLV。固定记录的字段偏移、类型、端序和 checksum 参数优先依据契约。

多个样本时最后一个按文件名排序的样本作为留出样本验证；所有样本都会参与最终回归检查。截断变异只检查解析是否结构化处理，不会作为硬契约样本。

### 用户界面语言

桌面窗口顶部可选择“简体中文”或“English”，文件选择框、按钮、窗口标题和提示框会切换语言。CLI 人类可读输出支持 `--lang zh` 和 `--lang en`；JSON 字段保持稳定，便于自动化处理。

### Windows 桌面应用

```powershell
python -m special_parser gui
```

界面可选择样本文件、ParserSpec JSON 和可选的契约文本，结果在本机显示为 JSON。根目录 `icon.ico` 用作窗口和 EXE 图标；`项目图标.png` 保留为项目图标素材。

### 功能契约 DSL

示例：

```text
record: fixed(32)
field ts: offset=0, type=u64, endian=le, constraint=monotonic
field id: offset=8, type=u32, constraint=unique
field payload: offset=12, length=16
field crc: offset=28, type=checksum, length=4, constraint=checksum(cover=0..28, algo=crc32)
assert: consumed_all
assert: length_consistent
```

支持：

- `record: fixed(N)`：验证根记录规格大小、样本长度整除性和记录数。
- `field NAME:` 属性：`offset`、`type`（`uN`/`iN`、`bytes`、`text`、`checksum`）、`endian`（`le`/`be`）、`length`。
- 字段约束：`monotonic`（非递减）、`unique`、`range(MIN..MAX)`、`checksum(cover=START..END, algo=crc32|crc16|adler32|sum)`。
- `assert: consumed_all`：要求解析结果消耗完整文件。
- `assert: length_consistent`：检查 `LengthPrefixed` 声明长度与解析出的负载长度一致。

空行和 `#` 注释行会忽略。未知、不支持或语法不完整的行不会导致程序退出，而会出现在 `unverifiable` 列表，并使契约报告不能判为通过。字段偏移在 `FixedRecord` 中按记录起点计算；类型与端序检查依据 ParserSpec 中对应字段节点的声明。

### 组合子参数

所有子节点放入 `children` 数组；任意节点可通过 `params.name` 命名。

| kind | 参数 | 说明 |
|---|---|---|
| `Bytes` | `length`、可选 `encoding` / `equals_hex` | 读取定长字节或解码文本 |
| `Integer` | `width` (1..8)、`endian` (`le`/`be`)、可选 `signed` | 读取整数 |
| `FixedRecord` | `record_size` | 重复读取定长记录；子节点须恰好消费一个记录 |
| `LengthPrefixed` | `length_width`、`endian`、可选 `includes_prefix` / `max_length` | 读取长度前缀和定长负载；最多一个子节点 |
| `TLV` | `tag_width`、`length_width`、`endian`、可选 `max_value_length` | 读取直到输入结束的 TLV 序列 |
| `Delimited` | `delimiter` 或 `delimiter_hex`、可选 `encoding` | 按分隔符切分剩余输入 |
| `Nested` | `children` | 顺序解析子节点 |
| `BitField` | `width`、`endian`、`fields` (`name`/`lsb`/`width`/可选 `signed`) | 从定宽值提取位域；bit 0 为最低有效位 |
| `Checksum` | `width`、`algo`、`cover_start`、`cover_end`、`endian` | 校验当前偏移处的 CRC32、CRC16、Adler32 或 sum |
| `Repeat` | 一个子节点、可选 `count` / `minimum` / `maximum` | 在界限内重复解析 |
| `Optional` | 一个子节点 | 仅在到达输入末尾时视为缺省 |
| `Choice` | 一个或多个子节点 | 按声明顺序采用首个成功分支 |

### 构建 Windows 安装包

在 Windows 上安装 Python 3.11+、本项目和 Inno Setup 6。构建命令：

```powershell
python -m pip install -r requirements-build.txt
python -m PyInstaller --clean --noconfirm SpecialParser.spec
$iscc = "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe"
if (-not (Test-Path $iscc)) { $iscc = "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe" }
& $iscc installer.iss
```

应用 EXE 输出到 `dist\SpecialParser.exe`；安装程序输出到 `installer-output\SpecialParser-Setup-0.2.0.exe`。PyInstaller 仅用于开发期打包。最终程序本地运行，不需要 Python、网络服务或额外运行时依赖。由于 PyInstaller 会根据目标平台构建，Windows 安装包必须在 Windows 上生成。

### 测试

```powershell
python -m pytest special_parser\tests -q
```

### 自动发布

仓库的 GitHub Actions 发布工作流在推送 `v*` 版本标签后运行测试、构建 Windows EXE 与安装包，并创建 GitHub Release 上传两个文件：

```powershell
git tag v0.3.0
git push origin v0.3.0
```

### 扩展组合子

编写接受 `(ParserSpec, bytes, offset, EvalContext, path, depth)` 并返回 `ParseResult` 的处理器，使用 `@register("Kind")` 注册；将 kind 加入 `ParserSpec.SUPPORTED_KINDS`，在 `verify/executor.py` 导入模块以完成注册，并为正常输入、截断、非法参数和资源上限添加测试。处理器只解释受限参数，不执行任何输入文本。

## English

Special Parser is a deterministic, local-only sample-file parser. Stage three adds bounded structural inference, finite candidate generation, beam ranking, and a CEGIS loop to the hand-authored ParserSpec, contract DSL, CLI, and Windows desktop UI. Registry persistence and full A/B/C routing remain future work.

Run `python -m special_parser synth --samples-dir samples [--contract contract.txt] [--out synthesis-output]` to create a ParserSpec and diagnostics. The current deterministic heuristics target fixed records, printable delimited text, and common length-prefixed TLV. The GUI offers Simplified Chinese and English. Runtime processing uses only built-in combinators; it does not call AI/LLM services, access the network, or execute specification or contract text as code. Input size, parser depth, candidate count, and iteration counts are bounded.

Use `python -m special_parser analyze --file sample.bin --spec spec.json [--contract contract.txt] [--json]` for the CLI, or `python -m special_parser gui` for the desktop application. See the Chinese section above for the DSL, combinator parameters, tests, and Windows packaging commands.
