import { useEffect, useState } from "react";

/** 独立加载可重试的只读区域，切页或重试时忽略旧请求的结果。 */
export function useResource<T>(load: () => Promise<T>) {
  const [data, setData] = useState<T>();
  const [failed, setFailed] = useState(false);
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    let active = true;
    setData(undefined);
    setFailed(false);
    load().then(
      (value) => { if (active) setData(value); },
      () => { if (active) setFailed(true); },
    );
    return () => { active = false; };
  }, [load, revision]);
  return { data, failed, reload: () => setRevision((v) => v + 1) };
}
