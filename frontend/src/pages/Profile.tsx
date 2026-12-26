import { useState } from "react";
import { Button, Form, Input, Tag, message } from "antd";
import { isAxiosError } from "axios";
import { updateProfile } from "../api/user";
import { useAuthStore } from "../store/authStore";
import "./Profile.css";

export default function Profile() {
  const { user, setUser } = useAuthStore();
  const [loading, setLoading] = useState(false);
  const [notice, holder] = message.useMessage();
  const [form] = Form.useForm<{ nickname: string }>();

  const save = async ({ nickname }: { nickname: string }) => {
    setLoading(true);
    try {
      const res = await updateProfile({ nickname: nickname.trim() });
      setUser(res.data.data);
      form.setFieldsValue({ nickname: res.data.data.nickname || "" });
      notice.success("资料已更新");
    } catch (error) {
      notice.error((isAxiosError(error) && error.response?.data?.message) || "更新失败，请重试");
    } finally {
      setLoading(false);
    }
  };

  if (!user) return null;
  const name = user.nickname || user.username;
  return (
    <div className="workspace-page profile-page">
      {holder}
      <div className="page-heading"><h1>个人中心</h1></div>
      <div className="profile-grid">
        <section className="panel profile-card">
          <span className="user-monogram">{Array.from(name)[0]?.toUpperCase()}</span>
          <h2>{name}</h2>
          <Tag color="blue">{user.is_admin ? "管理员" : "普通用户"}</Tag>
          <dl>
            <dt>用户名</dt><dd>{user.username}</dd>
            <dt>用户 ID</dt><dd>{user.id}</dd>
          </dl>
        </section>
        <section className="panel profile-edit">
          <h2>编辑资料</h2>
          <Form form={form} layout="vertical" size="large" onFinish={save} initialValues={{ nickname: user.nickname || "" }}>
            <Form.Item name="nickname" label="昵称" extra="昵称会显示在工作台和账户菜单中，留空时显示用户名。">
              <Input placeholder={user.username} maxLength={50} disabled={loading} allowClear />
            </Form.Item>
            <Button type="primary" htmlType="submit" loading={loading}>保存修改</Button>
          </Form>
        </section>
      </div>
    </div>
  );
}
