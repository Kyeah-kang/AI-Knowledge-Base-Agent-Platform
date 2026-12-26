import { useEffect, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import {
  Alert, Button, Empty, Modal, Pagination, Popconfirm, Spin, Tag, Tooltip, Upload, message,
} from "antd";
import {
  ArrowLeftOutlined, DeleteOutlined, EyeOutlined, FileMarkdownOutlined, FilePdfOutlined,
  FileTextOutlined, FileWordOutlined, GlobalOutlined, UploadOutlined,
} from "@ant-design/icons";
import { isAxiosError } from "axios";
import {
  getDocuments, uploadDocument, deleteDocument, getDocumentDetail,
  type Document, type DocumentDetail,
} from "../api/document";
import { getKnowledgeBase, type PaginatedData } from "../api/knowledgeBase";
import { ALLOWED_EXTENSIONS, DEFAULT_PAGE_SIZE } from "../utils/constants";
import { localTime } from "../lib/apiTime";
import "./Library.css";

const statusLabels: Record<string, string> = {
  completed: "已完成",
  processing: "处理中",
  pending: "等待中",
  failed: "处理失败",
};
const failureHint = "文档尚不可检索。请查看上传提示，修正文件后重新上传。";
const fileIcons: Record<string, typeof FileTextOutlined> = {
  pdf: FilePdfOutlined, docx: FileWordOutlined, md: FileMarkdownOutlined, html: GlobalOutlined,
};

function formatSize(bytes: number) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function DocumentPreview({ doc, close }: { doc: Document; close: () => void }) {
  const [detail, setDetail] = useState<DocumentDetail>();
  const [failed, setFailed] = useState(false);
  const [attempt, retry] = useState(0);

  useEffect(() => {
    let active = true;
    setFailed(false);
    getDocumentDetail(doc.id).then(
      ({ data }) => { if (active) setDetail(data.data); },
      () => { if (active) setFailed(true); },
    );
    return () => { active = false; };
  }, [doc.id, attempt]);

  return (
    <Modal title={<span className="doc-title">{doc.filename}</span>} open onCancel={close} footer={null} width={800}>
      <div className="doc-preview">
        {failed ? (
          <Alert
            type="error" showIcon title="加载文档详情失败"
            action={<Button onClick={() => retry(attempt + 1)}>重试</Button>}
          />
        ) : !detail ? (
          <div className="library-placeholder"><Spin aria-label="正在加载文档详情" /></div>
        ) : !detail.chunks?.length ? (
          <Empty description={detail.status === "failed" ? failureHint : "暂无切片内容，文档可能正在处理中"} />
        ) : detail.chunks.map((chunk) => (
          <article key={chunk.id}>
            <Tag color="blue">切片 #{chunk.chunk_index}</Tag>
            <p>{chunk.content}</p>
          </article>
        ))}
      </div>
    </Modal>
  );
}

function LibraryDocuments({ kbId }: { kbId: number }) {
  const [notice, holder] = message.useMessage();
  const heading = useRef<HTMLDivElement>(null);
  const [request, load] = useState({ page: 1 });
  const [data, setData] = useState<PaginatedData<Document>>();
  const [failed, setFailed] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [kbName, setKbName] = useState("");
  const [preview, setPreview] = useState<Document>();

  useEffect(() => {
    let active = true;
    let timer: number | undefined;
    setData(undefined);
    setFailed(false);

    // 完成一次请求后再安排下一次，切页或换库时丢弃原请求的迟到结果。
    const refresh = async (initial: boolean) => {
      try {
        const [kb, docs] = await Promise.all([
          initial ? getKnowledgeBase(kbId) : undefined,
          getDocuments(kbId, request.page, DEFAULT_PAGE_SIZE),
        ]);
        if (!active) return;
        if (kb) setKbName(kb.data.data.name);
        const result = docs.data.data;
        setData(result);
        if (result.items.some(({ status }) => status === "pending" || status === "processing")) {
          timer = window.setTimeout(() => refresh(false), 3000);
        }
      } catch {
        if (active) setFailed(true);
      }
    };
    void refresh(true);
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [kbId, request]);

  const upload = async (file: File) => {
    setUploading(true);
    try {
      const res = await uploadDocument(kbId, file);
      const result = res.data.data;
      if (result.document.status === "failed") {
        notice.warning(result.message || "文档已上传，但处理失败");
      } else {
        notice.success(result.message || "上传成功");
      }
      load({ page: 1 });
    } catch (error) {
      notice.error((isAxiosError(error) && error.response?.data?.message) || "上传失败");
    } finally {
      setUploading(false);
    }
    return false;
  };

  const remove = async (id: number) => {
    try {
      await deleteDocument(id);
      notice.success("删除成功");
      const page = data?.items.length === 1 ? Math.max(1, request.page - 1) : request.page;
      load({ page });
    } catch {
      notice.error("删除文档失败");
    }
  };

  return (
    <div className="workspace-page library-page">
      {holder}
      <Link to="/knowledge-bases" className="doc-back"><ArrowLeftOutlined /> 我的知识库</Link>
      <div className="page-heading" ref={heading}>
        <div>
          <h1>{kbName || "文档管理"}</h1>
          {data && <p>{data.total} 份文档</p>}
        </div>
        <Upload beforeUpload={upload} showUploadList={false} accept={ALLOWED_EXTENSIONS.join(",")} disabled={uploading || !kbName}>
          <Button size="large" type="primary" icon={<UploadOutlined />} disabled={!kbName} loading={uploading}>
            上传文档
          </Button>
        </Upload>
      </div>
      {failed && (
        <Alert
          className="doc-error" type="error" showIcon title={data ? "更新处理状态失败" : "加载文档失败"}
          action={<Button onClick={() => load({ ...request })}>重试</Button>}
        />
      )}
      {!data ? (
        !failed && <div className="library-placeholder"><Spin aria-label="正在加载文档" /></div>
      ) : !data.items.length ? (
        <div className="panel library-placeholder">
          <Empty description="暂无文档，支持上传 PDF、DOCX、Markdown、TXT 和 HTML 文件" />
        </div>
      ) : (
        <div className="panel doc-list">
          <div className="doc-row doc-labels" aria-hidden="true">
            <span>文件名</span><span>状态</span><span>切片数</span><span>上传时间</span><span>操作</span>
          </div>
          {data.items.map((doc) => {
            const label = Object.hasOwn(statusLabels, doc.status) ? statusLabels[doc.status] : doc.status;
            const Icon = Object.hasOwn(fileIcons, doc.file_type) ? fileIcons[doc.file_type] : FileTextOutlined;
            return (
              <article key={doc.id} className="doc-row">
                <div className="doc-file">
                  <span className="doc-icon" data-type={doc.file_type}><Icon /></span>
                  <div className="ellipsis">
                    <button type="button" className="ellipsis" title={doc.filename} onClick={() => setPreview(doc)}>
                      {doc.filename}
                    </button>
                    <small>{doc.file_type.toUpperCase()} · {formatSize(doc.file_size)}</small>
                  </div>
                </div>
                <Tooltip title={doc.status === "failed" && failureHint}>
                  <span className="doc-status" data-status={doc.status}>{label}</span>
                </Tooltip>
                <span className="doc-count">{doc.chunk_count ?? 0}<span> 个切片</span></span>
                <time dateTime={doc.created_at}>{localTime(doc.created_at)}</time>
                <div className="library-actions">
                  <Button type="text" title="预览" aria-label={`预览${doc.filename}`} icon={<EyeOutlined />} onClick={() => setPreview(doc)} />
                  <Popconfirm
                    title="确定删除这个文档？" description="上传的原文件将被删除，相关切片将停止参与检索。"
                    okText="删除" cancelText="取消" okButtonProps={{ danger: true }} onConfirm={() => remove(doc.id)}
                  >
                    <Button type="text" title="删除" aria-label={`删除${doc.filename}`} icon={<DeleteOutlined />} />
                  </Popconfirm>
                </div>
              </article>
            );
          })}
        </div>
      )}
      {data && (
        <Pagination
          className="library-pagination" align="end" responsive hideOnSinglePage showSizeChanger={false}
          total={data.total} current={request.page} pageSize={DEFAULT_PAGE_SIZE}
          onChange={(page) => {
            load({ page });
            heading.current?.scrollIntoView({ block: "nearest" });
          }}
        />
      )}
      {preview && <DocumentPreview doc={preview} close={() => setPreview(undefined)} />}
    </div>
  );
}

export default function DocumentList() {
  const { kbId } = useParams<{ kbId: string }>();
  // 直接从侧栏切换知识库时，重置列表、分页、预览与上传状态。
  return <LibraryDocuments key={kbId} kbId={Number(kbId)} />;
}
