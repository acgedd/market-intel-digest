import { Navigate, Route, Routes } from "react-router";
import Layout from "./components/Layout";
import { NOT_OPEN_ITEMS } from "./nav";
import NotFoundPage from "./pages/NotFoundPage";
import NotOpenPage from "./pages/NotOpenPage";

export default function App() {
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route index element={<Navigate to="/activity" replace />} />
        <Route path="activity" element={<h1 className="text-xl font-semibold">即時動態</h1>} />
        <Route path="reports" element={<h1 className="text-xl font-semibold">最近的報告</h1>} />
        {NOT_OPEN_ITEMS.map((item) => (
          <Route key={item.path} path={item.path.slice(1)} element={<NotOpenPage label={item.label} />} />
        ))}
      </Route>
      <Route path="*" element={<NotFoundPage />} />
    </Routes>
  );
}
