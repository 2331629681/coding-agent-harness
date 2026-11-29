"""阶段 6：Skill 渐进式加载。

skills/<name>/SKILL.md 带 frontmatter（name / description），可选 references/ 目录。
三层披露：
1. 启动时只把每个 skill 的 name + description 放进 system prompt（每个几十 token）
2. 模型判断相关时调用 load_skill(name) 拿到正文 + references 文件清单
3. 正文里提到需要时，再 read_skill_reference(name, file) 读具体参考资料
好处：skill 数量增长不会线性撑大每次请求的上下文；代价是多一轮工具调用，且依赖模型"想起来"去加载。
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Annotated

from pydantic import Field

from harness.tools import TIER_NORMAL, ToolError, ToolRegistry


@dataclass
class Skill:
    name: str
    description: str
    path: Path  # SKILL.md 所在目录

    def body(self) -> str:
        return split_frontmatter((self.path / "SKILL.md").read_text(encoding="utf-8"))[1].strip()

    def references(self) -> list[str]:
        ref = self.path / "references"
        return sorted(p.relative_to(ref).as_posix() for p in ref.rglob("*") if p.is_file()) if ref.is_dir() else []


def split_frontmatter(text: str) -> tuple[dict, str]:
    if not text.startswith("---"):
        return {}, text
    _, fm, body = text.split("---", 2)
    meta = {}
    for line in fm.strip().splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            meta[k.strip()] = v.strip().strip('"')
    return meta, body


class SkillLibrary:
    def __init__(self, dirs: list[str | Path]):
        self.skills: dict[str, Skill] = {}
        for d in dirs:
            for f in sorted(Path(d).glob("*/SKILL.md")):
                meta, _ = split_frontmatter(f.read_text(encoding="utf-8"))
                name = meta.get("name") or f.parent.name
                if name not in self.skills:  # 先出现的目录优先（项目级覆盖全局）
                    self.skills[name] = Skill(name, meta.get("description", ""), f.parent)

    def system_section(self) -> str:
        if not self.skills:
            return ""
        lines = "\n".join(f"- {s.name}: {s.description}" for s in self.skills.values())
        return ("\n\nSkills (playbooks you can load on demand). If a skill matches the task, call load_skill first:\n"
                + lines)

    def register_tools(self, reg: ToolRegistry) -> None:
        lib = self

        @reg.tool(readonly=True, tier=TIER_NORMAL)
        def load_skill(name: Annotated[str, Field(description="skill name from the Skills list")]) -> str:
            """Load the full instructions of a skill, plus the list of its reference files."""
            s = lib.skills.get(name)
            if s is None:
                raise ToolError(f"unknown skill '{name}'. Available: {', '.join(lib.skills)}")
            refs = s.references()
            tail = ("\n\nReference files (read with read_skill_reference when needed): " + ", ".join(refs)) if refs else ""
            return s.body() + tail

        @reg.tool(readonly=True, tier=TIER_NORMAL)
        def read_skill_reference(name: str, file: Annotated[str, Field(description="path inside references/")]) -> str:
            """Read one reference file of a skill."""
            s = lib.skills.get(name)
            if s is None:
                raise ToolError(f"unknown skill '{name}'")
            base = (s.path / "references").resolve()
            p = (base / file).resolve()
            if base not in p.parents or not p.is_file():
                raise ToolError(f"reference not found: {file}. Available: {', '.join(s.references())}")
            return p.read_text(encoding="utf-8")
