import { domAnimation, LazyMotion, MotionConfig } from "motion/react";
import { Navigate, Route, Routes, useLocation } from "react-router";
import Layout from "./components/Layout";
import RequireAuth from "./components/RequireAuth";
import { AuthProvider } from "./lib/auth";
import { LanguageProvider } from "./lib/i18n";
import { ToastProvider } from "./lib/toasts";
import { NOT_OPEN_ITEMS } from "./nav";
import ActivityPage from "./pages/ActivityPage";
import CuratePage from "./pages/CuratePage";
import LoginPage from "./pages/LoginPage";
import NewsletterPage from "./pages/NewsletterPage";
import NotFoundPage from "./pages/NotFoundPage";
import NotOpenPage from "./pages/NotOpenPage";
import ReportDetailPage from "./pages/ReportDetailPage";
import SettingsPage from "./pages/SettingsPage";
import UploadPage from "./pages/UploadPage";

/** The old report list page is gone: /reports goes to /curate and keeps the filters in the address. */
function ReportsRedirect() {
  const { search } = useLocation();
  return <Navigate to={{ pathname: "/curate", search }} replace />;
}

export default function App() {
  return (
    <LanguageProvider>
      {/* Motion (docs/superpowers/specs/2026-12-06-motion-design.md): reduced motion from the system drops movement and
          keeps fades; `strict` makes a stray full `motion.*` component an error (only the small `m.*` is used). The
          features load with the page, not later: content that starts at opacity 0 must never wait on a second file.
          Toasts sit outside the routes, so the login page shows the signed-in / signed-out toasts too. */}
      <MotionConfig reducedMotion="user">
        <LazyMotion features={domAnimation} strict>
          <ToastProvider>
            <AppRoutes />
          </ToastProvider>
        </LazyMotion>
      </MotionConfig>
    </LanguageProvider>
  );
}

function AppRoutes() {
  return (
      <AuthProvider>
        <Routes>
          <Route path="/login" element={<LoginPage />} />
          <Route
            element={
              <RequireAuth>
                <Layout />
              </RequireAuth>
            }
          >
            <Route index element={<Navigate to="/activity" replace />} />
            <Route path="activity" element={<ActivityPage />} />
            <Route path="reports" element={<ReportsRedirect />} />
            <Route path="curate" element={<CuratePage />} />
            <Route path="newsletter" element={<NewsletterPage />} />
            <Route path="settings" element={<SettingsPage />} />
            <Route path="upload" element={<UploadPage />} />
            <Route path="reports/:id" element={<ReportDetailPage />} />
            {NOT_OPEN_ITEMS.map((item) => (
              <Route key={item.path} path={item.path.slice(1)} element={<NotOpenPage labelKey={item.labelKey} />} />
            ))}
          </Route>
          <Route path="*" element={<NotFoundPage />} />
        </Routes>
      </AuthProvider>
  );
}
