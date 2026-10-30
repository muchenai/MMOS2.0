import { useState } from "react";
import { createRoot } from "react-dom/client";
import { AppProviders } from "../../app/AppProviders";
import { ExternalPeoplePage, ExternalPersonDetail } from "../../features/external-people/ExternalPeople";

export function Preview() {
  const [id, setId] = useState<number>();
  const manage = new URLSearchParams(window.location.search).get("manage") === "1";
  return <main style={{ padding: 16, minWidth: 0 }}>
    {id ? <ExternalPersonDetail key={id} id={id} manageEnabled={manage} navigate={path => setId(Number(path.split("/")[2]) || undefined)} />
      : <ExternalPeoplePage navigate={path => setId(Number(path.split("/")[2]) || undefined)} />}
  </main>;
}
createRoot(document.getElementById("root")!).render(<AppProviders><Preview /></AppProviders>);
