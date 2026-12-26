import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { Button, Form, Input, message } from "antd";
import { LockOutlined, UserOutlined } from "@ant-design/icons";
import { isAxiosError } from "axios";
import type { login, LoginRequest } from "../api/auth";
import { useAuthStore } from "../store/authStore";
import Brand from "./Brand";
import "./AuthPanel.css";

type AuthProps = { mode: "login" | "register"; action: typeof login };

export default function AuthPanel({ mode, action }: AuthProps) {
  const [loading, setLoading] = useState(false);
  const [notice, holder] = message.useMessage();
  const navigate = useNavigate();
  const signIn = useAuthStore((s) => s.login);
  const registering = mode === "register";
  const label = registering ? "注册" : "登录";

  const submit = async (values: LoginRequest) => {
    setLoading(true);
    try {
      const result = await action(values);
      signIn(result.data.data);
      navigate("/dashboard", { replace: true });
    } catch (error) {
      notice.error((isAxiosError(error) && error.response?.data?.message) || label + "失败，请稍后重试");
    } finally {
      setLoading(false);
    }
  };

  return (
    <main className="auth-page">
      {holder}
      <div className="auth-panel">
        <section className="auth-art">
          <Brand />
          <div>
            <h2>你的知识工作台</h2>
            <p>整理文档，查找答案，让 Agent 帮你完成任务。</p>
          </div>
        </section>
        <section className="auth-form">
          <h1>{registering ? "创建账户" : "欢迎回来"}</h1>
          <Form<LoginRequest> name={mode} layout="vertical" size="large" requiredMark={false} onFinish={submit}>
            <Form.Item name="username" label="用户名" rules={[
              { required: true, whitespace: true, message: "请输入用户名" },
              ...(registering ? [{ min: 3, max: 50, message: "用户名长度为 3 至 50 个字符" }] : []),
            ]}>
              <Input prefix={<UserOutlined />} placeholder={registering ? "3 至 50 个字符" : "请输入用户名"} autoComplete="username" />
            </Form.Item>
            <Form.Item name="password" label="密码" rules={[
              { required: true, message: "请输入密码" },
              ...(registering ? [{ min: 6, max: 50, message: "密码长度为 6 至 50 个字符" }] : []),
            ]}>
              <Input.Password prefix={<LockOutlined />} placeholder={registering ? "6 至 50 个字符" : "请输入密码"}
                autoComplete={registering ? "new-password" : "current-password"} />
            </Form.Item>
            <Button type="primary" htmlType="submit" loading={loading} block>{label}</Button>
          </Form>
          <p>{registering ? "已有账户？" : "还没有账户？"}
            <Link to={registering ? "/login" : "/register"}>{registering ? "立即登录" : "立即注册"}</Link>
          </p>
        </section>
      </div>
    </main>
  );
}
