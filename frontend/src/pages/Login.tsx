import { login } from "../api/auth";
import AuthPanel from "../components/AuthPanel";

export default function Login() {
  return <AuthPanel action={login} mode="login" />;
}
