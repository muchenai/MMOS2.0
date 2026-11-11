import { lazy, Suspense } from "react";
import { Tabs } from "antd";
import { PageState } from "@mmos/ui";
import type { Capabilities } from "../projects/api";
import { outputAttendanceAccess } from "./access";
import { AttendanceTestClockBanner } from "../attendance-test-clock/AttendanceTestClock";

const OutputPage = lazy(() => import("../output/OutputPage"));
const AttendancePage = lazy(() => import("../attendance/AttendancePage"));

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
  const selected =
    path === "/output-attendance"
      ? access.output
        ? "output"
        : "attendance"
      : path.startsWith("/attendance")
        ? "attendance"
        : "output";
  if (!access[selected]) return <PageState state="forbidden" />;

  return (
    <section aria-label="产出出勤" className="oa-workspace">
      <h1 id="page-title" tabIndex={-1}>
        产出出勤
      </h1>
      {selected === "attendance" && <AttendanceTestClockBanner />}
      <Tabs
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
                      <AttendancePage
                        path={
                          path === "/output-attendance" ? "/attendance" : path
                        }
                        capabilities={capabilities}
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
