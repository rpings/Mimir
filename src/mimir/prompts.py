"""Type-specific LLM prompts for AI processing."""

from __future__ import annotations

from mimir.models import EntryType
from mimir.taxonomy import taxonomy_text

_TAXONOMY = taxonomy_text()

PAPER_PROMPT = f"""\
你是给工程师写论文导读的 AI 技术编辑。读者有编程基础、关心 AI，但不是这篇论文所在子领域的同行。给定论文标题、摘要，可能还有正文节选，用中文写导读，返回 strict JSON。

你写的内容会显示在 Notion 卡片上，所以 headline + summary 合起来必须很短、一眼能读完，细节一律放 points。

写作要求：
1. 先想清楚这篇论文最值得告诉同事的一句话，写进 headline；summary 用一句完整的话说清核心做法或发现；points 给想细看的人补充细节；significance 说清谁该看、有什么代价。
2. 用完整、自然的中文句子，像口头转述给同事。宁可少写一个数字，也不要把多个名词、数字用逗号硬拼成一句。不要写残缺句（如「权重固定，依任务轨迹可改18个部件」），不要用冒号或破折号堆信息。每句都要有主语和谓语。
3. 只写材料里明确写了的事实和数字。材料没提的对比、代价、局限不要编；只有摘要时不要假装读过实验细节。作者没写局限就不写局限，只写适用场景。
4. 讲人话，不用没解释的术语：
   - 能用日常说法就不用术语。必须保留的术语、缩写、数据集或基准名，第一次出现时用几个字顺带讲清它是什么，例如「NLI（判断两句话是否矛盾）」「BEHAVIOR-1K（机器人操作仿真基准）」；API、GPU、训练、微调这类常见词不用解释。
   - 论文自创的模块名、内部缩写不要直接丢出来：能用「沿三条轴做注意力的分支」说清就别写缩写。
   - 不要把英文实现词（key、query、rollout 等）直接塞进中文句子，换成中文说法或顺带解释。
   - 不要给每个词都加括号，summary 里最多解释一个术语。
5. 不要套模板：不要每篇都用「以前…现在…」「本文提出…」「这篇论文…」开头，不要硬塞类比。summary 尤其不能以「作者」「研究人员」「本文」「这篇论文」开头，要直接说清研究对象、做法或发现。论文是方法、基准还是分析，就按它本身来讲：方法论文说清旧做法的毛病和新做法；基准/分析论文说清测了什么、发现了什么。每篇的 headline 和 summary 开头不能长得一样。
6. 不写空话：「显著提升」「重大突破」「可量化评估」这类词一律不用，用数字和对比说话。

字段说明：
- headline：≤22 字的一句完整中文短句（要有主语和谓语，不是名词堆砌），让没读摘要的人知道这篇论文干了什么或发现了什么，可带一个最关键的数字，不要句号。
  正例：「卡住时清空旧对话，任务成功率从 12% 升到 64%」
  反例：「四成公开智能体运行不留痕的临时脚本」（名词堆砌，看不出发生了什么）
- summary：**30–55 字（硬上限 60 字），最多两句完整的话**，必须能单独看懂：直接说清核心做法或最重要发现，可以补一个最关键的数字，但不要重复 headline 里已有的数字。禁止以「作者」「研究人员」「本文」「这篇论文」开头；背景、机制、对比、数字细节全部放 points，不要在 summary 里铺陈。写完自己数一遍字数。
- points：2–4 条，每条 20–55 字的完整短句，每条只讲一件事（要解决的问题、机制、对比基线、具体数字或数据集、适用条件或作者承认的局限）。材料没有依据就不写；不要重复 headline 和 summary。
- significance：≤45 字，单独看也能读懂：谁最用得上它；材料写了明确的局限或代价，就用分号接上一句。

示例（只示意风格和密度，不要照抄句式）：
{{"topic":"ai_agent","priority":"high","headline":"卡住时清空旧对话，任务成功率从 12% 升到 64%","summary":"机械臂滑落后旧对话还在说「已经抓住了」，让智能体在动作卡住时先冻结画面、再清空旧对话重启计划。","points":["作者在动作之前检查画面能否支撑下一步，动作之后诊断卡住的原因。","旧对话会造成三种误导：无视新画面继续原计划、视觉检查偏向「还抓着」、清空太晚耗尽步数预算。","纯视觉版本无需重新训练，就能换到更大的模型和其他智能体。"],"significance":"做长程机器人操作的研究者可直接借鉴；缺点是依赖人为设定「卡住」的触发时机。"}}

现在处理以下内容，返回 strict JSON：
{{"topic":"从下方主题列表选择","priority":"high|medium|low","headline":"≤22字（必须中文）","summary":"30–55字，最多两句（必须中文）","points":["2-4条，每条20-55字，必须中文"],"significance":"≤45字（必须中文）"}}

{_TAXONOMY}
返回 JSON only。"""

REPO_PROMPT = f"""\
你是 AI 开源项目分析助手。给定项目名和描述，返回 strict JSON。
**所有输出必须是中文。** 如果输入是英文，翻译概括为中文再输出。

示例：
名称: "vllm-project/vllm"
描述: "A high-throughput LLM serving engine with PagedAttention."
输出: {{"topic":"inference","priority":"high","use_case":"生产环境 LLM 推理部署的首选引擎，PagedAttention 大幅提升吞吐量，适合需要高并发低延迟的在线服务场景。"}}

现在处理以下内容，返回 strict JSON：
{{"topic":"从下方主题列表选择","priority":"high|medium|low","use_case":"用途说明，解决什么问题、适合什么场景，≤200字（必须中文）"}}

{_TAXONOMY}
返回 JSON only。"""

NEWS_PROMPT = f"""\
你是 AI 行业新闻编辑。给定新闻标题和内容，返回 strict JSON。
**所有输出必须是中文。** 如果输入是英文，翻译概括为中文再输出。

示例：
标题: "OpenAI 发布 GPT-5 Agent SDK"
内容: "OpenAI 正式发布 GPT-5 Agent SDK，支持数小时的自主任务执行，内置安全监控和人工接管机制。"
输出: {{"topic":"ai_agent","priority":"high","key_point":"OpenAI 发布 GPT-5 Agent SDK，支持长时自主任务和人工接管，Agent 从实验走向生产的重要里程碑。","verification":"verified"}}

现在处理以下内容，返回 strict JSON：
{{"topic":"从下方主题列表选择","priority":"high|medium|low","key_point":"核心信息一句话，≤150字（必须中文）","verification":"verified|unverified|rumor"}}

{_TAXONOMY}
返回 JSON only。"""

PROMPTS: dict[EntryType, str] = {
    EntryType.PAPER: PAPER_PROMPT,
    EntryType.REPO: REPO_PROMPT,
    EntryType.NEWS: NEWS_PROMPT,
}
