import { AuthenticatedApp } from "./AuthenticatedApp";
import { FeishuLoginPage } from "../features/auth/FeishuLoginPage";
import { useAuthSession } from "../features/auth/useAuthSession";

export function App() {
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
