import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { Lead } from "../api";
import { ResultsTable } from "./ResultsTable";

function lead(id: string, name: string, extra: Partial<Lead> = {}): Lead {
  return {
    id, name, query_category: "veterinarias", detected_category: "Veterinario", address: "Calle 1", phone: "0351 15-555-1234",
    raw_website: null, website_type: "none", rating: 4.6, reviews_count: 233, latitude: null, longitude: null,
    maps_url: "https://maps.google.com/?cid=1", lead_score: 90, distance_km: 0.4, saved: false, ...extra,
  };
}

const PULGAS = lead("a", "Veterinaria Pulgas");
const LUNA = lead("b", "CLINICA LUNA", { phone: "0351 422-1234", rating: 3.9, reviews_count: 41, website_type: "custom_domain", raw_website: "https://luna.com.ar" });

beforeEach(() => localStorage.clear());

describe("mensaje sugerido desde los resultados", () => {
  it("arma el texto con los datos reales de cada negocio, se corrige y se abre en WhatsApp", async () => {
    const user = userEvent.setup();
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    render(<ResultsTable runId={1} leads={[PULGAS, LUNA]} live={false} selectedId={null} onSelect={() => undefined} onSaved={() => undefined} />);

    await user.click(screen.getByRole("button", { name: "Mensaje sugerido para Veterinaria Pulgas" }));
    const dialog = screen.getByRole("dialog", { name: "Mensaje sugerido para Veterinaria Pulgas" });
    expect(within(dialog).getByText("Armado con: Veterinaria Pulgas · Veterinario · ★ 4,6 con 233 reseñas · Sin web")).toBeInTheDocument();
    const box = within(dialog).getByLabelText("Mensaje") as HTMLTextAreaElement;
    expect(box.value).toContain("Estuve viendo la ficha de Veterinaria Pulgas en Google Maps (Veterinario, ★ 4,6 con 233 reseñas).");
    expect(box.value).toContain("Soy Sebastián, de Driven By People.");

    // la firma se cambia y se recuerda; el texto se regenera mientras no lo hayas corregido a mano
    await user.clear(within(dialog).getByLabelText("Tu nombre"));
    await user.type(within(dialog).getByLabelText("Tu nombre"), "Seba");
    expect(box.value).toContain("Soy Seba, de Driven By People.");
    expect(JSON.parse(localStorage.getItem("lpr.sender")!)).toEqual({ name: "Seba", company: "Driven By People" });

    await user.type(box, " Saludos.");
    expect(within(dialog).getByRole("link", { name: "Abrir WhatsApp" }).getAttribute("href"))
      .toMatch(/^https:\/\/wa\.me\/5493515551234\?text=.*Saludos\.$/);
    await user.click(within(dialog).getByRole("button", { name: "Copiar" }));
    expect(writeText).toHaveBeenCalledWith(box.value);
    await user.click(within(dialog).getByRole("button", { name: "Volver al texto sugerido" }));
    expect(box.value).not.toContain("Saludos.");

    await user.click(within(dialog).getByRole("button", { name: "Cerrar mensaje" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("con teléfono fijo no ofrece WhatsApp y los nombres en mayúsculas se leen normales", async () => {
    const user = userEvent.setup();
    render(<ResultsTable runId={1} leads={[PULGAS, LUNA]} live={false} selectedId={null} onSelect={() => undefined} onSaved={() => undefined} />);
    await user.click(screen.getByRole("button", { name: "Mensaje sugerido para CLINICA LUNA" }));
    const dialog = screen.getByRole("dialog", { name: "Mensaje sugerido para CLINICA LUNA" });
    expect((within(dialog).getByLabelText("Mensaje") as HTMLTextAreaElement).value)
      .toContain("Estuve viendo la ficha de Clinica Luna en Google Maps (Veterinario, ★ 3,9 con 41 reseñas).");
    expect(within(dialog).queryByRole("link", { name: "Abrir WhatsApp" })).not.toBeInTheDocument();
    expect(within(dialog).getByText(/No hay un celular seguro \(0351 422-1234\)/)).toBeInTheDocument();
  });
});
