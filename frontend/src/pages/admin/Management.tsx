import type { ReactNode } from "react";
import { Alert, Button } from "antd";
import "./Management.css";

type ManagementProps = {
  title: string;
  summary: string;
  failed: boolean;
  retry: () => void;
  children: ReactNode;
};

export default function Management({ title, summary, failed, retry, children }: ManagementProps) {
  return (
    <div className="workspace-page admin-page">
      <div className="page-heading"><div><h1>{title}</h1><p>{summary}</p></div></div>
      {failed ? (
        <Alert type="error" showIcon title="列表加载失败" action={<Button onClick={retry}>重试</Button>} />
      ) : <div className="panel admin-table">{children}</div>}
    </div>
  );
}
