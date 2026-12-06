import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router";
import "@fontsource/noto-sans-tc/500.css";
import "@fontsource/noto-sans-tc/600.css";
import "./index.css";
import App from "./App";
import { FramedNotice } from "./components/FramedNotice";
import { isFramed } from "./lib/framed";

const root = document.getElementById("root");
if (!root) throw new Error("index.html has no #root element");
createRoot(root).render(
  <StrictMode>
    {isFramed(window) ? (
      // Inside another site's frame: only the notice, the app is never started (docs/features/csp_proxy.feature C-06).
      <FramedNotice href={window.location.href} />
    ) : (
      /* useTransitions={false}: render each URL change at once. With transitions, a second filter
         change made before the re-render (blur of the domain box + click on a checkbox) was built
         from the old URL and dropped the first one. */
      <BrowserRouter useTransitions={false}>
        <App />
      </BrowserRouter>
    )}
  </StrictMode>,
);
