import type { ReactNode } from "react";
import { ProjectRead } from "./projectFinancialContext";
export function ProjectFinancialRead({ children }: { children: ReactNode }) {
  return <ProjectRead.Provider value>{children}</ProjectRead.Provider>;
}
