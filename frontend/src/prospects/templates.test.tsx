import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { Contact, Lead, ListTemplate, ProspectList } from "../api";
import { App } from "../App";
import { mockApi } from "../test-utils";
import { DEFAULT_SENDER } from "./message";
import { fillTemplate } from "./templates";

function prospect(id: string, name: string, extra: Partial<Lead> = {}): Lead {
  return {
    id, name, query_category: "ferreterias", detected_category: "Ferretería", address: "Av. Colón 1678", phone: "0351 421-0000",
    raw_website: null, website_type: "none", rating: 4.6, reviews_count: 120, latitude: -31.4, longitude: -64.2,
    maps_url: "https://maps.google.com/?cid=9", lead_score: 80, distance_km: null, status: "pendiente", note: null,
    status_updated_at: null, reputation: null, list_id: 1, contacts: [], ...extra,
  };
}

function template(id: number, name: string, body: string, extra: Partial<ListTemplate> = {}): ListTemplate {
  return { id, list_id: 1, name, channel: "whatsapp", subject: null, body, position: id, created_at: "2026-10-27T10:00:00Z", updated_at: null, ...extra };
}

function list(id: number, name: string, templates: ListTemplate[] = []): ProspectList {
  return { id, name, description: null, position: id, created_at: "2026-10-21T10:00:00Z", count: 1, templates };
}

const contact = (id: number, kind: Contact["kind"], value: string): Contact =>
  ({ id, kind, value, label: null, source: "manual", created_at: "2026-10-26T10:00:00Z" });

describe("mensajes guardados: completar los datos", () => {
  it("pone los datos del prospecto y avisa lo que falta o no existe", () => {
    const lead = prospect("a", "FERRETERIA SAN LORENZO S.R.L.");
    const r = fillTemplate("Hola {nombre}! Tu {rubro} tiene {rating} ★ en {Reseñas} reseñas. Soy {mi_nombre} ({mi_empresa}): {propuesta}", lead, DEFAULT_SENDER);
    expect(r.text).toBe("Hola Ferreteria San Lorenzo! Tu ferretería tiene 4,6 ★ en 120 reseñas. Soy Sebastián (Driven By People): https://dbp-fierro.vercel.app/");
    expect(r.missing).toEqual([]);
    expect(fillTemplate("{resenas} {dirección}", lead, DEFAULT_SENDER).text).toBe("120 Av. Colón 1678");

    const sinDatos = fillTemplate("Hola {nombre}, {rating} ★, {cargo}", prospect("b", "Ferretería Sur", { rating: null }), DEFAULT_SENDER);
    expect(sinDatos.text).toBe("Hola Ferretería Sur, {rating} ★, {cargo}"); // quedan a la vista
    expect(sinDatos.missing).toEqual(["rating"]);
    expect(sinDatos.unknown).toEqual(["cargo"]);
  });
});

describe("mensajes guardados de una lista", () => {
  beforeEach(() => { window.location.hash = "#/prospectos/1"; localStorage.clear(); });
  afterEach(() => vi.unstubAllGlobals());

  it("crear (insertando datos), editar, ordenar, borrar y copiar de otra lista", async () => {
    const user = userEvent.setup();
    vi.spyOn(window, "confirm").mockReturnValue(true);
    let general = list(1, "General");
    const norte = list(2, "Norte", [template(20, "Cierre", "Último mensaje, prometo no insistir 😄", { list_id: 2, channel: "both", subject: "Gracias" }),
      template(21, "Recordatorio", "¿Pudiste ver?", { list_id: 2 })]);
    let nextId = 1;
    const calls = mockApi({
      "GET /api/integrations": () => ({ json: { apify: { configured: true }, groq: { configured: true, model: null } } }),
      "GET /api/prospect-lists": () => ({ json: [general, norte] }),
      "GET /api/prospects": () => ({ json: [prospect("a", "Ferretería Sur")] }),
      "POST /api/prospect-lists/1/templates": (body) => {
        const b = body as ListTemplate;
        general = { ...general, templates: [...(general.templates ?? []), template(nextId++, b.name, b.body, { channel: b.channel, subject: b.subject || null })] };
        return { status: 201, json: general };
      },
      "PATCH /api/prospect-lists/1/templates/1": (body) => {
        general = { ...general, templates: general.templates!.map((t) => (t.id === 1 ? { ...t, ...(body as object) } : t)) };
        return { json: general };
      },
      "PUT /api/prospect-lists/1/templates/order": (body) => {
        const ids = (body as { ids: number[] }).ids;
        general = { ...general, templates: ids.map((id) => general.templates!.find((t) => t.id === id)!) };
        return { json: general };
      },
      "DELETE /api/prospect-lists/1/templates/1": () => {
        general = { ...general, templates: general.templates!.filter((t) => t.id !== 1) };
        return { json: general };
      },
      "POST /api/prospect-lists/1/templates/copy": (body) => {
        const ids = (body as { ids: number[] }).ids;
        general = { ...general, templates: [...general.templates!, ...norte.templates!.filter((t) => ids.includes(t.id)).map((t) => ({ ...t, id: nextId++, list_id: 1 }))] };
        return { json: { copied: ids.length, skipped: 0, list: general } };
      },
    });
    render(<App />);
    await user.click(await screen.findByRole("button", { name: "Mensajes" }));
    const dialog = screen.getByRole("dialog", { name: "Mensajes de General" });
    expect(within(dialog).getByText("Todavía no hay mensajes guardados en esta lista.")).toBeInTheDocument();

    await user.click(within(dialog).getByRole("button", { name: "＋ Nuevo mensaje" }));
    await user.type(within(dialog).getByLabelText("Nombre"), "Primer contacto");
    await user.type(within(dialog).getByLabelText("Mensaje"), "Hola ");
    await user.click(within(dialog).getByRole("button", { name: "{nombre}" }));
    await user.type(within(dialog).getByLabelText("Mensaje"), "!");
    await user.click(within(dialog).getByRole("button", { name: "Guardar mensaje" }));
    expect(calls.find((c) => c.method === "POST" && c.path === "/api/prospect-lists/1/templates")?.body)
      .toEqual({ name: "Primer contacto", channel: "whatsapp", subject: "", body: "Hola {nombre}!" });
    expect(await within(dialog).findByRole("listitem", { name: "Mensaje Primer contacto" })).toBeInTheDocument();

    // por mail: aparece el asunto
    await user.click(within(dialog).getByRole("button", { name: "＋ Nuevo mensaje" }));
    await user.type(within(dialog).getByLabelText("Nombre"), "Propuesta");
    await user.selectOptions(within(dialog).getByLabelText("Para"), "email");
    await user.type(within(dialog).getByLabelText("Asunto del mail"), "Una idea");
    await user.type(within(dialog).getByLabelText("Mensaje"), "Te paso la propuesta");
    await user.click(within(dialog).getByRole("button", { name: "Guardar mensaje" }));
    await within(dialog).findByRole("listitem", { name: "Mensaje Propuesta" });

    await user.click(within(dialog).getByRole("button", { name: "Subir Propuesta" }));
    await waitFor(() => expect(calls.find((c) => c.method === "PUT")?.body).toEqual({ ids: [2, 1] }));

    await user.click(within(dialog).getByRole("button", { name: "Editar Primer contacto" }));
    const name = within(dialog).getByLabelText("Nombre");
    await user.clear(name);
    await user.type(name, "Presentación");
    await user.click(within(dialog).getByRole("button", { name: "Guardar mensaje" }));
    await within(dialog).findByRole("listitem", { name: "Mensaje Presentación" });

    await user.click(within(dialog).getByRole("button", { name: "Editar Presentación" }));
    await user.click(within(dialog).getByRole("button", { name: "Borrar mensaje" }));
    await waitFor(() => expect(within(dialog).queryByRole("listitem", { name: "Mensaje Presentación" })).not.toBeInTheDocument());

    await user.click(within(dialog).getByRole("button", { name: "Copiar de otra lista" }));
    const copy = within(dialog).getByRole("group", { name: "Copiar de otra lista" });
    const boxes = within(copy).getAllByRole("checkbox");
    expect(boxes.map((b) => (b as HTMLInputElement).checked)).toEqual([true, true]);
    await user.click(boxes[1]);
    await user.click(within(copy).getByRole("button", { name: "Copiar 1" }));
    expect(await within(dialog).findByText("Se copió 1 mensaje.")).toBeInTheDocument();
    expect(calls.find((c) => c.path === "/api/prospect-lists/1/templates/copy")?.body).toEqual({ from_list_id: 2, ids: [20] });
    expect(within(dialog).getByRole("listitem", { name: "Mensaje Cierre" })).toBeInTheDocument();
  });

  it("desde la ficha: elige un mensaje de su lista, con sus datos puestos, y lo manda por WhatsApp o mail", async () => {
    const user = userEvent.setup();
    const lead = prospect("a", "Ferretería Sur", { rating: null,
      contacts: [contact(1, "whatsapp", "+54 9 351 555-0000"), contact(2, "email", "ventas@ferresur.com.ar")] });
    const calls = mockApi({
      "GET /api/integrations": () => ({ json: { apify: { configured: true }, groq: { configured: true, model: null } } }),
      "GET /api/prospect-lists": () => ({ json: [list(1, "General", [
        template(1, "Primer contacto", "Hola {nombre}! Vi tu {rubro} con {rating} ★"),
        template(2, "Propuesta", "Te paso la propuesta: {propuesta}", { channel: "email", subject: "Una idea para {nombre}" }),
      ])] }),
      "GET /api/prospects": () => ({ json: [lead] }),
      "GET /api/prospects/a": () => ({ json: lead }),
      "GET /api/prospects/a/notes": () => ({ json: [] }),
      "GET /api/prospects/a/events": () => ({ json: [] }),
      "POST /api/prospects/a/notes": (body) => ({ status: 201, json: { id: 9, text: (body as { text: string }).text, created_at: new Date().toISOString(), updated_at: null } }),
    });
    render(<App />);
    await user.click(await screen.findByRole("button", { name: "Abrir Ferretería Sur" }));
    await user.click(await screen.findByRole("button", { name: "Mensaje sugerido" }));
    const dialog = screen.getByRole("dialog", { name: "Mensaje sugerido para Ferretería Sur" });
    expect(within(dialog).getByRole("tab", { name: "De la lista · 2" })).toHaveAttribute("aria-selected", "true");
    expect(within(dialog).getByLabelText("Mensaje")).toHaveValue("Hola Ferretería Sur! Vi tu ferretería con {rating} ★");
    expect(within(dialog).getByText(/Falta un dato de este prospecto: \{rating\}/)).toBeInTheDocument();
    expect(within(dialog).getByRole("link", { name: "Abrir WhatsApp" }).getAttribute("href"))
      .toBe(`https://wa.me/5493515550000?text=${encodeURIComponent("Hola Ferretería Sur! Vi tu ferretería con {rating} ★")}`);
    expect(within(dialog).queryByRole("link", { name: "Abrir mail" })).not.toBeInTheDocument();

    await user.selectOptions(within(dialog).getByLabelText("Mensaje guardado"), "2");
    expect(within(dialog).getByText("Una idea para Ferretería Sur")).toBeInTheDocument();
    const mail = within(dialog).getByRole("link", { name: "Abrir mail" }).getAttribute("href")!;
    expect(mail.startsWith("mailto:ventas@ferresur.com.ar?")).toBe(true);
    expect(decodeURIComponent(mail)).toContain("subject=Una idea para Ferretería Sur");
    expect(decodeURIComponent(mail)).toContain("body=Te paso la propuesta: https://dbp-fierro.vercel.app/");
    expect(within(dialog).queryByRole("link", { name: "Abrir WhatsApp" })).not.toBeInTheDocument();

    await user.click(within(dialog).getByRole("button", { name: "Anotar que se lo mandé" }));
    await waitFor(() => expect(calls.find((c) => c.method === "POST" && c.path === "/api/prospects/a/notes")?.body)
      .toEqual({ text: "Le mandé el mensaje «Propuesta»." }));

    // el sugerido sigue estando
    await user.click(within(dialog).getByRole("tab", { name: "Sugerido" }));
    expect(within(dialog).getByRole("tab", { name: "1 · Primer mensaje" })).toBeInTheDocument();
  });
});
