import { renderToStaticMarkup } from "react-dom/server";
import { expect, it } from "vitest";
import type { Citation } from "../api/chat";
import MarkdownMessage from "./MarkdownMessage";

const citation: Citation = {
  citation_id: 1,
  document_id: 7,
  document_name: "产品复盘.pdf",
  chunk_index: 2,
  similarity: 0.938,
  section_path: "实验结果",
  snippet: "<strong>片段</strong>",
};

it("renders the same expandable citation in streamed and saved replies", () => {
  const citations = [citation, { ...citation, citation_id: 2, page_no: 8 }];
  const live = renderToStaticMarkup(<MarkdownMessage content="请查看[1]" sources={{ citations }} />);
  const saved = renderToStaticMarkup(<MarkdownMessage content="请查看[1]" sources={{ extra_meta: { citations } }} />);
  expect(saved).toBe(live);
  expect(saved.match(/<details /g)).toHaveLength(2);
  expect(saved).toContain("[1] 产品复盘.pdf");
  expect(saved).toContain("第 3 段");
  expect(saved).toContain("第 8 页");
  expect(saved).toContain("相关度 0.94");
  expect(saved).toContain("实验结果");
  expect(saved).toContain("&lt;strong&gt;片段&lt;/strong&gt;");
});

it("renders Agent references without inventing a position or score", () => {
  const source: Citation = {
    citation_id: 1,
    document_id: 7,
    document_name: "说明.md",
    page_no: null,
    section_path: null,
    chunk_id: 15,
    parent_chunk_id: null,
    snippet: "引用原文",
  };
  const citations = [source, { ...source, citation_id: 2, chunk_id: 18, page_no: 4 }];
  const live = renderToStaticMarkup(<MarkdownMessage content="来源[1]" sources={{ citations }} />);
  const saved = renderToStaticMarkup(<MarkdownMessage content="来源[1]" sources={{ extra_meta: { citations } }} />);
  expect(saved).toBe(live);
  expect(saved).toContain("查看引用 1，说明.md");
  expect(saved).toContain("引用原文");
  expect(saved.match(/class="chat-source-meta"/g)).toHaveLength(1);
  expect(saved).toContain("第 4 页");
  expect(saved).not.toMatch(/NaN|undefined|段|相关度/);
});

it("distinguishes zero-based chunks and zero scores from missing metadata", () => {
  const citations = [
    { ...citation, chunk_index: 0, similarity: null },
    { ...citation, citation_id: 2, chunk_index: null, similarity: 0 },
  ];
  const html = renderToStaticMarkup(<MarkdownMessage content="参考" sources={{ citations }} />);
  expect(html.match(/第 1 段/g)).toHaveLength(1);
  expect(html.match(/相关度 0.00/g)).toHaveLength(1);
});

it("hides citation cards for legacy replies and empty retrievals", () => {
  expect(renderToStaticMarkup(<MarkdownMessage content="请查看[1]" sources={{ extra_meta: null }} />)).not.toContain("<details");
  expect(renderToStaticMarkup(<MarkdownMessage content="请查看[1]" sources={{ citations: [] }} />)).not.toContain("<details");
});

it("links known references only in prose and lists", () => {
  const content = "正文[1]，编号[9]，代码 `[1]`，链接 [1](https://example.com)\n\n- 补充[文档片段 1]";
  const html = renderToStaticMarkup(<MarkdownMessage content={content} sources={{ citations: [citation] }} />);
  expect(html.match(/class="chat-cite"/g)).toHaveLength(2);
  expect(html).toContain("编号[9]");
  expect(html).toContain("<code>[1]</code>");
  expect(html).toContain('href="https://example.com"');
});

it("keeps code, tables, external links and escaped HTML readable", () => {
  const content = [
    "| 标题 |", "|---|", "| 内容 |", "",
    "~~~ts", "const value = 1", "~~~", "",
    "[资料](https://example.com) <em>原文</em>",
  ].join("\n");
  const html = renderToStaticMarkup(<MarkdownMessage content={content} />);
  expect(html).toContain('<div class="markdown-table"><table>');
  expect(html.match(/<pre>/g)).toHaveLength(1);
  expect(html).toContain('rel="noopener noreferrer"');
  expect(html).toContain("&lt;em&gt;原文&lt;/em&gt;");
});
