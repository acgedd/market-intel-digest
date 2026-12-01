import { Navigate, Route, Routes } from "react-router";
import Layout from "./components/Layout";
import RequireAuth from "./components/RequireAuth";
import { AuthProvider } from "./lib/auth";
import { NOT_OPEN_ITEMS } from "./nav";
import ActivityPage from "./pages/ActivityPage";
import CuratePage from "./pages/CuratePage";
import LoginPage from "./pages/LoginPage";
import NewsletterPage from "./pages/NewsletterPage";
import NotFoundPage from "./pages/NotFoundPage";
import NotOpenPage from "./pages/NotOpenPage";
import ReportDetailPage from "./pages/ReportDetailPage";
import ReportsPage from "./pages/ReportsPage";

export default function App() {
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
          <Route path="reports" element={<ReportsPage />} />
          <Route path="curate" element={<CuratePage />} />
          <Route path="newsletter" element={<NewsletterPage />} />
          <Route path="reports/:id" element={<ReportDetailPage />} />
          {NOT_OPEN_ITEMS.map((item) => (
            <Route key={item.path} path={item.path.slice(1)} element={<NotOpenPage label={item.label} />} />
          ))}
        </Route>
        <Route path="*" element={<NotFoundPage />} />
      </Routes>
    </AuthProvider>
  );
}
