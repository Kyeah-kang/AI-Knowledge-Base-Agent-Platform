"""
 Prompt 模板注册表（P2-5）

为什么要把 prompt 从代码里搬出来：
  1. 改一句话要发版、要走代码评审、diff 混在业务逻辑里 —— 成本太高；
  2. 出了问题无法回答"当时用的是哪一版提示词"—— 没有版本号就无法复盘；
  3. 同一条 prompt 被 chat 和 agent 各复制一份，改一处忘一处。

设计取舍：
  - 模板存在 Python 模块里（不是外部文件）：类型安全、能被打包进镜像、
    不需要额外读盘和热加载，也不会有"文件没进镜像"的部署事故。
  - 版本号显式写在 PromptTemplate 上，默认取**最后注册**的版本，
    也可以通过 settings 固定（PROMPT_RAG_VERSION），便于灰度与回滚。
"""

from __future__ import annotations

from dataclasses import dataclass


class PromptNotFoundError(KeyError):
    """模板不存在，或请求的版本不存在"""


@dataclass(frozen=True)
class PromptTemplate:
    """一条带版本的提示词模板"""

    name: str
    version: str
    template: str
    changelog: str = ""
    description: str = ""


class PromptRegistry:
    """进程内注册表：name → version → template"""

    def __init__(self) -> None:
        self._templates: dict[str, dict[str, PromptTemplate]] = {}
        self._order: dict[str, list[str]] = {}

    def register(self, template: PromptTemplate) -> PromptTemplate:
        """注册模板（同名同版本重复注册时以最后一次为准）"""
        self._templates.setdefault(template.name, {})[template.version] = template
        order = self._order.setdefault(template.name, [])
        if template.version in order:
            order.remove(template.version)
        order.append(template.version)
        return template

    def versions(self, name: str) -> list[str]:
        """某个模板的全部版本（注册顺序，最后一个是最新）"""
        return list(self._order.get(name, []))

    def latest(self, name: str) -> str:
        versions = self.versions(name)
        if not versions:
            raise PromptNotFoundError(f"未注册的 prompt: {name}")
        return versions[-1]

    def get(self, name: str, version: str | None = None) -> PromptTemplate:
        """取模板；version 为空时取最新版"""
        versions = self._templates.get(name)
        if not versions:
            raise PromptNotFoundError(f"未注册的 prompt: {name}")
        target = version or versions[self._order[name][-1]].version
        template = versions.get(target)
        if template is None:
            raise PromptNotFoundError(
                f"prompt {name} 没有版本 {target}（可用：{self.versions(name)}）"
            )
        return template

    def render(self, name: str, version: str | None = None, **kwargs: object) -> str:
        """渲染模板；缺变量时给出明确错误（而不是留一个 {占位符} 在 prompt 里）"""
        template = self.get(name, version)
        try:
            return template.template.format(**kwargs)
        except KeyError as exc:
            raise PromptNotFoundError(
                f"prompt {name}@{template.version} 缺少变量: {exc}"
            ) from exc

    def describe(self) -> list[dict[str, str]]:
        """列出全部模板（管理端展示 / 排障用）"""
        return [
            {
                "name": tpl.name,
                "version": tpl.version,
                "latest": self.latest(tpl.name),
                "changelog": tpl.changelog,
                "description": tpl.description,
            }
            for versions in self._templates.values()
            for tpl in versions.values()
        ]


# 全局单例：import 即用，注册发生在各模板模块被导入时
registry = PromptRegistry()
