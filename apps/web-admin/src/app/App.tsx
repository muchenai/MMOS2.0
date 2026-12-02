import { AuthenticatedApp } from "./AuthenticatedApp";
import { FeishuLoginPage } from "../features/auth/FeishuLoginPage";
import { useAuthSession } from "../features/auth/useAuthSession";
import { TrainingCheckoutPage } from "../features/hr/TrainingCheckoutPage";

export function App() {
  if (window.location.pathname === "/training-checkout") return <TrainingCheckoutPage />;
  return <EmployeeApp />;
}

function EmployeeApp() {
  const auth = useAuthSession();
  if (auth.loading || !auth.session?.authenticated || !auth.session.user) {
    return (
      <FeishuLoginPage
        loading={auth.loading}
        session={auth.session}
        error={auth.error}
        onLogin={auth.login}
        onRetry={() => void auth.refresh()}
      />
    );
  }
  return <AuthenticatedApp key={auth.session.user.id} auth={auth} />;
}
