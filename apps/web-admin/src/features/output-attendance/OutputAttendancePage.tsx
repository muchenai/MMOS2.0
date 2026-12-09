import { lazy, Suspense, useRef } from "react";
import { Tabs } from "antd";
import { PageState, useStickyStack } from "@mmos/ui";
import type { Capabilities } from "../projects/api";
import { outputAttendanceAccess } from "./access";
import { AttendanceTestClockBanner } from "../attendance-test-clock/AttendanceTestClock";
import "./workspace.css";

const OutputPage = lazy(() => import("../output/OutputPage"));
const AttendanceMonthPage = lazy(() => import("../attendance-month/AttendanceMonthPage"));
const workspaceLayers = [":scope > .ant-tabs > .ant-tabs-nav"];

export default function OutputAttendancePage({
  path,
  capabilities,
  navigate,
}: {
  path: string;
  capabilities: Capabilities;
  navigate: (path: string) => void;
}) {
  const access = outputAttendanceAccess(capabilities);
  const requestedSection =
    path === "/output-attendance" && typeof window !== "undefined"
      ? new URLSearchParams(window.location.search).get("section")
      : null;
  const selected =
    path === "/output-attendance"
      ? requestedSection === "attendance" && access.attendance
        ? "attendance"
        : access.output
          ? "output"
          : "attendance"
      : path.startsWith("/attendance")
        ? "attendance"
        : "output";
  const root = useRef<HTMLElement>(null);
  useStickyStack(root, access[selected] ? workspaceLayers : undefined);
  if (!access[selected]) return <PageState state="forbidden" />;

  const isList = path === "/output-attendance" || path === "/outputs" || path === "/attendance";
  return (
    <section ref={root} aria-label="产出出勤" className={isList ? "oa-workspace erp-sticky-list" : "oa-workspace"}
      id={isList ? "page-title" : undefined} tabIndex={isList ? -1 : undefined}>
      {selected === "attendance" && <AttendanceTestClockBanner />}
      <Tabs
        className="erp-control-tabs"
        activeKey={selected}
        destroyOnHidden
        onChange={(key) =>
          navigate(key === "attendance" ? "/attendance" : "/outputs")
        }
        items={[
          ...(access.output
            ? [
                {
                  key: "output",
                  label: "产出收集",
                  children: (
                    <Suspense fallback={<PageState state="loading" />}>
                      <OutputPage
                        path={path === "/output-attendance" ? "/outputs" : path}
                        capabilities={capabilities}
                        navigate={navigate}
                      />
                    </Suspense>
                  ),
                },
              ]
            : []),
          ...(access.attendance
            ? [
                {
                  key: "attendance",
                  label: "出勤提报",
                  children: (
                    <Suspense fallback={<PageState state="loading" />}>
                      <AttendanceMonthPage
                        path={path === "/output-attendance" ? "/attendance" : path}
                        navigate={navigate}
                      />
                    </Suspense>
                  ),
                },
              ]
            : []),
        ]}
      />
    </section>
  );
}
