import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router";
import "@fontsource/noto-sans-tc/500.css";
import "@fontsource/noto-sans-tc/600.css";
import "./index.css";
import App from "./App";

const root = document.getElementById("root");
if (!root) throw new Error("index.html 缺少 #root");
createRoot(root).render(
  <StrictMode>
    {/* useTransitions={false}: render each URL change at once. With transitions, a second filter
        change made before the re-render (blur of the domain box + click on a checkbox) was built
        from the old URL and dropped the first one. */}
    <BrowserRouter useTransitions={false}>
      <App />
    </BrowserRouter>
  </StrictMode>,
);
