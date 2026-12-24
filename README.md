# Stellaris Colony Steward · 群星殖民地管家

从《群星》单人存档中读取帝国库存、殖民地状态和建设队列，输出可供程序或 AI 助手分析的 JSON。**当前版本只读**，不会改写存档、操作游戏或提交建设订单。

项目的长期目标是让玩家用自然语言指定发展方向和资源底线。例如，“首都优先科研，矿业星补矿，保留 5000 矿物，已有订单的星球先等一等”。管家先解释每项建议，再由经过验证的执行接口按游戏规则付费施工。

[快速开始](#快速开始) · [读取自己的存档](#读取自己的存档) · [开发任务](#开发任务) · [MIT 许可证](LICENSE)

## 快速开始

使用 Git 和 Python 3。解析器仅依赖标准库，已在 Windows 和 Python 3.15.3 上测试。运行仓库样例无需安装游戏、MOD 或配置模型密钥。

```sh
git clone https://github.com/h2magic-axious/stellaris-colony-steward.git
cd stellaris-colony-steward
python -m unittest discover -s tests -v
python colonies.py tests/fixtures/colony-2255-05-30.sav
```

第一条 Python 命令运行[回归测试](tests/test_save.py)，成功时显示 `OK`。第二条打印完整 JSON。下面的代码可在仓库根目录运行，用来快速核对结果。

```python
from pathlib import Path
from colonies import snapshot

state = snapshot(Path("tests/fixtures/colony-2255-05-30.sav"))
worlds = state["colonies"]
print(state["date"], state["stockpile"]["minerals"])
print(len(worlds), sum(len(c["queue"]) for c in worlds))
```

```text
2255.05.30 11800
6 6
```

[下载测试存档](https://github.com/h2magic-axious/stellaris-colony-steward/raw/refs/heads/main/tests/fixtures/colony-2255-05-30.sav) · [查看解析器](colonies.py)

这份 4.6.2 单人非铁人存档已替换玩家名、战役 UUID 和自定义帝国名。六颗殖民地都由玩家控制，原版自动化关闭，每颗各有一项建筑升级。未来的规划器应保留这六项订单，新增 **零项**。现有测试只验证读取结果。

存档记录了 13 个 MOD 的名称，仓库不含 MOD 文件。脱敏后的副本已通过离线解析，尚未验证能否在游戏中完整载入。实机测试请另建存档目录，并匹配 DLC 和 MOD 环境。

## 读取自己的存档

将下面的路径换成已保存完毕的本地单人存档路径。Windows 常见位置为文档目录下的 `Paradox Interactive\Stellaris\save games`。

```sh
python colonies.py "path/to/single-player.sav"
```

| JSON 字段 | 含义与使用提示 |
| --- | --- |
| `date`、`country`、`save_sha256` | 保存日期、玩家国家 ID 和文件摘要。重新保存后摘要可能改变，不能作为长期战役标识。 |
| `stockpile` | 矿物、能量币、食物、合金和消费品库存。数值通常是字符串。 |
| `colonies[].planet_id`、`colony_id` | 行星和殖民地各有一套 ID。策略白名单使用行星 ID。 |
| `controlled`、`automation`、`final_designation` | 玩家是否控制、原版自动化开关和星球定位。自动化使用字符串 `"yes"` 或 `"no"`。 |
| `districts`、`buildings`、`queue` | 区划和特化区域、建筑缓存、建设订单及进度。名称可能是游戏本地化键。 |
| `num_pops`、`free_housing`、`free_amenities`、`stability`、`crime` | 人口、剩余住房、富余舒适度、稳定度和犯罪率。保留游戏内部单位，缺失值不能当作零。 |

**适用范围**　目前只验证了 Stellaris 4.6.2 的单人行星殖民地。解析器依赖存档的文本结构和缩进，其他版本、特殊载体或写入未完成的文件可能解析失败。只读取可信的本地存档。快照只反映保存时刻，无法确认实时价格、科技前置条件、槽位、岗位缺口或月度收支。

<details>
<summary>开发者参考 · 从国家追踪到建设订单</summary>

从 `player.country` 找到国家。在测试样本中，`owned_planets` 列出殖民地 ID。使用 `colony.carrier.reference` 找到行星，再核对 `colony`、`owner` 和 `controller`。通过 `planet.build_queue` 定位 `construction.queue_mgr.queues`，再从 `item_mgr.items` 读取订单并验证归属。

</details>

## 开发任务

### 1. 实现离线规划器

**待实现** · 仓库尚无 `planner.py`。以下是目标接口，开发者可以直接使用三份合成数据编写测试。

```sh
python planner.py snapshot.demo.json policy.demo.json offers.demo.json
```

输入为[模拟快照](snapshot.demo.json)、[授权策略](policy.demo.json)和[候选订单](offers.demo.json)。价格与可建性均为模拟值。输出 UTF-8 JSON，包含 `proposals`、`skipped`、`remaining` 和每项决定的理由。保留字符串 ID，同优先级按行星 ID 的数值升序处理。用 `Decimal` 在整个帝国范围预留预算。

| 模拟行星 | 预期决定 |
| --- | --- |
| 1 | 建议一个采矿区划，预留 500 矿物。 |
| 2 | 已有订单，保留队列。 |
| 3 | 不受玩家控制，跳过。 |
| 4 | 预留后只剩 5200，再花 500 会低于 5000 的储备线，跳过。 |

验收时应只有一条建议，剩余预算为 5200 矿物，实际支出为零。补充测试覆盖恰好达到储备线、缺失价格、跨资源不足、未授权行星、已有自动化、重复订单、过期快照、跨战役 ID 重用及非法输入。信息不足时说明原因并跳过。

### 2. 验证后台建设通道

先在隔离副本里确认能否让指定星球按正常规则排队施工。分别记录状态读取、建议生成和订单提交的证据。

- **原版自动化**　检查 `common/colony_automation/00_research_automation.txt` 和 `common/colony_automation_categories/00_categories.txt`。验证 `available`、`prio_districts`、`prio_zones` 和 `buildings` 能否只影响受托行星。
- **脚本能力**　查阅游戏用户目录的 `logs/script_documentation/effects.log` 和 `triggers.log`。直接调用 `add_building` 或 `add_district` 无法证明订单经过了扣费和施工。
- **验收条件**　后台无需按键、资源正常扣除、队列可见、施工耗时、完工一次，其他国家和人工订单保持不变。记录版本、复现步骤、前后状态和日志。未验证前保持 `dry_run`。

参考项目包括 [Stellaris MCP Interface](https://github.com/megidragon/stellaris-mcp-interface) 和 [Stellaris Perf Accelerator](https://github.com/nsYW/Stellaris-Perf-Accelerator)。尚未确认它们提供可直接复用的后台建设接口。

### 3. 接入 AI 管家

- 将自然语言转为可审阅的目标、行星白名单和预算。默认只预览，每星最多建议一项，不拆楼、不取消订单、不改定位。
- 独立进程收到新快照后计算，避免逐帧调用模型。优先提供只读 MCP 工具 `get_colonies`、`preview_plan` 和 `explain_skip`。
- 换档、时间倒退或状态过期时暂停。提交前重新检查权限、价格与队列，按战役、行星、动作、目标和计划版本去重。超时先查单，提供决策日志和停止开关。

## 参与开发

请从 `main` 创建独立分支，规划器和实机验证分别提交 Pull Request。附上测试命令、结果、耗时和未验证事项。请勿上传私人存档、真实快照、凭据、本机路径、游戏文件或第三方 MOD。性能补丁独立维护，其基准成绩不代表管家的性能。
