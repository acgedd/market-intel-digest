import { render, screen } from "@testing-library/react";
import { domAnimation, LazyMotion } from "motion/react";
import { MemoryRouter } from "react-router";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { curationItem } from "../test/samples";
import { CurateCard } from "./CurateCard";
import PageTitle from "./PageTitle";
import SavedTick from "./SavedTick";

beforeEach(() => {
  vi.spyOn(console, "error").mockImplementation(() => {});
});

const withMotion = (ui: React.ReactNode) => render(<LazyMotion features={domAnimation} strict>{ui}</LazyMotion>);

describe("SavedTick", () => {
  it("M-01 nothing before the first success; each success draws a new check, hidden from screen readers", () => {
    const { rerender, container } = withMotion(<SavedTick signal={0} />);
    expect(screen.queryByTestId("saved-tick")).toBeNull();
    // the 16px place is kept, so the controls next to it never move
    const place = container.firstElementChild as HTMLElement;
    expect(place).toHaveClass("w-4");
    expect(place).toHaveAttribute("aria-hidden", "true");
    rerender(<LazyMotion features={domAnimation} strict><SavedTick signal={1} /></LazyMotion>);
    const first = screen.getByTestId("saved-tick");
    expect(first.querySelector("svg path")).not.toBeNull();
    rerender(<LazyMotion features={domAnimation} strict><SavedTick signal={2} /></LazyMotion>);
    expect(screen.getByTestId("saved-tick")).not.toBe(first); // a new key: the animation starts again
  });
});

describe("PageTitle", () => {
  it("M-16 the title is still one h1 with its text, masked so the rising text never shows outside its line", () => {
    withMotion(<PageTitle className="mb-4">挑選與歸類</PageTitle>);
    const h1 = screen.getByRole("heading", { level: 1, name: "挑選與歸類" });
    expect(h1).toHaveClass("overflow-hidden", "mb-4", "font-title");
  });
});

describe("CurateCard motion", () => {
  function renderCard(index: number, note: string | null = null) {
    withMotion(
      <MemoryRouter>
        <CurateCard
          item={curationItem(5)}
          index={index}
          from="/curate"
          note={note}
          onSaved={() => {}}
          onLateSaved={() => {}}
          onError={() => {}}
          onSaveStart={() => {}}
          onSaveEnd={() => {}}
        />
      </MemoryRouter>,
    );
    return screen.getByTestId("curate-row");
  }

  it("M-16 the card fades to and from 85% in 0.2 s, and its own opacity is never an inline style (FADED stays in charge)", () => {
    const card = renderCard(0, "已採用");
    expect(card).toHaveClass("opacity-85", "transition-[opacity]", "duration-200");
    expect(card.style.opacity).toBe("");
    // the staggered fade-in is on the wrapper around the card
    expect(card.parentElement).not.toBe(null);
    expect(card.parentElement?.tagName).toBe("DIV");
  });

  it("M-16 cards past the first 10 do not wait for a stagger", () => {
    const card = renderCard(12);
    expect(card.parentElement?.style.opacity ?? "").not.toBe("0");
  });
});
