import { createContext, useContext } from "react";
export const ProjectRead = createContext(false);
export const useProjectFinancialRead = () => useContext(ProjectRead);
