/** Synthetic browser fixture; never imported by production routes. */
import { useState } from "react";
import { createRoot } from "react-dom/client";
import { Button, Space } from "antd";
import { AppProviders } from "../../app/AppProviders";
import { ReminderCenter } from "../../features/reminders/ReminderCenter";

export function Harness() {
  const [path, setPath] = useState("/workbench");
  return <AppProviders><header style={{ display: "flex", justifyContent: "space-between", padding: 20, borderBottom: "1px solid #ddd" }}><strong>MMOS</strong><Space size={16}><Button>待办</Button><ReminderCenter navigate={setPath} /></Space></header><main style={{ padding: 24 }}><h1>工作台</h1><output>{path}</output></main></AppProviders>;
}
createRoot(document.getElementById("root")!).render(<Harness />);
