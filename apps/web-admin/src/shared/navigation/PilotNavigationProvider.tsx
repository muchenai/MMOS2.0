import { useState, type ReactNode } from "react";
import { initialPilotFilters, PilotNavigationContext } from "./pilotNavigation";

export function PilotNavigationProvider({ path, children }: { path: string; children: ReactNode }) {
  const [filters, setFilters] = useState(initialPilotFilters);
  const [route, setRoute] = useState<{ path: string; quotationProject?: string; acceptanceProject?: string }>({ path });
  if (route.path !== path) {
    const project = /^\/projects\/([1-9]\d*)(?:\/[a-z-]+)*$/.exec(path)?.[1];
    const quotation = /^\/quotations\/([1-9]\d*)(?:\/(?:edit|amend|adjustments|(?:history|amendments)\/[1-9]\d*))?$/.exec(route.path)?.[1];
    // Observe committed router state, never attempted navigation. This means a
    // leave guard refusal cannot overwrite the return destination.
    setRoute({ path,
      quotationProject: project && (route.path === "/quotations" || quotation === project || route.quotationProject === project) ? project : undefined,
      acceptanceProject: project && (route.path === "/acceptances" || route.acceptanceProject === project) ? project : undefined,
    });
  }
  return <PilotNavigationContext.Provider value={{ filters, setFilters, quotationProject: route.quotationProject, acceptanceProject: route.acceptanceProject }}>{children}</PilotNavigationContext.Provider>;
}
