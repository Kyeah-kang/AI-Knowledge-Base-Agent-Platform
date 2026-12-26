import { useEffect, useState } from "react";
import { NavLink, Link } from "react-router-dom";
import { BookOutlined, PlusOutlined, ReloadOutlined } from "@ant-design/icons";
import { Button, Skeleton } from "antd";
import { getKnowledgeBases, type KnowledgeBase } from "../api/knowledgeBase";
import { useRefreshLibraries } from "./LibraryShortcuts";

const colors = ["#4269ee", "#835ae3", "#e27b29", "#079a87", "#da628a", "#437eaa"];

export default function LibraryLinks({ revision }: { revision: number }) {
  const [items, setItems] = useState<KnowledgeBase[]>();
  const [failed, setFailed] = useState(false);
  const refresh = useRefreshLibraries();

  useEffect(() => {
    let active = true;
    setFailed(false);
    getKnowledgeBases(1, colors.length).then(
      ({ data }) => { if (active) setItems(data.data.items); },
      () => { if (active) setFailed(true); },
    );
    return () => { active = false; };
  }, [revision]);

  return (
    <>
      <div className="library-links-heading">
        <Link to="/knowledge-bases">我的知识库</Link>
        <Link to="/knowledge-bases?create=1" aria-label="新建知识库" title="新建知识库"><PlusOutlined /></Link>
      </div>
      <div className="library-links">
        {failed ? (
          <Button type="text" icon={<ReloadOutlined />} onClick={refresh}>重新加载知识库</Button>
        ) : !items ? (
          <Skeleton active title={false} paragraph={{ rows: 2 }} />
        ) : items.length === 0 ? (
          <Link to="/knowledge-bases?create=1">创建第一个知识库</Link>
        ) : items.map((item, index) => (
          <NavLink key={item.id} to={`/knowledge-bases/${item.id}/documents`} title={item.name}>
            <BookOutlined style={{ color: colors[index] }} />
            <span className="ellipsis">{item.name}</span>
          </NavLink>
        ))}
      </div>
    </>
  );
}
