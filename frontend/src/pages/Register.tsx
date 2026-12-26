import { register } from "../api/auth";
import AuthPanel from "../components/AuthPanel";

export default function Register() {
  return <AuthPanel action={register} mode="register" />;
}
