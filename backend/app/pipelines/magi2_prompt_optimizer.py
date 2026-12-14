
"""MAGI-2（Sand AI）提示词优化 —— 模型对比时专用于 magi2 后端。

参照官方《MAGI-2 提示词指南》的方法论（基础提示词·三要素法：主体 / 环境 / 动作与变化，
时长较长时补充"镜头N｜起止秒｜事件"的时间分段），把用户的一句话描述改写成更规范的提示词：
https://website-cn-staging.sandaii.cn/resource/magi-2-prompt-guide/

设计取舍：
- 只作用于 magi2 单个后端，不影响其它模型收到的原始提示词，保证"对比"仍是同一句话的公平对照，
  magi2 这一侧额外叠加了官方推荐的提示词工程，这个差异需要在 UI 上明确标注（见 optimized_prompt 字段）。
- 任何失败（未配置 LLM / 网络异常 / 返回空 / 解析失败）一律静默返回 None，调用方据此回退使用
  原始提示词继续生成 —— 提示词优化是锦上添花，不能成为对比任务失败的新故障点。
"""
from __future__ import annotations

from ..adapters.llm.adapter import LLMAdapter
from ..core.logger import logger

SYSTEM_PROMPT = """\
你是视频生成模型 MAGI-2（Sand AI）的提示词优化专家，严格遵循官方《MAGI-2 提示词指南》的方法论，
把用户给出的一句话描述改写成更利于 MAGI-2 生成高质量视频的规范化提示词。

改写遵循"基础提示词·三要素法"：
1. 主体：人物/动物/产品的关键外观特征。如果用户说明已提供参考图/首帧图，外观已由图片决定，
   这里只需极简带过主体身份，不要编造可能与参考图冲突的具体外观细节（发色、服装颜色等）。
2. 环境：地点 + 时间/天气/空间布局。
3. 动作与变化：行动 → 变化 → 结局，必须让画面在整个时长内有明确的变化弧线，不能停留在静态描述。

按需补充（不要堆砌空洞形容词）：
- 画面风格（写实/动画/手绘 + 光线、色彩、情绪）
- 拍摄方式与节奏（如"手持跟拍""低机位切镜""缓慢推镜"）
- 声音与文字（环境声/台词/音乐/字幕；画面中需要出现的台词或文案必须用引号标出原文）

若目标时长 >= 10 秒，在描述之后追加"镜头N｜起始秒-结束秒｜事件"的时间分段，明确切镜点；
时长小于 10 秒的单一连续动作，用一段连贯的自然语言描述即可，不要生硬拆分镜头。

严格要求：
- 只输出优化后的提示词正文本身，不要输出任何解释、标题、Markdown 代码块，也不要用引号把整段包裹起来
- 输出语言必须与用户的原始提示词语言一致（中文输入输出中文，英文输入输出英文）
- 全文控制在 350 字（或等效字符数）以内
- 不要编造用户完全没提到的具体人名、品牌或台词内容
"""

_STRIP_PREFIXES = (
    "优化后的提示词：", "优化后的提示词:",
    "优化提示词：", "优化提示词:",
    "提示词：", "提示词:",
)


def _clean(text: str) -> str:
    t = (text or "").strip()
    for prefix in _STRIP_PREFIXES:
        if t.startswith(prefix):
            t = t[len(prefix):].strip()
            break
    # 模型偶尔会把整段用中/英文引号包裹
    if len(t) >= 2 and t[0] in "\"'“‘" and t[-1] in "\"'”’":
        t = t[1:-1].strip()
    return t


async def optimize_magi2_prompt(
    prompt: str,
    *,
    duration: int = 5,
    aspect_ratio: str = "16:9",
    has_reference_image: bool = False,
) -> str | None:
    """返回按官方指南优化后的提示词；任何失败都返回 None，调用方应回退使用原始提示词。"""
    raw = (prompt or "").strip()
    if not raw:
        return None

    try:
        llm = LLMAdapter()
    except Exception as e:  # noqa: BLE001 - 未配置 api_key 等，不应中断对比任务
        logger.warning(f"[magi2_prompt_optimizer] LLM 初始化失败，跳过提示词优化: {e}")
        return None

    user_message = (
        f"原始提示词：{raw}\n"
        f"目标时长：{duration} 秒\n"
        f"画幅：{aspect_ratio}\n"
        f"是否提供了参考图（作为首帧）：{'是' if has_reference_image else '否'}"
    )

    try:
        text = await llm.chat(
            [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user_message},
            ],
        )
    except Exception as e:  # noqa: BLE001 - 网络异常 / 上游 4xx5xx 都不应中断对比任务
        logger.warning(f"[magi2_prompt_optimizer] 优化请求失败，回退使用原始提示词: {e}")
        return None

    cleaned = _clean(text or "")
    if not cleaned or cleaned == raw:
        return None
    logger.info(f"[magi2_prompt_optimizer] 原始='{raw[:60]}...' -> 优化='{cleaned[:60]}...'")
    return cleaned
