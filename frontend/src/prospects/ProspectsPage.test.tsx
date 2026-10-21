import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { Lead } from "../api";
import { App } from "../App";
import { mockApi } from "../test-utils";

function prospect(id: string, name: string, extra: Partial<Lead> = {}): Lead {
  return {
    id, name, query_category: "veterinarias", detected_category: null, address: "Calle 1", phone: "351 555",
    raw_website: null, website_type: "none", rating: 4.2, reviews_count: 50, latitude: -31.4, longitude: -64.2,
    maps_url: "https://maps.google.com/?cid=9", lead_score: 90, distance_km: null, status: "pendiente", note: null,
    status_updated_at: null, reputation: null, ...extra,
  };
}

const SOL = prospect("a", "Veterinaria Sol", {
  prospect_score: {
    priority: 81, quadrant: "ideal", need: 100, need_confidence: 0.45,
    need_reasons: [{ text: "No tiene web", effect: "+" }, { text: "Quejas sin leer", effect: "?" }],
    propensity: 66, propensity_confidence: 0.6,
    propensity_reasons: [{ text: "Celular / WhatsApp", effect: "+" }, { text: "Sin presencia digital visible en Maps (revisá su Instagram)", effect: "-" }],
  },
});
const daysAgo = (n: number) => new Date(Date.now() - n * 86_400_000).toISOString();
const LUNA = prospect("b", "Clínica Luna", { status: "contactado", note: "Volver a llamar el lunes", note_at: daysAgo(3), notes_count: 2,
  query_category: "peluquerias" });

// arrastrar y soltar con un dataTransfer mínimo (jsdom no lo trae)
function dragTo(card: HTMLElement, column: HTMLElement) {
  const data = new Map<string, string>();
  const dataTransfer = { setData: (k: string, v: string) => data.set(k, v), getData: (k: string) => data.get(k) ?? "", effectAllowed: "" };
  fireEvent.dragStart(card, { dataTransfer });
  fireEvent.dragOver(column, { dataTransfer });
  fireEvent.drop(column, { dataTransfer });
}

beforeEach(() => {
  window.location.hash = "#/prospectos";
});
afterEach(() => vi.unstubAllGlobals());

const base = {
  "GET /api/integrations": () => ({ json: { apify: { configured: true }, groq: { configured: true, model: null } } }),
};

describe("Mis prospectos", () => {
  it("tablero con las seis columnas: arrastrar, abrir la ficha, mover, anotar y quitar", async () => {
    const user = userEvent.setup();
    const calls = mockApi({
      ...base,
      "GET /api/prospects": () => ({ json: [SOL, LUNA] }),
      "PATCH /api/prospects/a": (body) => ({ json: { ...SOL, ...(body as object), status_updated_at: "2026-10-14T10:00:00Z" } }),
      "GET /api/prospects/a/events": () => ({ json: [
        { status: "propuesta", detail: "Antes: contactado", at: "2026-10-14T10:00:00Z" },
        { status: "pendiente", detail: "Guardado desde la búsqueda #12", at: "2026-10-13T21:00:00Z" },
      ] }),
      "POST /api/prospects/remove": () => ({ json: { removed: 1 } }),
      "GET /api/prospects/a/notes": () => ({ json: [
        { id: 1, text: "Atendió la dueña", created_at: "2026-10-10T14:30:00Z", updated_at: null },
      ] }),
      "POST /api/prospects/a/notes": (body) => ({ status: 201, json: { id: 2, text: (body as { text: string }).text.trim(), created_at: new Date().toISOString(), updated_at: null } }),
      "PATCH /api/prospects/a/notes/1": (body) => ({ json: { id: 1, text: (body as { text: string }).text, created_at: "2026-10-10T14:30:00Z", updated_at: new Date().toISOString() } }),
    });
    render(<App />);

    const board = await screen.findByRole("region", { name: "Pendiente" });
    for (const col of ["Pendiente", "Contactado", "Propuesta enviada", "Cerrado", "Rechazado", "Freezado"]) {
      expect(screen.getByRole("region", { name: col })).toBeInTheDocument();
    }
    expect(within(board).getByText("Veterinaria Sol")).toBeInTheDocument();
    const contacted = screen.getByRole("region", { name: "Contactado" });
    expect(within(contacted).getByText("Volver a llamar el lunes")).toBeInTheDocument();
    expect(within(contacted).getByText("Última nota hace 3 días · 2 notas")).toBeInTheDocument();

    // arrastrar a "Contactado": se mueve al instante y se guarda
    dragTo(screen.getByRole("button", { name: "Abrir Veterinaria Sol" }), contacted);
    expect(within(contacted).getByText("Veterinaria Sol")).toBeInTheDocument();
    expect(calls.find((c) => c.method === "PATCH")?.body).toEqual({ status: "contactado" });

    // filtros
    await user.selectOptions(screen.getByLabelText("Rubro"), "peluquerias");
    expect(screen.queryByText("Veterinaria Sol")).not.toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText("Rubro"), "");

    // ficha: mover con el selector, nota e historial
    await user.click(screen.getByRole("button", { name: "Abrir Veterinaria Sol" }));
    const drawer = await screen.findByRole("dialog", { name: "Prospecto: Veterinaria Sol" });
    expect(within(drawer).getByRole("link", { name: "Llamar · 351 555" })).toHaveAttribute("href", "tel:351555");
    await user.selectOptions(within(drawer).getByLabelText("Estado"), "propuesta");
    await waitFor(() => expect(within(screen.getByRole("region", { name: "Propuesta enviada" })).getByText("Veterinaria Sol")).toBeInTheDocument());
    expect(await within(drawer).findByText("Guardado desde la búsqueda #12")).toBeInTheDocument();

    // notas: historial con fecha; la tarjeta muestra la última y cuándo fue
    const notes = () => within(drawer).getAllByRole("listitem").filter((li) => li.classList.contains("note"));
    expect(await within(drawer).findByText("Atendió la dueña")).toBeInTheDocument();
    const add = within(drawer).getByRole("button", { name: "Agregar nota" });
    expect(add).toBeDisabled();
    await user.type(within(drawer).getByLabelText("Nueva nota"), "Le interesa la web");
    await user.click(add);
    expect(calls.find((c) => c.method === "POST" && c.path === "/api/prospects/a/notes")?.body).toEqual({ text: "Le interesa la web" });
    expect(await within(drawer).findByText("Nota agregada.")).toBeInTheDocument();
    expect(notes().map((n) => n.querySelector(".note-text")?.textContent)).toEqual(["Le interesa la web", "Atendió la dueña"]);
    expect(within(drawer).getByLabelText("Nueva nota")).toHaveValue("");
    const card = screen.getByRole("button", { name: "Abrir Veterinaria Sol" });
    expect(within(card).getByText("Le interesa la web")).toBeInTheDocument();
    expect(within(card).getByText("Última nota hoy · 2 notas")).toBeInTheDocument();

    // editar una nota vieja: conserva su fecha y muestra cuándo se corrigió
    const old = notes()[1];
    await user.click(within(old).getByRole("button", { name: "Editar" }));
    const box = within(old).getByLabelText("Editar nota");
    await user.clear(box);
    await user.type(box, "Atendió la dueña, Marta");
    await user.click(within(old).getByRole("button", { name: "Guardar cambios" }));
    expect(calls.find((c) => c.method === "PATCH" && c.path === "/api/prospects/a/notes/1")?.body).toEqual({ text: "Atendió la dueña, Marta" });
    expect(await within(drawer).findByText("Atendió la dueña, Marta")).toBeInTheDocument();
    expect(within(notes()[1]).getByText(/^· editada/)).toBeInTheDocument();

    // quitar
    vi.spyOn(window, "confirm").mockReturnValue(true);
    await user.click(within(drawer).getByRole("button", { name: "Quitar de Mis prospectos" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(screen.queryByText("Veterinaria Sol")).not.toBeInTheDocument();
    expect(calls.find((c) => c.path === "/api/prospects/remove")?.body).toEqual({ ids: ["a"] });
  });

  it("si la API no guarda el cambio, la tarjeta vuelve a su columna y avisa", async () => {
    mockApi({
      ...base,
      "GET /api/prospects": () => ({ json: [SOL] }),
      "PATCH /api/prospects/a": () => ({ status: 500, json: { detail: "Base bloqueada" } }),
    });
    render(<App />);
    const card = await screen.findByRole("button", { name: "Abrir Veterinaria Sol" });
    dragTo(card, screen.getByRole("region", { name: "Cerrado" }));
    expect(await screen.findByText(/No se pudo mover "Veterinaria Sol": Base bloqueada/)).toBeInTheDocument();
    expect(within(screen.getByRole("region", { name: "Pendiente" })).getByText("Veterinaria Sol")).toBeInTheDocument();
  });

  it("la ficha explica la prioridad y la casilla de Instagram la recalcula", async () => {
    const user = userEvent.setup();
    const active = { ...SOL, instagram: "activo" as const, prospect_score: { ...SOL.prospect_score!, priority: 90, propensity: 81 } };
    const calls = mockApi({
      ...base,
      "GET /api/prospects": () => ({ json: [SOL, LUNA] }),
      "GET /api/prospects/a/notes": () => ({ json: [] }),
      "GET /api/prospects/a/events": () => ({ json: [] }),
      "PATCH /api/prospects/a": () => ({ json: active }),
    });
    render(<App />);
    // la tarjeta del tablero muestra la prioridad y el tipo de prospecto; el filtro deja solo los ideales
    const card = await screen.findByRole("button", { name: "Abrir Veterinaria Sol" });
    expect(within(card).getByText("81 · Cliente ideal")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Cliente ideal · 1" }));
    expect(screen.queryByRole("button", { name: "Abrir Clínica Luna" })).not.toBeInTheDocument();

    await user.click(card);
    const why = await screen.findByRole("region", { name: "Por qué este prospecto" });
    expect(within(why).getByText("No tiene web")).toBeInTheDocument();
    expect(within(why).getByText("confianza baja")).toBeInTheDocument();
    expect(within(why).getByText("Quejas sin leer").closest("li")).toHaveClass("unknown");

    await user.selectOptions(within(why).getByLabelText("Su Instagram"), "activo");
    expect(calls.find((c) => c.method === "PATCH")?.body).toEqual({ instagram: "activo" });
    await waitFor(() => expect(within(why).getByText("90")).toBeInTheDocument());
    expect(within(why).getByLabelText("Su Instagram")).toHaveValue("activo");
  });

  it("la cruz de la tarjeta quita el prospecto, avisando que es irreversible y que se pierden sus notas", async () => {
    const user = userEvent.setup();
    const calls = mockApi({
      ...base,
      "GET /api/prospects": () => ({ json: [SOL, LUNA] }),
      "POST /api/prospects/remove": () => ({ json: { removed: 1 } }),
    });
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    render(<App />);
    await screen.findByRole("button", { name: "Abrir Clínica Luna" });

    // si cancela, no se borra nada
    await user.click(screen.getByRole("button", { name: "Quitar Clínica Luna de Mis prospectos" }));
    const warning = confirm.mock.calls[0][0] as string;
    expect(warning).toContain("Clínica Luna");
    expect(warning).toContain("irreversible");
    expect(warning).toContain("sus 2 notas");
    expect(calls.some((c) => c.path === "/api/prospects/remove")).toBe(false);
    expect(screen.getByRole("button", { name: "Abrir Clínica Luna" })).toBeInTheDocument();

    // si confirma, desaparece del tablero y se pide a la API
    confirm.mockReturnValue(true);
    await user.click(screen.getByRole("button", { name: "Quitar Clínica Luna de Mis prospectos" }));
    await waitFor(() => expect(screen.queryByRole("button", { name: "Abrir Clínica Luna" })).not.toBeInTheDocument());
    expect(calls.find((c) => c.path === "/api/prospects/remove")?.body).toEqual({ ids: ["b"] });
    expect(screen.getByRole("button", { name: "Abrir Veterinaria Sol" })).toBeInTheDocument();
  });

  it("agregar prospecto: pega un link de Maps, se valida, se agrega (o avisa si no se pudo) y abre su ficha", async () => {
    const user = userEvent.setup();
    const imported = prospect("import-1", "Estudio Pérez y Asociados", { query_category: "agregado a mano", rating: 4.6, reviews_count: 12 });
    let fail: string | null = null;
    const calls = mockApi({
      ...base,
      "GET /api/prospects": () => ({ json: [SOL] }),
      "GET /api/prospects/import-1": () => ({ json: imported }),
      "GET /api/prospects/import-1/notes": () => ({ json: [] }),
      "GET /api/prospects/import-1/events": () => ({ json: [] }),
      "POST /api/prospects/import": () => fail
        ? { status: fail === "409" ? 409 : 422, json: { detail: fail === "409" ? "Hay una búsqueda o un análisis del sector en curso. Esperá a que termine." : "No se pudo leer esa ficha de Maps." } }
        : { status: 201, json: imported },
    });
    render(<App />);
    await screen.findByRole("button", { name: "Abrir Veterinaria Sol" });

    await user.click(screen.getByRole("button", { name: "Agregar prospecto" }));
    const dialog = screen.getByRole("dialog", { name: "Agregar prospecto" });
    const input = within(dialog).getByLabelText("Link de Maps");
    expect(within(dialog).getByRole("button", { name: "Agregar" })).toBeDisabled(); // vacío, no deja mandar

    // si falla (ficha no leída), el diálogo sigue abierto con el motivo
    fail = "422";
    await user.type(input, "https://maps.app.goo.gl/roto");
    await user.click(within(dialog).getByRole("button", { name: "Agregar" }));
    expect(await within(dialog).findByText("No se pudo leer esa ficha de Maps.")).toBeInTheDocument();
    expect(screen.getByRole("dialog", { name: "Agregar prospecto" })).toBeInTheDocument();

    // si hay una búsqueda en curso, el mismo mecanismo muestra ese motivo
    fail = "409";
    await user.click(within(dialog).getByRole("button", { name: "Agregar" }));
    expect(await within(dialog).findByText(/Esperá a que termine/)).toBeInTheDocument();

    // con éxito, se cierra, aparece en el tablero y se abre su ficha para revisarlo
    fail = null;
    await user.click(within(dialog).getByRole("button", { name: "Agregar" }));
    expect(calls.filter((c) => c.method === "POST" && c.path === "/api/prospects/import").at(-1)?.body)
      .toEqual({ url: "https://maps.app.goo.gl/roto", list_id: null, move_existing: false });
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Agregar prospecto" })).not.toBeInTheDocument());
    expect(screen.getByRole("button", { name: "Abrir Estudio Pérez y Asociados" })).toBeInTheDocument();
    expect(await screen.findByRole("dialog", { name: "Prospecto: Estudio Pérez y Asociados" })).toBeInTheDocument();
  });

  it("seguimiento: prioridad, tags y fecha de volver a contactar; aviso y filtro de los que piden seguimiento", async () => {
    const user = userEvent.setup();
    const due = prospect("c", "Óptica Centro", { follow_up: { kind: "due", date: "2026-10-19", days_late: 0 }, tags: [] });
    const high = prospect("d", "Kiosco Norte", { priority: "alta", tags: ["web", "turnos"], prospect_score: null });
    const plain = prospect("e", "Bazar Sur", { tags: [] });
    const calls = mockApi({
      ...base,
      "GET /api/prospects": () => ({ json: [plain, due, high] }),
      "GET /api/prospects/follow-ups": () => ({ json: { count: 1, due: 1, stale: 0, items: [
        { id: "c", name: "Óptica Centro", status: "pendiente", priority: null, follow_up: due.follow_up } ] } }),
      "GET /api/prospects/c/notes": () => ({ json: [] }),
      "GET /api/prospects/c/events": () => ({ json: [] }),
      "PATCH /api/prospects/c": (body) => ({ json: { ...due, ...(body as object) } }),
      "POST /api/prospects/c/notes": (body) => ({ status: 201, json: { id: 9, text: (body as { text: string }).text, created_at: new Date().toISOString(), updated_at: null } }),
      "GET /api/prospects/c": () => ({ json: { ...due, follow_up: null, note: "Le mandé el mensaje de presentación.", notes_count: 1 } }),
    });
    render(<App />);

    // la tarjeta muestra prioridad, tags y el aviso; dentro de la columna, primero la prioridad alta y después el aviso
    const column = await screen.findByRole("region", { name: "Pendiente" });
    const names = () => within(column).getAllByRole("button", { name: /^Abrir / }).map((b) => b.getAttribute("aria-label"));
    expect(names()).toEqual(["Abrir Kiosco Norte", "Abrir Óptica Centro", "Abrir Bazar Sur"]);
    const kiosco = within(column).getByRole("button", { name: "Abrir Kiosco Norte" });
    expect(within(kiosco).getByText("▲ Alta")).toBeInTheDocument();
    expect(within(kiosco).getByText("turnos")).toBeInTheDocument();
    expect(within(within(column).getByRole("button", { name: "Abrir Óptica Centro" })).getByText("Volver a contactar hoy")).toBeInTheDocument();

    // el menú cuenta los que piden seguimiento
    expect(await screen.findByLabelText("1 prospecto pide seguimiento")).toBeInTheDocument();

    // aviso arriba del tablero, con atajo para ver solo esos
    expect(screen.getByText(/1 prospecto pide seguimiento/, { selector: "strong" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Ver solo esos" }));
    expect(names()).toEqual(["Abrir Óptica Centro"]);
    await user.click(screen.getByRole("button", { name: "Ver todos" }));

    // filtros por prioridad y por tag
    await user.selectOptions(screen.getByLabelText("Prioridad"), "alta");
    expect(names()).toEqual(["Abrir Kiosco Norte"]);
    await user.selectOptions(screen.getByLabelText("Prioridad"), "");
    await user.selectOptions(screen.getByLabelText("Tag"), "web");
    expect(names()).toEqual(["Abrir Kiosco Norte"]);
    await user.selectOptions(screen.getByLabelText("Tag"), "");

    // en la ficha: prioridad, fecha y tags (con sugerencias de los ya usados)
    await user.click(within(column).getByRole("button", { name: "Abrir Óptica Centro" }));
    const drawer = await screen.findByRole("dialog", { name: "Prospecto: Óptica Centro" });
    const followUp = within(drawer).getByRole("region", { name: "Seguimiento" });
    await user.click(within(followUp).getByRole("button", { name: /Media/ }));
    expect(calls.filter((c) => c.method === "PATCH").at(-1)?.body).toEqual({ priority: "media" });
    await waitFor(() => expect(within(followUp).getByRole("button", { name: /Media/ })).toHaveAttribute("aria-pressed", "true"));

    await user.click(within(followUp).getByRole("button", { name: "En una semana" }));
    const week = new Date(); week.setDate(week.getDate() + 7);
    const iso = `${week.getFullYear()}-${String(week.getMonth() + 1).padStart(2, "0")}-${String(week.getDate()).padStart(2, "0")}`;
    expect(calls.filter((c) => c.method === "PATCH").at(-1)?.body).toEqual({ next_contact: iso });

    await user.click(within(followUp).getByRole("button", { name: "+ turnos" }));
    expect(calls.filter((c) => c.method === "PATCH").at(-1)?.body).toEqual({ tags: ["turnos"] });
    await user.type(within(followUp).getByLabelText("Agregar tag"), "Volver en marzo{Enter}");
    expect(calls.filter((c) => c.method === "PATCH").at(-1)?.body).toEqual({ tags: ["turnos", "Volver en marzo"] });

    // mensaje sugerido desde la ficha: anotarlo en el historial refresca el aviso (ya no pide seguimiento)
    await user.click(within(drawer).getByRole("button", { name: "Mensaje sugerido" }));
    const message = screen.getByRole("dialog", { name: "Mensaje sugerido para Óptica Centro" });
    await user.click(within(message).getByRole("button", { name: "Anotar que se lo mandé" }));
    expect(calls.find((c) => c.method === "POST" && c.path === "/api/prospects/c/notes")?.body).toEqual({ text: "Le mandé el mensaje de presentación." });
    expect(await within(message).findByText("Quedó anotado en el historial del prospecto.")).toBeInTheDocument();
    await waitFor(() => expect(calls.some((c) => c.method === "GET" && c.path === "/api/prospects/c")).toBe(true));
    await waitFor(() => expect(within(followUp).queryByText("Volver a contactar hoy")).not.toBeInTheDocument());

    // Escape cierra solo el mensaje; la ficha sigue abierta
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog", { name: /Mensaje sugerido/ })).not.toBeInTheDocument();
    expect(screen.getByRole("dialog", { name: "Prospecto: Óptica Centro" })).toBeInTheDocument();
  });

  it("sin prospectos, explica cómo conseguirlos", async () => {
    mockApi({ ...base, "GET /api/prospects": () => ({ json: [] }) });
    render(<App />);
    expect(await screen.findByText(/Todavía no guardaste prospectos/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Ver búsquedas" })).toBeInTheDocument();
  });
});
