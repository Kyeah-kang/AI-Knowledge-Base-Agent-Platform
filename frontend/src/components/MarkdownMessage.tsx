import { Children, useId, type ReactNode } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import type { ChatMessage } from "../api/chat";
import CitationList from "./CitationList";

type MessageProps = {
  content: string;
  sources?: Pick<ChatMessage, "citations" | "extra_meta">;
};

function openCitation(id: string) {
  const card = document.getElementById(id);
  if (!(card instanceof HTMLDetailsElement)) return;
  card.open = true;
  card.querySelector("summary")?.focus({ preventScroll: true });
  card.scrollIntoView({ block: "nearest" });
}

export default function MarkdownMessage({ content, sources }: MessageProps) {
  const prefix = useId();
  // SSE 直接返回引用，历史消息从服务端元数据恢复。
  const citations = sources?.citations ?? sources?.extra_meta?.citations;
  const byId = new Map(citations?.map((item) => [item.citation_id, item]));

  // 只处理普通文本中有对应来源的序号，保留代码、链接和未匹配的序号。
  const markCitations = (children: ReactNode) => !byId.size ? children : Children.map(children, (child) => {
    if (typeof child !== "string") return child;
    return child.split(/(\[(?:文档片段\s*)?\d+\])/).map((part, index) => {
      if (index % 2 === 0) return part;
      const citation = byId.get(Number(part.match(/\d+/)?.[0]));
      if (!citation) return part;
      const id = `${prefix}-${citation.citation_id}`;
      return (
        <button
          key={index} type="button" className="chat-cite" aria-controls={id}
          title={citation.document_name} aria-label={`查看引用 ${citation.citation_id}，${citation.document_name}`}
          onClick={() => openCitation(id)}
        >
          {citation.citation_id}
        </button>
      );
    });
  });

  return (
    <>
      <div className="markdown-body">
        <ReactMarkdown
          remarkPlugins={[remarkGfm]}
          // 不启用 rehype-raw，模型生成的 HTML 只作为文本处理。
          components={{
            p: ({ children }) => <p>{markCitations(children)}</p>,
            li: ({ className, children }) => <li className={className}>{markCitations(children)}</li>,
            table: ({ children }) => (
              <div className="markdown-table">
                <table>{children}</table>
              </div>
            ),
            a: ({ children, href }) => (
              <a href={href} target="_blank" rel="noopener noreferrer">
                {children}
              </a>
            ),
          }}
        >
          {content}
        </ReactMarkdown>
      </div>
      {!!citations?.length && <CitationList citations={citations} prefix={prefix} />}
    </>
  );
}
