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

const PULGAS = lead("a", "Veterinaria Pulgas", { reputation: {
  stars: {}, total: 233, negative_ratio: 0.04, positive_ratio: 0.9, topics: [{ topic: "atención", count: 20 }],
  reviews: [
    { stars: 5, date: "Hace 2 meses", owner_replied: false, text: "Atienden con mucha paciencia y te explican todo. Excelente atención y muy buenos precios" },
    { stars: 5, date: "Hace un año", owner_replied: false, text: "La mejor veterinaria del barrio, súper recomendable" },
  ],
} });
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
    // primer mensaje: lo que destacan sus clientes, con una frase real y su rating; sin el link todavía
    const praise = within(dialog).getByRole("region", { name: "Lo que destacan sus clientes" });
    expect(within(praise).getByText("La atención")).toBeInTheDocument();
    expect(box.value).toContain("Estuve leyendo las reseñas de Veterinaria Pulgas en Google y hay una que lo dice todo: «Excelente atención y muy buenos precios».");
    expect(box.value).toContain("Con 4,6 ★ en 233 reseñas, se nota que te recomiendan.");
    expect(box.value).not.toContain("http");

    // otra cita, o ninguna
    await user.click(within(praise).getByRole("radio", { name: "«La mejor veterinaria del barrio, súper recomendable»" }));
    expect(box.value).toContain("«La mejor veterinaria del barrio, súper recomendable»");
    await user.click(within(praise).getByRole("radio", { name: "Sin cita" }));
    expect(box.value).toContain("lo que más destacan tus clientes es la atención");

    // la firma se cambia y se recuerda; el texto se regenera mientras no lo hayas corregido a mano
    await user.click(within(dialog).getByText("Tu firma"));
    await user.clear(within(dialog).getByLabelText("Tu nombre"));
    await user.type(within(dialog).getByLabelText("Tu nombre"), "Seba");
    expect(box.value).toContain("Soy Seba, de Driven By People.");
    expect(JSON.parse(localStorage.getItem("lpr.sender")!)).toMatchObject({ name: "Seba", company: "Driven By People" });

    // segundo paso: el link de la propuesta (editable y recordado)
    await user.click(within(dialog).getByRole("tab", { name: "2 · Cuando responde" }));
    expect(box.value).toContain("Te paso la propuesta: https://dbp-fierro.vercel.app/");
    await user.clear(within(dialog).getByLabelText("Link de la propuesta"));
    await user.type(within(dialog).getByLabelText("Link de la propuesta"), "https://dbp-vet.vercel.app/");
    expect(box.value).toContain("Te paso la propuesta: https://dbp-vet.vercel.app/");
    expect(JSON.parse(localStorage.getItem("lpr.sender")!).proposalUrl).toBe("https://dbp-vet.vercel.app/");
    await user.click(within(dialog).getByRole("tab", { name: "1 · Primer mensaje" }));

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
      .toContain("Encontré Clinica Luna en Google Maps."); // con 3,9 ★ no conviene destacar el rating
    expect((within(dialog).getByLabelText("Mensaje") as HTMLTextAreaElement).value).not.toContain("3,9")
    expect(within(dialog).queryByRole("link", { name: "Abrir WhatsApp" })).not.toBeInTheDocument();
    expect(within(dialog).getByText(/No hay un celular seguro \(0351 422-1234\)/)).toBeInTheDocument();
  });
});
