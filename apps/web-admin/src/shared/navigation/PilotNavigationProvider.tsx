import { useState, type ReactNode } from "react";
import { createAccountPageStore } from "./pageStateStore";
import {
  detailScopeKey,
  initialPilotFilters,
  PILOT_FILTER_KEYS,
  PilotNavigationContext,
  sanitizeLocalPath,
  type PilotFilters,
  type QuotationReturnContext,
  type ReturnOrigin,
} from "./pilotNavigation";

type RouteState = {
  path: string;
  location: string;
  quotationProject?: string;
  acceptanceProject?: string;
  quotationReturn?: QuotationReturnContext;
  origins: Record<string, ReturnOrigin>;
};

type PersistedRouteMeta = {
  quotationProject?: string;
  acceptanceProject?: string;
  quotationReturn?: QuotationReturnContext;
};

function locationForPath(path: string): string {
  if (typeof window === "undefined") return path;
  const currentPathname = window.location.pathname.replace(/\/$/, "") || "/";
  const normalizedPath = path.replace(/\/$/, "") || "/";
  if (currentPathname === normalizedPath && window.location.search) {
    return normalizedPath + window.location.search;
  }
  return path;
}

function hydratePilotFilters(store: ReturnType<typeof createAccountPageStore>): PilotFilters {
  const hydrated = { ...initialPilotFilters };
  for (const key of PILOT_FILTER_KEYS) {
    const fallback = initialPilotFilters[key];
    hydrated[key] = store.read(`pilot.${key}`, fallback) as never;
  }
  return hydrated;
}

export function PilotNavigationProvider({
  path,
  userId,
  previousLocation,
  children,
}: {
  path: string;
  userId?: number | string;
  previousLocation?: string;
  children: ReactNode;
}) {
  const [store] = useState(() =>
    createAccountPageStore(userId === undefined ? null : String(userId)),
  );
  const [filters, setFilters] = useState<PilotFilters>(() => hydratePilotFilters(store));
  const [route, setRoute] = useState<RouteState>(() => {
    const saved = store.read<PersistedRouteMeta>("nav.pilotRoute", {});
    const scope = detailScopeKey(path);
    const savedOrigin = scope
      ? store.readLru<ReturnOrigin | undefined>("nav.origins", scope, undefined)
      : undefined;
    return {
      path,
      location: locationForPath(path),
      quotationProject: saved.quotationProject,
      acceptanceProject: saved.acceptanceProject,
      quotationReturn: saved.quotationReturn,
      origins: scope && savedOrigin ? { [scope]: savedOrigin } : {},
    };
  });

  if (route.path !== path) {
    const project = /^\/projects\/([1-9]\d*)(?:\/.*)?$/.exec(path)?.[1];
    const quotation = /^\/quotations\/([1-9]\d*)(?:\/(?:edit|amend|adjustments|(?:history|amendments)\/[1-9]\d*))?$/.exec(
      route.path,
    )?.[1];
    const nextQuotation = /^\/quotations\/([1-9]\d*)(?:\/.*)?$/.exec(path)?.[1];
    const sourceProject = /^\/projects\/([1-9]\d*)(?:\/.*)?$/.exec(route.path)?.[1];
    const quotationReturn: QuotationReturnContext | undefined =
      nextQuotation &&
      (sourceProject === nextQuotation ||
        route.path === "/trials" ||
        route.path === `/trials/${nextQuotation}`)
        ? {
            projectId: nextQuotation,
            path: route.path,
            projectList: sourceProject
              ? route.quotationProject === sourceProject
                ? "/quotations"
                : route.acceptanceProject === sourceProject
                  ? "/acceptances"
                  : "/projects"
              : undefined,
          }
        : nextQuotation && quotation === nextQuotation
          ? route.quotationReturn
          : undefined;
    const returningToProject =
      project && route.quotationReturn?.projectId === project
        ? route.quotationReturn.projectList
        : undefined;
    const nextQuotationProject = returningToProject
      ? returningToProject === "/quotations"
        ? project
        : undefined
      : project &&
          (route.path === "/quotations" ||
            quotation === project ||
            route.quotationProject === project)
        ? project
        : undefined;
    const nextAcceptanceProject = returningToProject
      ? returningToProject === "/acceptances"
        ? project
        : undefined
      : project && (route.path === "/acceptances" || route.acceptanceProject === project)
        ? project
        : undefined;

    const prevScope = detailScopeKey(route.path);
    const nextScope = detailScopeKey(path);
    let nextOrigins = route.origins;
    if (nextScope && nextScope !== prevScope) {
      const prevOrigin = prevScope
        ? route.origins[prevScope] ??
          store.readLru<ReturnOrigin | undefined>("nav.origins", prevScope, undefined)
        : undefined;
      const isReturningToOrigin = Boolean(
        prevOrigin &&
          (prevOrigin.pathname === path || detailScopeKey(prevOrigin.pathname) === nextScope),
      );
      if (isReturningToOrigin) {
        if (prevScope) {
          store.removeLru("nav.origins", prevScope);
          const copy = { ...nextOrigins };
          delete copy[prevScope];
          nextOrigins = copy;
        }
        const existingParent =
          nextOrigins[nextScope] ??
          store.readLru<ReturnOrigin | undefined>("nav.origins", nextScope, undefined);
        if (existingParent) {
          nextOrigins = { ...nextOrigins, [nextScope]: existingParent };
        }
      } else {
        const candidateLocation =
          previousLocation && sanitizeLocalPath(previousLocation)?.pathname === route.path
            ? previousLocation
            : route.location;
        const validPrev = sanitizeLocalPath(candidateLocation);
        if (validPrev && validPrev.pathname === route.path) {
          store.writeLru("nav.origins", nextScope, validPrev, 30);
          nextOrigins = { ...nextOrigins, [nextScope]: validPrev };
        }
      }
    } else if (!nextScope && prevScope) {
      store.removeLru("nav.origins", prevScope);
      if (prevScope in nextOrigins) {
        const copy = { ...nextOrigins };
        delete copy[prevScope];
        nextOrigins = copy;
      }
    }

    store.write<PersistedRouteMeta>("nav.pilotRoute", {
      quotationProject: nextQuotationProject,
      acceptanceProject: nextAcceptanceProject,
      quotationReturn,
    });

    // Observe committed router state, never attempted navigation. This means a
    // leave guard refusal cannot overwrite the return destination.
    setRoute({
      path,
      location: locationForPath(path),
      quotationReturn,
      quotationProject: nextQuotationProject,
      acceptanceProject: nextAcceptanceProject,
      origins: nextOrigins,
    });
  }

  return (
    <PilotNavigationContext.Provider
      value={{
        filters,
        setFilters,
        store,
        origins: route.origins,
        quotationProject: route.quotationProject,
        acceptanceProject: route.acceptanceProject,
        quotationReturn: route.quotationReturn,
      }}
    >
      {children}
    </PilotNavigationContext.Provider>
  );
}
