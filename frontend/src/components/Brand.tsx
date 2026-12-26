import { APP_NAME } from "../utils/constants";

export default function Brand({ compact = false }: { compact?: boolean }) {
  return (
    <span className="brand">
      <img src="/brand.svg" alt={compact ? APP_NAME : ""} />
      {!compact && APP_NAME}
    </span>
  );
}
