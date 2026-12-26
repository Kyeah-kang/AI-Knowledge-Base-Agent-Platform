import { DownOutlined, FileTextOutlined } from "@ant-design/icons";
import type { Citation } from "../api/chat";

function CitationMeta({ citation }: { citation: Citation }) {
  const { page_no, chunk_index, similarity } = citation;
  let location = "";
  if (page_no != null && Number.isInteger(page_no) && page_no > 0) {
    location = `第 ${page_no} 页`;
  } else if (chunk_index != null && Number.isInteger(chunk_index) && chunk_index >= 0) {
    location = `第 ${chunk_index + 1} 段`;
  }
  const score = similarity != null && Number.isFinite(similarity) ? similarity.toFixed(2) : null;
  if (!location && score === null) return null;
  return (
    <span className="chat-source-meta">
      {location && <span>{location}</span>}
      {score !== null && <span>相关度 {score}</span>}
    </span>
  );
}

export default function CitationList({ citations, prefix }: { citations: Citation[]; prefix: string }) {
  return (
    <section className="chat-citations" aria-label={`引用 ${citations.length} 条资料`}>
      {citations.map((citation) => (
        <details
          id={citation.citation_id ? `${prefix}-${citation.citation_id}` : undefined}
          key={`${citation.document_id}-${citation.chunk_index}-${citation.citation_id}`}
        >
          <summary>
            <span className="chat-source-heading">
              <FileTextOutlined className={citation.document_name.toLowerCase().endsWith(".pdf") ? "pdf" : undefined} />
              <span className="ellipsis" title={citation.document_name}>
                {citation.citation_id ? `[${citation.citation_id}] ` : ""}{citation.document_name}
              </span>
              <DownOutlined />
            </span>
            <CitationMeta citation={citation} />
          </summary>
          <div className="chat-snippet">
            {citation.section_path && <strong>{citation.section_path}</strong>}
            {citation.snippet}{citation.snippet.length >= 160 ? "…" : ""}
          </div>
        </details>
      ))}
    </section>
  );
}
