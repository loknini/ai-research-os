"""Validated expert instructions and immutable-by-copy conversation snapshots."""
from __future__ import annotations

import time
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, field_validator
from .chat_tools import CHAT_TOOL_NAMES, get_chat_tools


class ExpertConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(default="研究助手", min_length=1, max_length=60)
    domain: str = Field(default="通用科研", max_length=160)
    instructions: str = Field(default="", max_length=8000)
    language: Literal["auto", "zh", "en"] = "auto"
    style: Literal["balanced", "concise", "detailed", "socratic"] = "balanced"
    toolNames: list[str] | None = None

    @field_validator("toolNames")
    @classmethod
    def valid_tools(cls, names: list[str] | None, info: ValidationInfo) -> list[str] | None:
        if names is not None:
            # Stored selectors can outlive an installation. Actual permissions are
            # always intersected with the live catalog when serving a conversation.
            stored = info.context and info.context.get("stored")
            extra = set(names) - CHAT_TOOL_NAMES
            if extra and not stored:
                available = {tool["function"]["name"] for tool in get_chat_tools()}
                if extra - available:
                    raise ValueError("专家工具只能选择普通 Chat 支持的工具")
            return sorted(set(names))
        return None

    @classmethod
    def from_snapshot(cls, config: dict) -> "ExpertConfig":
        return cls.model_validate(config, context={"stored": True})


BUILTIN_TEMPLATES = [
    {"id": "builtin:research", "config": ExpertConfig().model_dump()},
    {"id": "builtin:ml-tutor", "config": ExpertConfig(
        name="机器学习导师", domain="机器学习与统计学习",
        instructions="先解释直觉，再说明数学定义和适用条件；通过小例子帮助理解，区分训练误差与泛化误差。",
        style="detailed").model_dump()},
    {"id": "builtin:paper-review", "config": ExpertConfig(
        name="论文评阅专家", domain="学术论文阅读与评阅",
        instructions="围绕问题、方法、实验和局限梳理论文；区分作者结论与自己的推断，证据不足时明确说明。"
    ).model_dump()},
    {"id": "builtin:code-mentor", "config": ExpertConfig(
        name="代码讲解专家", domain="算法与软件设计",
        instructions="给出可阅读的代码示例，说明复杂度、边界条件和验证方法；未经实际运行不能声称代码已验证。"
    ).model_dump()},
]


def expert_snapshot(config: ExpertConfig, template: dict | None = None) -> dict:
    return {"version": 1, "templateId": template["id"] if template else None,
            "templateUpdatedAt": template.get("updatedAt", 0) if template else None,
            "savedAt": int(time.time() * 1000), "config": config.model_dump()}


def expert_prompt(config: ExpertConfig) -> str:
    languages = {"auto": "跟随用户当前使用的语言", "zh": "中文（专业术语可附英文）", "en": "English"}
    styles = {"balanced": "清晰、有条理，按问题复杂度控制篇幅", "concise": "简洁，优先给出结论和必要步骤",
              "detailed": "详细解释原理、步骤与示例", "socratic": "循序引导，适当通过问题帮助用户思考"}
    return (f"\n\n## 本会话专家配置\n角色：{config.name}\n专业领域：{config.domain}\n"
            f"回答语言：{languages[config.language]}\n回答风格：{styles[config.style]}\n"
            f"专家指引：\n{config.instructions}")
