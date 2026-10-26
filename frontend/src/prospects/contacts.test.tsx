import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { Contact, Lead } from "../api";
import { App } from "../App";
import { mockApi } from "../test-utils";
import { contactActions, siteOf, whatsappDigits } from "./contacts";
import { matchesQuery } from "./search";

function prospect(id: string, name: string, extra: Partial<Lead> = {}): Lead {
  return {
    id, name, query_category: "odontologos", detected_category: "Clínica dental", address: "Blvd. Mitre 517", phone: "0351 202-8082",
    raw_website: "https://www.facebook.com/dorrego", website_type: "social_media", rating: 4.8, reviews_count: 40, latitude: -31.4,
    longitude: -64.2, maps_url: "https://maps.google.com/?cid=9", lead_score: 80, distance_km: null, status: "pendiente", note: null,
    status_updated_at: null, reputation: null, list_id: 1, contacts: [], ...extra,
  };
}

function contact(id: number, kind: Contact["kind"], value: string, label: string | null = null): Contact {
  return { id, kind, value, label, source: "manual", created_at: "2026-10-26T10:00:00Z" };
}

describe("contactos: lógica", () => {
  it("arma el número de WhatsApp desde cualquier forma de escribirlo", () => {
    expect(whatsappDigits("+54 9 351 202-8082")).toBe("5493512028082");
    expect(whatsappDigits("0351 202-8082")).toBe("5493512028082");
    expect(whatsappDigits("351 2028082")).toBe("5493512028082");
    expect(whatsappDigits("0351 15-202-8082")).toBe("5493512028082");
    expect(whatsappDigits("+54 351 202-8082")).toBe("5493512028082");
    expect(whatsappDigits("4202-8082")).toBeNull();
  });

  it("cada tipo tiene sus botones", () => {
    expect(contactActions(contact(1, "email", "a@b.com"))).toEqual([{ label: "Escribir", href: "mailto:a@b.com" }]);
    expect(contactActions(contact(1, "whatsapp", "+54 9 351 202-8082")).map((a) => a.href))
      .toEqual(["tel:+5493512028082", "https://wa.me/5493512028082"]);
    expect(contactActions(contact(1, "phone", "0351 202-8082"))).toEqual([{ label: "Llamar", href: "tel:03512028082" }]);
    expect(contactActions(contact(1, "instagram", "@endo.dorrego"))[0].href).toBe("https://instagram.com/endo.dorrego");
    expect(contactActions(contact(1, "web", "ferre.com.ar"))[0].href).toBe("https://ferre.com.ar");
    expect(contactActions(contact(1, "other", "algo"))).toEqual([]);
  });

  it("su sitio propio: la web de Maps si no es una red social, o la que se cargó a mano", () => {
    expect(siteOf(prospect("a", "X", { raw_website: "https://ferresur.com.ar", website_type: "custom_domain" }))).toBe("https://ferresur.com.ar");
    expect(siteOf(prospect("a", "X", { raw_website: "https://ferresur.mitiendanube.com", website_type: "aggregator" }))).toBe("https://ferresur.mitiendanube.com");
    expect(siteOf(prospect("a", "X"))).toBeNull(); // Facebook no es su sitio
    expect(siteOf(prospect("a", "X", { contacts: [contact(1, "web", "ferresur.com.ar")] }))).toBe("ferresur.com.ar");
    expect(siteOf(prospect("a", "X", { raw_website: null, website_type: "none" }))).toBeNull();
  });

  it("el buscador encuentra por mail, por usuario y por los dígitos de otro teléfono", () => {
    const p = prospect("a", "Odontología Dorrego", { phone: "0351 111-0000",
      contacts: [contact(1, "email", "ecoralinfo@gmail.com", "recepción"), contact(2, "whatsapp", "+54 9 351 202-8082")] });
    expect(matchesQuery(p, "ecoral")).toBe(true);
    expect(matchesQuery(p, "recepcion")).toBe(true);
    expect(matchesQuery(p, "8082")).toBe(true);
    expect(matchesQuery(p, "9999")).toBe(false);
  });
});

describe("contactos en la ficha", () => {
  beforeEach(() => { window.location.hash = "#/prospectos"; localStorage.clear(); });
  afterEach(() => vi.unstubAllGlobals());

  function setup() {
    let current = prospect("a", "Odontología Dorrego");
    const calls = mockApi({
      "GET /api/integrations": () => ({ json: { apify: { configured: true }, groq: { configured: true, model: null } } }),
      "GET /api/prospect-lists": () => ({ json: [{ id: 1, name: "General", description: null, position: 0, created_at: "2026-10-21T10:00:00Z", count: 1 }] }),
      "GET /api/prospects": () => ({ json: [current] }),
      "GET /api/prospects/a": () => ({ json: current }),
      "GET /api/prospects/a/notes": () => ({ json: [] }),
      "GET /api/prospects/a/events": () => ({ json: [] }),
      "POST /api/prospects/a/contacts/parse": () => ({ json: [
        { kind: "email", value: "ecoralinfo@gmail.com", label: null, exists: false },
        { kind: "whatsapp", value: "+54 9 351 202-8082", label: null, exists: false },
        { kind: "instagram", value: "@endo.dorrego", label: null, exists: true },
      ] }),
      "POST /api/prospects/a/contacts/import": (body) => {
        const items = (body as { items: { kind: Contact["kind"]; value: string }[] }).items;
        current = { ...current, contacts: items.map((c, i) => contact(i + 1, c.kind, c.value)) };
        return { json: { added: items.length, skipped: 0, contacts: current.contacts } };
      },
      "POST /api/prospects/a/contacts": (body) => {
        const b = body as { kind: Contact["kind"]; value: string; label: string | null };
        if (b.value === "repetido@x.com") return { status: 422, json: { detail: "Ese contacto ya está cargado" } };
        current = { ...current, contacts: [...(current.contacts ?? []), contact(9, b.kind, b.value, b.label)] };
        return { status: 201, json: current.contacts!.at(-1) };
      },
      "DELETE /api/prospects/a/contacts/9": () => {
        current = { ...current, contacts: current.contacts!.filter((c) => c.id !== 9) };
        return { json: { removed: 1 } };
      },
    });
    return calls;
  }

  it("pegar el texto de su página: lee, deja elegir (lo que ya estaba no) y suma los elegidos", async () => {
    const user = userEvent.setup();
    const calls = setup();
    render(<App />);
    await user.click(await screen.findByRole("button", { name: "Abrir Odontología Dorrego" }));
    expect(await screen.findByText("Solo el teléfono de Maps. Sumá mails, WhatsApp o redes.")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Pegar datos de su página" }));
    const panel = screen.getByRole("group", { name: "Pegar datos de su página" });
    await user.type(within(panel).getByRole("textbox", { name: "Texto pegado" }), "0351 202-8082 ecoralinfo@gmail.com");
    await user.click(within(panel).getByRole("button", { name: "Leer datos" }));
    expect(await within(panel).findByText("Encontré 3 datos. Elegí cuáles sumar:")).toBeInTheDocument();
    const boxes = within(panel).getAllByRole("checkbox");
    expect(boxes.map((b) => (b as HTMLInputElement).checked)).toEqual([true, true, false]);
    expect(boxes[2]).toBeDisabled(); // Instagram ya estaba
    await user.click(boxes[1]); // no quiero el WhatsApp
    await user.click(within(panel).getByRole("button", { name: "Sumar 1" }));

    expect(await screen.findByText("Se sumó 1 contacto.")).toBeInTheDocument();
    expect(calls.find((c) => c.path === "/api/prospects/a/contacts/import")?.body)
      .toEqual({ items: [{ kind: "email", value: "ecoralinfo@gmail.com", label: null }], source: "pegado" });
    const item = screen.getByRole("listitem", { name: "Mail ecoralinfo@gmail.com" });
    expect(within(item).getByRole("link", { name: "Escribir" })).toHaveAttribute("href", "mailto:ecoralinfo@gmail.com");
    // la tarjeta avisa que ya tiene mail
    await waitFor(() => expect(within(screen.getByRole("button", { name: "Abrir Odontología Dorrego" })).getByText("✉ mail")).toBeInTheDocument());
  });

  it("buscar mail en su web: muestra lo que encontró en el sitio y suma lo elegido como de la web", async () => {
    const user = userEvent.setup();
    let current = prospect("w", "Ferretería Sur", { raw_website: "https://ferresur.com.ar", website_type: "custom_domain" });
    const calls = mockApi({
      "GET /api/integrations": () => ({ json: { apify: { configured: true }, groq: { configured: true, model: null } } }),
      "GET /api/prospect-lists": () => ({ json: [] }),
      "GET /api/prospects": () => ({ json: [current, prospect("s", "Solo Facebook")] }),
      "GET /api/prospects/w": () => ({ json: current }),
      "GET /api/prospects/w/notes": () => ({ json: [] }),
      "GET /api/prospects/w/events": () => ({ json: [] }),
      "GET /api/prospects/s/notes": () => ({ json: [] }),
      "GET /api/prospects/s/events": () => ({ json: [] }),
      "POST /api/prospects/w/contacts/from-web": () => ({ json: { url: "https://ferresur.com.ar/", pages: 3, contacts: [
        { kind: "email", value: "info@ferresur.com.ar", label: null, exists: false },
        { kind: "instagram", value: "@ferresur", label: null, exists: false },
      ] } }),
      "POST /api/prospects/w/contacts/import": (body) => {
        const items = (body as { items: { kind: Contact["kind"]; value: string }[] }).items;
        current = { ...current, contacts: items.map((c, i) => ({ ...contact(i + 1, c.kind, c.value), source: "web" })) };
        return { json: { added: items.length, skipped: 0, contacts: current.contacts } };
      },
    });
    render(<App />);
    // sin sitio propio el botón se ve, deshabilitado, y dice por qué y qué hacer
    await user.click(await screen.findByRole("button", { name: "Abrir Solo Facebook" }));
    expect(await screen.findByRole("button", { name: "Buscar mail en su web" })).toBeDisabled();
    expect(screen.getByText(/No tiene sitio web propio \(solo redes\)/)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Abrir Ferretería Sur" }));
    await user.click(await screen.findByRole("button", { name: "Buscar mail en su web" }));
    const panel = screen.getByRole("group", { name: "Buscar en su web" });
    expect(await within(panel).findByText("Leí 3 páginas de ferresur.com.ar.")).toBeInTheDocument();
    await user.click(within(panel).getByRole("button", { name: "Sumar 2" }));
    expect(await screen.findByText("Se sumaron 2 contactos de su web.")).toBeInTheDocument();
    expect(calls.find((c) => c.path === "/api/prospects/w/contacts/import")?.body).toEqual({
      items: [{ kind: "email", value: "info@ferresur.com.ar", label: null }, { kind: "instagram", value: "@ferresur", label: null }],
      source: "web" });
  });

  it("si su web no se puede leer, lo dice", async () => {
    const user = userEvent.setup();
    const current = prospect("w", "Ferretería Sur", { raw_website: "https://ferresur.com.ar", website_type: "custom_domain" });
    mockApi({
      "GET /api/integrations": () => ({ json: { apify: { configured: true }, groq: { configured: true, model: null } } }),
      "GET /api/prospect-lists": () => ({ json: [] }),
      "GET /api/prospects": () => ({ json: [current] }),
      "GET /api/prospects/w/notes": () => ({ json: [] }),
      "GET /api/prospects/w/events": () => ({ json: [] }),
      "POST /api/prospects/w/contacts/from-web": () => ({ status: 422, json: { detail: "No pude abrir el sitio (no responde o tardó demasiado)" } }),
    });
    render(<App />);
    await user.click(await screen.findByRole("button", { name: "Abrir Ferretería Sur" }));
    await user.click(await screen.findByRole("button", { name: "Buscar mail en su web" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("No pude abrir el sitio");
  });

  it("agregar a mano (con de quién es), ver el error si está repetido y quitarlo", async () => {
    const user = userEvent.setup();
    setup();
    vi.spyOn(window, "confirm").mockReturnValue(true);
    render(<App />);
    await user.click(await screen.findByRole("button", { name: "Abrir Odontología Dorrego" }));
    await user.click(await screen.findByRole("button", { name: "＋ Agregar a mano" }));
    const form = screen.getByRole("group", { name: "Agregar contacto" });
    await user.selectOptions(within(form).getByRole("combobox", { name: "Tipo de contacto" }), "whatsapp");
    await user.type(within(form).getByRole("textbox", { name: "Dato" }), "+54 9 351 202-8082");
    await user.type(within(form).getByRole("textbox", { name: "De quién es" }), "el dueño");
    await user.click(within(form).getByRole("button", { name: "Agregar" }));
    const item = await screen.findByRole("listitem", { name: "WhatsApp +54 9 351 202-8082" });
    expect(within(item).getByText("· el dueño")).toBeInTheDocument();
    expect(within(item).getByRole("link", { name: "WhatsApp" })).toHaveAttribute("href", "https://wa.me/5493512028082");

    await user.click(screen.getByRole("button", { name: "＋ Agregar a mano" }));
    const again = screen.getByRole("group", { name: "Agregar contacto" });
    await user.type(within(again).getByRole("textbox", { name: "Dato" }), "repetido@x.com");
    await user.click(within(again).getByRole("button", { name: "Agregar" }));
    expect(await within(again).findByRole("alert")).toHaveTextContent("Ese contacto ya está cargado");
    await user.click(within(again).getByRole("button", { name: "Cancelar" }));

    await user.click(within(item).getByRole("button", { name: "Quitar +54 9 351 202-8082" }));
    await waitFor(() => expect(screen.queryByRole("listitem", { name: "WhatsApp +54 9 351 202-8082" })).not.toBeInTheDocument());
    expect(window.confirm).toHaveBeenCalledWith("¿Quitar +54 9 351 202-8082?");
  });
});
