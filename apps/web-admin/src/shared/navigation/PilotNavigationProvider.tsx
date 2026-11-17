import { useState, type ReactNode } from "react";
import { initialPilotFilters, PilotNavigationContext, type QuotationReturnContext } from "./pilotNavigation";

export function PilotNavigationProvider({ path, children }: { path: string; children: ReactNode }) {
  const [filters, setFilters] = useState(initialPilotFilters);
  const [route, setRoute] = useState<{ path: string; quotationProject?: string; acceptanceProject?: string; quotationReturn?: QuotationReturnContext }>({ path });
  if (route.path !== path) {
    const project = /^\/projects\/([1-9]\d*)(?:\/[a-z-]+)*$/.exec(path)?.[1];
    const quotation = /^\/quotations\/([1-9]\d*)(?:\/(?:edit|amend|adjustments|(?:history|amendments)\/[1-9]\d*))?$/.exec(route.path)?.[1];
    const nextQuotation = /^\/quotations\/([1-9]\d*)(?:\/.*)?$/.exec(path)?.[1];
    const sourceProject = /^\/projects\/([1-9]\d*)(?:\/[a-z-]+)*$/.exec(route.path)?.[1];
    const quotationReturn: QuotationReturnContext | undefined = nextQuotation && (sourceProject === nextQuotation || route.path === "/trials" || route.path === `/trials/${nextQuotation}`)
      ? { projectId: nextQuotation, path: route.path, projectList: sourceProject ? route.quotationProject === sourceProject ? "/quotations" : route.acceptanceProject === sourceProject ? "/acceptances" : "/projects" : undefined }
      : nextQuotation && quotation === nextQuotation ? route.quotationReturn : undefined;
    const returningToProject = project && route.quotationReturn?.projectId === project
      ? route.quotationReturn.projectList : undefined;
    // Observe committed router state, never attempted navigation. This means a
    // leave guard refusal cannot overwrite the return destination.
    setRoute({ path, quotationReturn,
      quotationProject: returningToProject ? returningToProject === "/quotations" ? project : undefined
        : project && (route.path === "/quotations" || quotation === project || route.quotationProject === project) ? project : undefined,
      acceptanceProject: returningToProject ? returningToProject === "/acceptances" ? project : undefined
        : project && (route.path === "/acceptances" || route.acceptanceProject === project) ? project : undefined,
    });
  }
  return <PilotNavigationContext.Provider value={{ filters, setFilters, quotationProject: route.quotationProject, acceptanceProject: route.acceptanceProject, quotationReturn: route.quotationReturn }}>{children}</PilotNavigationContext.Provider>;
}
