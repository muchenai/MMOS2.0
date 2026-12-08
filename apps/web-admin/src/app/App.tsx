import { AuthenticatedApp } from "./AuthenticatedApp";
import { FeishuLoginPage } from "../features/auth/FeishuLoginPage";
import { useAuthSession } from "../features/auth/useAuthSession";
import { TrainingCheckoutPage } from "../features/hr/TrainingCheckoutPage";
import { AppErrorBoundary } from "../shared/components/AppErrorBoundary";

export function App() {
  return (
    <AppErrorBoundary scope="app">
      {window.location.pathname === "/training-checkout" ? <TrainingCheckoutPage /> : <EmployeeApp />}
    </AppErrorBoundary>
  );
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
      />
    );
  }
  return <AuthenticatedApp key={auth.session.user.id} auth={auth} />;
}
