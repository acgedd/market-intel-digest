import { render } from "@testing-library/react";
import { MemoryRouter, useLocation } from "react-router";
import App from "../App";

function Where() {
  const loc = useLocation();
  return <div data-testid="where">{loc.pathname + loc.search}</div>;
}

/** The whole app at `path`, plus a probe showing the current URL (data-testid="where"). */
export function renderApp(path: string) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <App />
      <Where />
    </MemoryRouter>,
  );
}
