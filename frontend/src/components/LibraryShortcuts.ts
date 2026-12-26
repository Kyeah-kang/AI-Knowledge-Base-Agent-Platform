import { createContext, useContext } from "react";

export const RefreshLibrariesContext = createContext<() => void>(() => {});

export function useRefreshLibraries() {
  return useContext(RefreshLibrariesContext);
}
