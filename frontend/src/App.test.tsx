import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "./App";
import { mockApi } from "./test-utils";

const integrations = { apify: { configured: true }, groq: { configured: true, model: null } };
const followUps = {
  count: 2, due: 1, stale: 1,
  items: [
    { id: "a", name: "Óptica Centro", status: "contactado", priority: "alta", follow_up: { kind: "due", date: "2026-10-19", days_late: 0 } },
    { id: "b", name: "Bazar Sur", status: "propuesta", priority: null, follow_up: { kind: "stale", since: "2026-10-15T10:00:00Z", hours: 98 } },
  ],
};

beforeEach(() => {
  window.location.hash = "#/busquedas";
  localStorage.clear();
  sessionStorage.clear();
});
afterEach(() => vi.unstubAllGlobals());

describe("menú y avisos de seguimiento", () => {
  it("el menú se colapsa para pantalla dividida y lo recuerda", async () => {
    const user = userEvent.setup();
    mockApi({ "GET /api/integrations": () => ({ json: integrations }), "GET /api/searches": () => ({ json: [] }) });
    const { container, unmount } = render(<App />);
    const app = container.querySelector(".app")!;
    expect(app).not.toHaveClass("collapsed");
    await user.click(screen.getByRole("button", { name: "Colapsar menú" }));
    expect(app).toHaveClass("collapsed");
    // colapsado, cada sección sigue accesible por su nombre y con tooltip
    expect(screen.getByRole("link", { name: /Mis prospectos/ })).toHaveAttribute("title", "Mis prospectos");
    unmount();

    render(<App />);
    expect(document.querySelector(".app")).toHaveClass("collapsed");
    await user.click(screen.getByRole("button", { name: "Expandir menú" }));
    expect(document.querySelector(".app")).not.toHaveClass("collapsed");
    expect(localStorage.getItem("lpr.sidebar.collapsed")).toBe("0");
  });

  it("al abrir la app avisa qué prospectos piden seguimiento y lleva a verlos", async () => {
    const user = userEvent.setup();
    mockApi({
      "GET /api/integrations": () => ({ json: integrations }),
      "GET /api/searches": () => ({ json: [] }),
      "GET /api/prospects/follow-ups": () => ({ json: followUps }),
    });
    render(<App />);
    const toast = await screen.findByRole("status", { name: "Prospectos para seguir" });
    expect(within(toast).getByText("2 prospectos piden seguimiento")).toBeInTheDocument();
    expect(within(toast).getByText("Óptica Centro: volver a contactar hoy")).toBeInTheDocument();
    expect(within(toast).getByText("Bazar Sur: sin novedades hace 4 días")).toBeInTheDocument();
    expect(screen.getByLabelText("2 prospectos piden seguimiento")).toHaveTextContent("2");

    await user.click(within(toast).getByRole("link", { name: "Verlos en Mis prospectos" }));
    expect(window.location.hash).toBe("#/prospectos/seguimiento");
    await waitFor(() => expect(screen.queryByRole("status", { name: "Prospectos para seguir" })).not.toBeInTheDocument());
  });

  it("si cerrás el aviso no vuelve a aparecer en la sesión, salvo que haya otros prospectos para seguir", async () => {
    const user = userEvent.setup();
    const routes = {
      "GET /api/integrations": () => ({ json: integrations }),
      "GET /api/searches": () => ({ json: [] }),
      "GET /api/prospects/follow-ups": () => ({ json: followUps }),
    };
    mockApi(routes);
    const first = render(<App />);
    await user.click(await screen.findByRole("button", { name: "Cerrar aviso de seguimiento" }));
    first.unmount();

    render(<App />);
    await screen.findByLabelText("2 prospectos piden seguimiento");
    expect(screen.queryByRole("status", { name: "Prospectos para seguir" })).not.toBeInTheDocument();
  });
});
