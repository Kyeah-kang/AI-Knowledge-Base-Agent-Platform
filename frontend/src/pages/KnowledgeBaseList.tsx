import { useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import {
  Alert, Button, Empty, Form, Input, Modal, Pagination, Popconfirm, Spin, Tooltip, message,
} from "antd";
import {
  ArrowRightOutlined, CodeOutlined, ContactsOutlined, DeleteOutlined, EditOutlined,
  GlobalOutlined, HighlightOutlined, PlusOutlined, ProductOutlined, TeamOutlined,
} from "@ant-design/icons";
import { isAxiosError } from "axios";
import {
  getKnowledgeBases, createKnowledgeBase, updateKnowledgeBase, deleteKnowledgeBase,
  type KnowledgeBase, type PaginatedData,
} from "../api/knowledgeBase";
import { useRefreshLibraries } from "../components/LibraryShortcuts";
import { DEFAULT_PAGE_SIZE } from "../utils/constants";
import { localTime } from "../lib/apiTime";
import "./Library.css";

const icons = [ProductOutlined, CodeOutlined, HighlightOutlined, GlobalOutlined, TeamOutlined, ContactsOutlined];
type LibraryForm = Pick<KnowledgeBase, "name" | "description">;

export default function KnowledgeBaseList() {
  const [search, setSearch] = useSearchParams();
  const [notice, holder] = message.useMessage();
  const refreshLibraries = useRefreshLibraries();
  const heading = useRef<HTMLDivElement>(null);
  const [request, load] = useState({ page: 1 });
  const [data, setData] = useState<PaginatedData<KnowledgeBase> | null>(null);
  const [failed, setFailed] = useState(false);
  const [editing, setEditing] = useState<KnowledgeBase | null>(null);
  const [saving, setSaving] = useState(false);
  const creating = search.get("create") === "1";

  useEffect(() => {
    let active = true;
    setData(null);
    setFailed(false);
    getKnowledgeBases(request.page, DEFAULT_PAGE_SIZE)
      .then(({ data }) => {
        if (active) setData(data.data);
      })
      .catch(() => {
        if (active) setFailed(true);
      });
    return () => { active = false; };
  }, [request]);

  const closeEditor = () => {
    setEditing(null);
    if (creating) {
      const next = new URLSearchParams(search);
      next.delete("create");
      setSearch(next, { replace: true });
    }
  };

  const save = async (values: LibraryForm) => {
    if (saving) return;
    setSaving(true);
    try {
      if (editing) {
        await updateKnowledgeBase(editing.id, values);
      } else {
        await createKnowledgeBase(values);
      }
      notice.success(editing ? "更新成功" : "创建成功");
      closeEditor();
      refreshLibraries();
      // 列表按更新时间倒序，新建和修改后的知识库都在第一页。
      load({ page: 1 });
      heading.current?.scrollIntoView({ block: "nearest" });
    } catch (error) {
      notice.error((isAxiosError(error) && error.response?.data?.message) || "保存知识库失败");
    } finally {
      setSaving(false);
    }
  };

  const remove = async (id: number) => {
    try {
      await deleteKnowledgeBase(id);
      notice.success("删除成功");
      refreshLibraries();
      const page = data?.items.length === 1 ? Math.max(1, request.page - 1) : request.page;
      load({ page });
    } catch {
      notice.error("删除知识库失败");
    }
  };

  return (
    <div className="workspace-page library-page">
      {holder}
      <div className="page-heading" ref={heading}>
        <div>
          <h1>我的知识库</h1>
          {data && (
            <p>
              {data.total} 个知识库 · {data.total > data.items.length && "本页 "}
              {data.items.reduce((sum, kb) => sum + kb.doc_count, 0).toLocaleString()} 份文档
            </p>
          )}
        </div>
        <Button
          size="large" type="primary" icon={<PlusOutlined />}
          onClick={() => setSearch({ create: "1" }, { replace: true })}
        >
          新建知识库
        </Button>
      </div>
      {failed ? (
        <Alert
          type="error" showIcon title="加载知识库失败"
          action={<Button onClick={() => load({ ...request })}>重试</Button>}
        />
      ) : !data ? (
        <div className="library-placeholder"><Spin aria-label="正在加载知识库" /></div>
      ) : data.items.length === 0 ? (
        <div className="panel library-placeholder">
          <Empty description="还没有知识库，点击「新建知识库」开始整理文档" />
        </div>
      ) : (
        <div className="library-grid">
          {data.items.map((kb, index) => {
            const Icon = icons[index % icons.length];
            return (
              <article key={kb.id} className="panel library-card">
                <div className="library-actions">
                  <Tooltip
                    trigger={["hover", "focus", "click"]}
                    title={`ID ${kb.id} · 创建于 ${localTime(kb.created_at)}`}
                  >
                    <button type="button" className="library-icon" aria-label={`查看${kb.name}的创建信息`}>
                      <Icon />
                    </button>
                  </Tooltip>
                  <Button
                    type="text" title="编辑" aria-label={`编辑${kb.name}`}
                    icon={<EditOutlined />} onClick={() => setEditing(kb)}
                  />
                  <Popconfirm
                    title="确定删除这个知识库？" description="库内文档将从列表移除，相关切片将停止参与检索。"
                    okText="删除" cancelText="取消" okButtonProps={{ danger: true }} onConfirm={() => remove(kb.id)}
                  >
                    <Button type="text" title="删除" aria-label={`删除${kb.name}`} icon={<DeleteOutlined />} />
                  </Popconfirm>
                </div>
                <Link className="library-link" to={`/knowledge-bases/${kb.id}/documents`}>
                  <h2 title={kb.name}>{kb.name}</h2>
                  <p title={kb.description || undefined}>{kb.description || "暂无描述"}</p>
                  <div className="library-meta">
                    {kb.doc_count} 份文档
                    <span>查看文档 <ArrowRightOutlined /></span>
                  </div>
                </Link>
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
      <Modal
        title={editing ? "编辑知识库" : "新建知识库"} open={creating || !!editing}
        onCancel={() => { if (!saving) closeEditor(); }} destroyOnHidden
        okText="保存" cancelText="取消" confirmLoading={saving} cancelButtonProps={{ disabled: saving }}
        okButtonProps={{ htmlType: "submit", form: "library-editor" }}
      >
        <Form<LibraryForm>
          id="library-editor" key={editing?.id ?? "new"} layout="vertical" disabled={saving}
          initialValues={editing || undefined} onFinish={save}
        >
          <Form.Item name="name" label="名称" rules={[{ required: true, whitespace: true, message: "请输入名称" }]}>
            <Input placeholder="知识库名称" maxLength={100} />
          </Form.Item>
          <Form.Item name="description" label="描述">
            <Input.TextArea rows={3} placeholder="知识库描述（可选）" />
          </Form.Item>
        </Form>
      </Modal>
    </div>
  );
}
